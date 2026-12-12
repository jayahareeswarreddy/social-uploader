"""social-uploader: an MCP server that lets Claude post one video to YouTube, Instagram
and LinkedIn.

Claude writes the title, description, tags and caption; these tools do the uploading.
Every upload tool is two-step: call it with confirmed=False to get a preview, show the
preview to the user, and call again with confirmed=True only after the user says yes.
"""
import datetime as dt
import json
import logging
import re
import shutil
import subprocess
import sys
from pathlib import Path

from mcp.server.mcpserver import MCPServer

sys.path.insert(0, str(Path(__file__).parent))
import instagram  # noqa: E402
import linkedin  # noqa: E402
import youtube  # noqa: E402
from config import HISTORY, log_upload  # noqa: E402

logging.basicConfig(stream=sys.stderr, level=logging.INFO)  # stdout is the MCP channel

mcp = MCPServer(
    "social-uploader",
    instructions=(
        "Posts to the user's YouTube channel, Instagram account and LinkedIn profile "
        "(videos, Shorts, Reels, photos, carousels, Stories, LinkedIn text/image/PDF/link "
        "posts) and reads their stats (channel_stats, video_analytics, instagram_stats). "
        "For a video: 1) inspect_video on the file; 2) write a YouTube title "
        "(<=100 chars), description and tags, an Instagram caption (<=2200 chars, "
        "<=5 hashtags) and, if LinkedIn is wanted, a LinkedIn post (<=3000 chars, "
        "professional tone, a few hashtags), using the ig-caption / yt-package skills if "
        "available; 3) call the upload tool "
        "with confirmed=False and show the user the preview; 4) only after the user "
        "approves, call it again with confirmed=True. Never set confirmed=True on your own."
    ),
)

YT_TITLE_MAX, YT_DESC_MAX, YT_TAGS_MAX = 100, 5000, 500
IG_CAPTION_MAX, IG_HASHTAG_MAX = 2200, 5


def _file(path: str) -> Path:
    p = Path(path).expanduser()
    if not p.is_file():
        raise FileNotFoundError(f"No video at {p}")
    return p


def _probe(p: Path) -> dict:
    info = {"path": str(p), "size_mb": round(p.stat().st_size / 1e6, 1)}
    if not shutil.which("ffprobe"):
        info["warning"] = "ffprobe not found; duration and size not checked"
        return info
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format",
         "-show_streams", str(p)],
        capture_output=True, text=True, timeout=60,
    )
    data = json.loads(out.stdout or "{}")
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    w, h = v.get("width"), v.get("height")
    dur = float(data.get("format", {}).get("duration", 0) or 0)
    info.update(width=w, height=h, duration_s=round(dur, 1),
                has_audio=any(s.get("codec_type") == "audio" for s in data.get("streams", [])))
    vertical = bool(w and h and h > w)
    info["youtube_short"] = vertical and dur <= 180
    info["instagram_reel_ok"] = 3 <= dur <= 15 * 60
    return info


def _yt_problems(title: str, description: str, tags: list[str]) -> list[str]:
    errs = []
    if not title.strip():
        errs.append("YouTube title is empty")
    if len(title) > YT_TITLE_MAX:
        errs.append(f"YouTube title is {len(title)} chars (max {YT_TITLE_MAX})")
    if len(description) > YT_DESC_MAX:
        errs.append(f"YouTube description is {len(description)} chars (max {YT_DESC_MAX})")
    if "<" in title + description or ">" in title + description:
        errs.append("YouTube does not allow < or > in title/description")
    if sum(len(t) + 1 for t in tags) > YT_TAGS_MAX:
        errs.append(f"YouTube tags total over {YT_TAGS_MAX} chars")
    return errs


def _ig_problems(caption: str) -> list[str]:
    errs = []
    if len(caption) > IG_CAPTION_MAX:
        errs.append(f"Instagram caption is {len(caption)} chars (max {IG_CAPTION_MAX})")
    n = len(re.findall(r"#\w+", caption))
    if n > IG_HASHTAG_MAX:
        errs.append(f"Instagram caption has {n} hashtags (max {IG_HASHTAG_MAX})")
    return errs


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


@mcp.tool()
def accounts_status() -> dict:
    """Show which accounts are connected (YouTube channel name, Instagram username,
    LinkedIn name and days until its login expires)."""
    out = {}
    try:
        out["youtube"] = youtube.channel_info()
    except Exception as e:
        out["youtube"] = f"not connected: {e}"
    try:
        out["instagram"] = instagram.account_info()
    except Exception as e:
        out["instagram"] = f"not connected: {e}"
    try:
        out["linkedin"] = linkedin.account_info()
    except Exception as e:
        out["linkedin"] = f"not connected: {e}"
    return out


@mcp.tool()
def inspect_video(path: str) -> dict:
    """Read a video's duration, resolution and size, and say whether it qualifies as a
    YouTube Short (vertical, up to 3 min) and an Instagram Reel (3 s to 15 min)."""
    return _probe(_file(path))


@mcp.tool()
def upload_youtube(
    path: str,
    title: str,
    description: str,
    tags: list[str] | None = None,
    privacy: str = "private",
    publish_at: str | None = None,
    made_for_kids: bool = False,
    ai_generated: bool = False,
    thumbnail_path: str | None = None,
    category_id: str = "28",
    confirmed: bool = False,
) -> dict:
    """Upload a video to the user's YouTube channel.

    privacy: private | unlisted | public. publish_at: ISO 8601 time (e.g.
    2026-12-13T18:30:00+05:30) to schedule; the video stays private until then.
    For a Short, the video must be vertical and up to 3 minutes; adding #Shorts to the
    description helps. category_id 28 = Science & Technology, 27 = Education,
    22 = People & Blogs, 24 = Entertainment.
    confirmed=False returns a preview only. Set confirmed=True only after the user approves.
    """
    p, tags = _file(path), tags or []
    problems = _yt_problems(title, description, tags)
    if privacy not in ("private", "unlisted", "public"):
        problems.append("privacy must be private, unlisted or public")
    preview = {"video": _probe(p), "title": title, "description": description,
               "tags": tags, "privacy": "scheduled " + publish_at if publish_at else privacy}
    if problems:
        return {"status": "fix these first", "problems": problems, "preview": preview}
    if not confirmed:
        return {"status": "preview only - nothing uploaded. Show this to the user and ask "
                          "before calling again with confirmed=True", "preview": preview}
    res = youtube.upload(str(p), title, description, tags, privacy, category_id,
                         made_for_kids, ai_generated, publish_at, thumbnail_path)
    log_upload({"at": _now(), "platform": "youtube", "file": str(p), "title": title, **res})
    return {"status": "uploaded", **res}


@mcp.tool()
def upload_instagram_reel(
    path: str,
    caption: str,
    share_to_feed: bool = True,
    cover_frame_ms: int | None = None,
    ai_generated: bool = False,
    confirmed: bool = False,
) -> dict:
    """Publish a video as a Reel on the user's Instagram account. Instagram posts go
    public immediately (there is no private/draft mode in the API).

    cover_frame_ms: which moment of the video to use as the cover, in milliseconds.
    confirmed=False returns a preview only. Set confirmed=True only after the user approves.
    """
    p = _file(path)
    problems = _ig_problems(caption)
    preview = {"video": _probe(p), "caption": caption, "share_to_feed": share_to_feed,
               "cover_frame_ms": cover_frame_ms}
    if problems:
        return {"status": "fix these first", "problems": problems, "preview": preview}
    if not confirmed:
        return {"status": "preview only - nothing posted. Show this to the user and ask "
                          "before calling again with confirmed=True", "preview": preview}
    res = instagram.publish_reel(str(p), caption, share_to_feed, cover_frame_ms, ai_generated)
    log_upload({"at": _now(), "platform": "instagram", "file": str(p), **res})
    return {"status": "published", **res}


@mcp.tool()
def upload_linkedin(
    path: str,
    text: str,
    video_title: str = "",
    confirmed: bool = False,
) -> dict:
    """Post a video to the user's own LinkedIn profile with the given post text. The
    post is public as soon as it is published (no draft mode). Hashtags (#word) and
    special characters are converted to LinkedIn's format automatically.
    confirmed=False returns a preview only. Set confirmed=True only after the user approves.
    """
    p = _file(path)
    problems = []
    if not text.strip():
        problems.append("LinkedIn post text is empty")
    if len(text) > linkedin.TEXT_MAX:
        problems.append(f"LinkedIn text is {len(text)} chars (max {linkedin.TEXT_MAX})")
    preview = {"video": _probe(p), "text": text, "video_title": video_title}
    if problems:
        return {"status": "fix these first", "problems": problems, "preview": preview}
    if not confirmed:
        return {"status": "preview only - nothing posted. Show this to the user and ask "
                          "before calling again with confirmed=True", "preview": preview}
    res = linkedin.post_video(str(p), text, video_title)
    log_upload({"at": _now(), "platform": "linkedin", "file": str(p), **res})
    return {"status": "published", **res}


def _media_files(paths: list[str]) -> list[Path]:
    files = [_file(p) for p in paths]
    for f in files:
        if f.suffix.lower() not in instagram.IMAGE_EXT | instagram.VIDEO_EXT:
            raise ValueError(f"Not a photo or video: {f.name}")
    return files


def _preview_or_stop(problems: list[str], preview: dict, confirmed: bool) -> dict | None:
    if problems:
        return {"status": "fix these first", "problems": problems, "preview": preview}
    if not confirmed:
        return {"status": "preview only - nothing posted. Show this to the user and ask "
                          "before calling again with confirmed=True", "preview": preview}
    return None


@mcp.tool()
def instagram_post(
    paths: list[str],
    caption: str,
    ai_generated: bool = False,
    confirmed: bool = False,
) -> dict:
    """Publish an Instagram feed post: one photo, or a carousel of 2-20 photos and/or
    videos (swipeable). Photos in any common format are converted to JPEG. Instagram
    crops all carousel items to the first item's shape; photos should be between 4:5
    (portrait) and 1.91:1 (landscape). For a single video use upload_instagram_reel.
    Goes public immediately. confirmed=False returns a preview only; set
    confirmed=True only after the user approves."""
    files = _media_files(paths)
    problems = _ig_problems(caption)
    if not 1 <= len(files) <= 20:
        problems.append("Give 1 photo, or 2-20 items for a carousel")
    if len(files) == 1 and instagram.is_video(str(files[0])):
        problems.append("A single video is a Reel: use upload_instagram_reel")
    preview = {"items": [str(f) for f in files], "kind":
               "photo" if len(files) == 1 else f"carousel of {len(files)}", "caption": caption}
    stop = _preview_or_stop(problems, preview, confirmed)
    if stop:
        return stop
    res = instagram.publish_post([str(f) for f in files], caption, ai_generated)
    log_upload({"at": _now(), "platform": "instagram", "kind": preview["kind"],
                "files": preview["items"], **res})
    return {"status": "published", **res}


@mcp.tool()
def instagram_story(path: str, confirmed: bool = False) -> dict:
    """Publish one photo or video (best at 9:16) as an Instagram Story. Stories have no
    caption and disappear after 24 hours. confirmed=False returns a preview only; set
    confirmed=True only after the user approves."""
    f = _media_files([path])[0]
    preview = {"item": str(f), "video": _probe(f) if instagram.is_video(str(f)) else None}
    stop = _preview_or_stop([], preview, confirmed)
    if stop:
        return stop
    res = instagram.publish_story(str(f))
    log_upload({"at": _now(), "platform": "instagram", "kind": "story", "file": str(f), **res})
    return {"status": "published", **res}


@mcp.tool()
def instagram_stats(limit: int = 12, with_insights: bool = True) -> dict:
    """The Instagram account's followers and its most recent posts (newest first) with
    type, post time, link, first caption line, likes and comments, and per post: views,
    reach, shares, saves, total interactions, and for Reels the average watch time (ms).
    Read-only."""
    return instagram.recent_posts(limit, with_insights)


@mcp.tool()
def linkedin_post(
    text: str,
    image_paths: list[str] | None = None,
    image_alt_texts: list[str] | None = None,
    pdf_path: str | None = None,
    pdf_title: str | None = None,
    link_url: str | None = None,
    link_title: str | None = None,
    confirmed: bool = False,
) -> dict:
    """Post to the user's LinkedIn profile. Give only text for a text post, or add ONE of:
    image_paths (1-20 photos; several show as a multi-image post), pdf_path + pdf_title
    (a PDF shown as a swipeable carousel, good for slides), or link_url (+ link_title)
    for a link card. For videos use upload_linkedin. Goes public immediately.
    confirmed=False returns a preview only; set confirmed=True only after the user approves."""
    problems = []
    if not text.strip():
        problems.append("LinkedIn post text is empty")
    if len(text) > linkedin.TEXT_MAX:
        problems.append(f"LinkedIn text is {len(text)} chars (max {linkedin.TEXT_MAX})")
    if sum(bool(x) for x in (image_paths, pdf_path, link_url)) > 1:
        problems.append("Use only one of image_paths, pdf_path or link_url")
    images = [_file(p) for p in image_paths or []]
    if len(images) > 20:
        problems.append("LinkedIn allows up to 20 images in one post")
    pdf = _file(pdf_path) if pdf_path else None
    if pdf and pdf.suffix.lower() != ".pdf":
        problems.append("pdf_path must be a .pdf file")
    if pdf and not pdf_title:
        problems.append("Give pdf_title (shown above the PDF carousel)")
    kind = ("images" if images else "pdf carousel" if pdf else "link" if link_url
            else "text")
    preview = {"kind": kind, "text": text, "images": [str(i) for i in images] or None,
               "pdf": str(pdf) if pdf else None, "pdf_title": pdf_title,
               "link_url": link_url, "link_title": link_title}
    stop = _preview_or_stop(problems, preview, confirmed)
    if stop:
        return stop
    if images:
        res = linkedin.post_images([str(i) for i in images], text, image_alt_texts)
    elif pdf:
        res = linkedin.post_document(str(pdf), pdf_title, text)
    else:
        res = linkedin.post_text(text, link_url, link_title)
    log_upload({"at": _now(), "platform": "linkedin", "kind": kind, **res})
    return {"status": "published", **res}


@mcp.tool()
def post_everywhere(
    path: str,
    youtube_title: str,
    youtube_description: str,
    instagram_caption: str,
    youtube_tags: list[str] | None = None,
    youtube_privacy: str = "public",
    linkedin_text: str | None = None,
    ai_generated: bool = False,
    confirmed: bool = False,
) -> dict:
    """Post the same video to YouTube (as a Short if vertical and up to 3 min) and to
    Instagram as a Reel, and to LinkedIn too when linkedin_text is given, each with its
    own text. A failure on one platform does not stop the others. confirmed=False
    returns a preview only; set confirmed=True only after the user approves."""
    yt = upload_youtube(path, youtube_title, youtube_description, youtube_tags,
                        youtube_privacy, ai_generated=ai_generated, confirmed=False)
    ig = upload_instagram_reel(path, instagram_caption, ai_generated=ai_generated,
                               confirmed=False)
    checks = {"youtube": yt, "instagram": ig}
    if linkedin_text is not None:
        checks["linkedin"] = upload_linkedin(path, linkedin_text, youtube_title,
                                             confirmed=False)
    if any("problems" in c for c in checks.values()):
        return {"status": "fix these first - nothing posted", **checks}
    if not confirmed:
        return {"status": "preview only - nothing posted. Show this to the user and ask "
                          "before calling again with confirmed=True",
                **{k: c["preview"] for k, c in checks.items()}}
    out = {}
    jobs = [
        ("youtube", lambda: upload_youtube(path, youtube_title, youtube_description,
                                           youtube_tags, youtube_privacy,
                                           ai_generated=ai_generated, confirmed=True)),
        ("instagram", lambda: upload_instagram_reel(path, instagram_caption,
                                                    ai_generated=ai_generated,
                                                    confirmed=True)),
    ]
    if linkedin_text is not None:
        jobs.append(("linkedin", lambda: upload_linkedin(path, linkedin_text,
                                                         youtube_title, confirmed=True)))
    for name, fn in jobs:
        try:
            out[name] = fn()
        except Exception as e:
            out[name] = {"status": "failed", "error": str(e)}
    return out


@mcp.tool()
def recent_uploads(limit: int = 10) -> list[dict]:
    """List the most recent uploads made through this tool, newest first."""
    if not HISTORY.exists():
        return []
    lines = HISTORY.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in reversed(lines[-limit:])]


@mcp.tool()
def channel_stats(limit: int = 50) -> dict:
    """List the channel's most recent uploads (newest first) with title, publish time
    (UTC), duration, views, likes, comments, tags and first description line. Read-only."""
    return youtube.channel_stats(limit)


@mcp.tool()
def video_analytics(video_id: str | None = None, days: int = 28) -> dict:
    """YouTube Analytics for the last `days` days: views, estimatedMinutesWatched,
    averageViewDuration, averageViewPercentage, subscribersGained, likes, shares, and
    traffic sources. With video_id: that video only, plus its audience retention curve
    (elapsedVideoTimeRatio). Without: the whole channel, plus a per-video breakdown.
    Read-only."""
    return youtube.video_analytics(video_id, days)


if __name__ == "__main__":
    mcp.run()

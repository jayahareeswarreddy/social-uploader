"""Instagram publishing and stats. Two ways to connect (chosen in setup_instagram.py):

- "facebook":  Instagram API with Facebook Login (graph.facebook.com). Needs the Instagram
               account linked to a Facebook Page. Videos upload straight from the file
               (resumable upload); the Page token never expires.
- "instagram": Instagram API with Instagram Login (graph.instagram.com). No Facebook Page.
               Instagram fetches every file from a URL, so photos AND videos are served
               briefly through tunnel.py. The token lasts 60 days and is renewed here.

Photos are always fetched from a URL, in both modes.
"""
import contextlib
import os
import subprocess
import tempfile
import time
from pathlib import Path

import requests

import tunnel
from config import GRAPH_VERSION, IG_CONFIG, load_json, save_json

HOSTS = {"facebook": "https://graph.facebook.com", "instagram": "https://graph.instagram.com"}
VIDEO_EXT = {".mp4", ".mov"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".bmp"}
DAY = 86400


def _cfg() -> dict:
    cfg = load_json(IG_CONFIG)
    if not cfg:
        raise RuntimeError("Instagram is not connected. Run: python setup_instagram.py")
    cfg.setdefault("login", "facebook")
    if cfg["login"] == "instagram":
        _renew_if_due(cfg)
    return cfg


def _renew_if_due(cfg: dict) -> None:
    """Instagram Login tokens last 60 days; renew one that is over a week old (it must be
    at least 24 hours old to renew) so the login never runs out while in use."""
    now = time.time()
    if now > cfg.get("expires_at", 0):
        raise RuntimeError("Instagram login expired (60 days unused). "
                           "Run: python setup_instagram.py")
    if now - cfg.get("renewed_at", 0) < 7 * DAY:
        return
    r = requests.get(f"{HOSTS['instagram']}/refresh_access_token", timeout=30, params={
        "grant_type": "ig_refresh_token", "access_token": cfg["access_token"]})
    data = r.json()
    if "access_token" in data:
        cfg.update(access_token=data["access_token"], renewed_at=int(now),
                   expires_at=int(now) + int(data.get("expires_in", 60 * DAY)))
        save_json(IG_CONFIG, cfg)


def _graph(cfg: dict) -> str:
    return f"{HOSTS[cfg['login']]}/{GRAPH_VERSION}"


def _check(r: requests.Response) -> dict:
    try:
        data = r.json()
    except ValueError:
        r.raise_for_status()
        raise
    if r.status_code >= 400 or "error" in data:
        err = data.get("error") or data.get("debug_info") or data
        raise RuntimeError(f"Instagram API error: {err}")
    return data


def is_video(path: str) -> bool:
    return Path(path).suffix.lower() in VIDEO_EXT


def account_info() -> dict:
    cfg = _cfg()
    info = _check(requests.get(f"{_graph(cfg)}/{cfg['ig_user_id']}", timeout=30, params={
        "fields": "username,followers_count,media_count", "access_token": cfg["access_token"]}))
    info["login"] = ("Instagram only (no Facebook)" if cfg["login"] == "instagram"
                     else "Facebook Page-linked")
    if cfg["login"] == "instagram":
        info["login_expires_in_days"] = int((cfg["expires_at"] - time.time()) // DAY)
    return info


# ---------- building blocks ----------

def _create(fields: dict) -> str:
    cfg = _cfg()
    data = {**fields, "access_token": cfg["access_token"]}
    return _check(requests.post(f"{_graph(cfg)}/{cfg['ig_user_id']}/media",
                                data=data, timeout=60))["id"]


def _resumable_video(path: str, fields: dict) -> str:
    """Facebook Login only: create a resumable container and send the local file to it."""
    cfg = _cfg()
    data = {**fields, "upload_type": "resumable", "access_token": cfg["access_token"]}
    c = _check(requests.post(f"{_graph(cfg)}/{cfg['ig_user_id']}/media", data=data, timeout=60))
    uri = c.get("uri", f"https://rupload.facebook.com/ig-api-upload/{GRAPH_VERSION}/{c['id']}")
    with open(path, "rb") as f:
        _check(requests.post(uri, data=f, timeout=1800, headers={
            "Authorization": f"OAuth {cfg['access_token']}", "offset": "0",
            "file_size": str(os.path.getsize(path))}))
    return c["id"]


@contextlib.contextmanager
def _urls_for(paths: list[str]):
    """Public URLs for the files Instagram must fetch itself: photos always, videos too
    when connected with Instagram Login. The tunnel stays open for the whole block, so
    keep waiting on containers inside it (Instagram downloads in the background)."""
    login = _cfg()["login"]
    need = [p for p in dict.fromkeys(paths) if not is_video(p) or login == "instagram"]
    if not need:
        yield {}
        return
    with tunnel.public_urls(need) as urls:
        yield dict(zip(need, urls))


def _container(path: str, fields: dict, urls: dict) -> str:
    if is_video(path):
        if path in urls:
            return _create({**fields, "video_url": urls[path]})
        return _resumable_video(path, fields)
    return _create({**fields, "image_url": urls[path]})


def _wait(container_id: str, timeout_s: int = 900) -> None:
    cfg = _cfg()
    deadline = time.time() + timeout_s
    while True:
        st = _check(requests.get(f"{_graph(cfg)}/{container_id}", timeout=30, params={
            "fields": "status_code,status", "access_token": cfg["access_token"]}))
        code = st.get("status_code")
        if code in ("FINISHED", "PUBLISHED"):
            return
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram could not process the media: {st.get('status')}")
        if time.time() > deadline:
            raise RuntimeError(f"Instagram still processing after {timeout_s}s ({container_id}).")
        time.sleep(5)


def _publish(container_id: str) -> dict:
    cfg = _cfg()
    g, token = _graph(cfg), cfg["access_token"]
    pub = _check(requests.post(f"{g}/{cfg['ig_user_id']}/media_publish", timeout=60, data={
        "creation_id": container_id, "access_token": token}))
    link = _check(requests.get(f"{g}/{pub['id']}", timeout=30, params={
        "fields": "permalink", "access_token": token}))
    return {"media_id": pub["id"], "url": link.get("permalink")}


def _as_jpeg(path: str, tmpdir: str) -> str:
    """Instagram accepts only JPEG photos; convert anything else with ffmpeg."""
    if is_video(path) or Path(path).suffix.lower() in (".jpg", ".jpeg"):
        return path
    out = os.path.join(tmpdir, Path(path).stem + ".jpg")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", path, "-q:v", "2", out],
                   check=True, timeout=120)
    return out


# ---------- post types ----------

def publish_reel(path: str, caption: str, share_to_feed: bool = True,
                 thumb_offset_ms: int | None = None, ai_generated: bool = False,
                 timeout_s: int = 900) -> dict:
    fields = {"media_type": "REELS", "caption": caption,
              "share_to_feed": str(share_to_feed).lower()}
    if thumb_offset_ms is not None:
        fields["thumb_offset"] = str(thumb_offset_ms)
    if ai_generated:
        fields["is_ai_generated"] = "true"
    with _urls_for([path]) as urls:
        cid = _container(path, fields, urls)
        _wait(cid, timeout_s)
    return _publish(cid)


def publish_post(paths: list[str], caption: str, ai_generated: bool = False) -> dict:
    """One photo -> a photo post. 2-20 photos/videos -> a carousel."""
    extra = {"is_ai_generated": "true"} if ai_generated else {}
    with tempfile.TemporaryDirectory() as tmp:
        files = [_as_jpeg(p, tmp) for p in paths]
        with _urls_for(files) as urls:
            if len(files) == 1:
                cid = _container(files[0], {"caption": caption, **extra}, urls)
                _wait(cid, 300)
            else:
                children = [
                    _container(f, {"is_carousel_item": "true",
                                   **({"media_type": "VIDEO"} if is_video(f) else {})}, urls)
                    for f in files
                ]
                for c in children:
                    _wait(c)
                cid = _create({"media_type": "CAROUSEL", "children": ",".join(children),
                               "caption": caption, **extra})
                _wait(cid, 300)
    return _publish(cid)


def publish_story(path: str) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        f = _as_jpeg(path, tmp)
        with _urls_for([f]) as urls:
            cid = _container(f, {"media_type": "STORIES"}, urls)
            _wait(cid)
    return _publish(cid)


# ---------- stats ----------

POST_METRICS = ["views", "reach", "likes", "comments", "shares", "saved",
                "total_interactions"]
REEL_METRICS = POST_METRICS + ["ig_reels_avg_watch_time", "ig_reels_video_view_total_time"]


def _insights(g: str, media_id: str, metrics: list[str], token: str) -> dict:
    """Ask for all metrics at once; if one is not valid for this post type, ask one by one."""
    def ask(ms):
        r = requests.get(f"{g}/{media_id}/insights", timeout=30,
                         params={"metric": ",".join(ms), "access_token": token})
        data = r.json()
        if "error" in data:
            raise RuntimeError(data["error"].get("message"))
        return {m["name"]: m["values"][0]["value"] for m in data.get("data", [])}
    try:
        return ask(metrics)
    except RuntimeError:
        out = {}
        for m in metrics:
            try:
                out.update(ask([m]))
            except RuntimeError:
                pass
        return out


def recent_posts(limit: int = 12, with_insights: bool = True) -> dict:
    cfg = _cfg()
    g, token = _graph(cfg), cfg["access_token"]
    data = _check(requests.get(f"{g}/{cfg['ig_user_id']}/media", timeout=30, params={
        "fields": "id,caption,media_type,media_product_type,timestamp,permalink,"
                  "like_count,comments_count",
        "limit": min(limit, 100), "access_token": token}))
    posts = []
    for m in data.get("data", [])[:limit]:
        post = {"id": m["id"], "type": m.get("media_product_type") or m.get("media_type"),
                "posted": m.get("timestamp"), "url": m.get("permalink"),
                "caption_start": (m.get("caption") or "").split("\n")[0][:120],
                "likes": m.get("like_count"), "comments": m.get("comments_count")}
        if with_insights and m.get("media_product_type") != "STORY":
            metrics = REEL_METRICS if m.get("media_product_type") == "REELS" else POST_METRICS
            post["insights"] = _insights(g, m["id"], metrics, token)
        posts.append(post)
    return {"account": account_info(), "posts": posts}

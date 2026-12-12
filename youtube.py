"""YouTube upload through the YouTube Data API v3 (resumable upload)."""
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

from config import YT_TOKEN

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]


def _creds():
    if not YT_TOKEN.exists():
        raise RuntimeError("YouTube is not connected. Run: python setup_youtube.py")
    creds = Credentials.from_authorized_user_file(str(YT_TOKEN), SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            YT_TOKEN.write_text(creds.to_json(), encoding="utf-8")
        else:
            raise RuntimeError("YouTube login expired. Run: python setup_youtube.py")
    return creds


def _client():
    return build("youtube", "v3", credentials=_creds(), cache_discovery=False)


def _analytics():
    return build("youtubeAnalytics", "v2", credentials=_creds(), cache_discovery=False)


def channel_info() -> dict:
    res = _client().channels().list(part="snippet", mine=True).execute()
    items = res.get("items", [])
    if not items:
        raise RuntimeError("This Google account has no YouTube channel.")
    return {"channel_id": items[0]["id"], "title": items[0]["snippet"]["title"]}


def upload(
    path: str,
    title: str,
    description: str,
    tags: list[str],
    privacy: str = "private",
    category_id: str = "28",
    made_for_kids: bool = False,
    ai_generated: bool = False,
    publish_at: str | None = None,
    thumbnail_path: str | None = None,
) -> dict:
    yt = _client()
    status = {
        "privacyStatus": privacy,
        "selfDeclaredMadeForKids": made_for_kids,
        "containsSyntheticMedia": ai_generated,
    }
    if publish_at:  # scheduled videos must be private until the publish time
        status["privacyStatus"] = "private"
        status["publishAt"] = publish_at
    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": tags,
            "categoryId": category_id,
        },
        "status": status,
    }
    media = MediaFileUpload(path, chunksize=8 * 1024 * 1024, resumable=True)
    request = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        _, response = request.next_chunk()

    video_id = response["id"]
    result = {
        "video_id": video_id,
        "url": f"https://youtu.be/{video_id}",
        "studio_url": f"https://studio.youtube.com/video/{video_id}/edit",
        "privacy": response.get("status", {}).get("privacyStatus"),
    }
    if thumbnail_path:
        try:
            yt.thumbnails().set(
                videoId=video_id, media_body=MediaFileUpload(thumbnail_path)
            ).execute()
            result["thumbnail"] = "set"
        except HttpError as e:  # custom thumbnails need a phone-verified channel
            result["thumbnail"] = f"not set: {e.reason}"
    if privacy == "public":
        result["note"] = (
            "If your Google Cloud project has not passed YouTube's API audit, YouTube "
            "locks API uploads to private. Check the video in YouTube Studio and switch "
            "it to public there if needed."
        )
    return result


# ---------- channel stats (Data API) and analytics (YouTube Analytics API v2) ----------

def _iso_seconds(d: str) -> int:
    """ISO 8601 duration (PT1M5S) -> seconds."""
    import re
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    if not m:
        return 0
    dd, h, mi, s = (int(x or 0) for x in m.groups())
    return dd * 86400 + h * 3600 + mi * 60 + s


def channel_stats(limit: int = 50) -> dict:
    """Recent uploads with title, publish time, duration and public counts."""
    yt = _client()
    ch = yt.channels().list(part="snippet,contentDetails,statistics", mine=True).execute()["items"][0]
    uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    ids, token = [], None
    while len(ids) < limit:
        res = yt.playlistItems().list(part="contentDetails", playlistId=uploads,
                                      maxResults=min(50, limit - len(ids)), pageToken=token).execute()
        ids += [it["contentDetails"]["videoId"] for it in res.get("items", [])]
        token = res.get("nextPageToken")
        if not token:
            break
    videos = []
    for i in range(0, len(ids), 50):
        res = yt.videos().list(part="snippet,statistics,contentDetails", id=",".join(ids[i:i + 50])).execute()
        for v in res.get("items", []):
            st = v.get("statistics", {})
            videos.append({
                "video_id": v["id"],
                "title": v["snippet"]["title"],
                "published_at": v["snippet"]["publishedAt"],
                "duration_s": _iso_seconds(v["contentDetails"].get("duration")),
                "views": int(st["viewCount"]) if "viewCount" in st else None,
                "likes": int(st["likeCount"]) if "likeCount" in st else None,  # None = hidden
                "comments": int(st["commentCount"]) if "commentCount" in st else None,
                "tags": v["snippet"].get("tags", []),
                "description_first_line": (v["snippet"].get("description") or "").split("\n", 1)[0],
            })
    videos.sort(key=lambda v: v["published_at"], reverse=True)
    cs = ch.get("statistics", {})
    return {
        "channel": {"channel_id": ch["id"], "title": ch["snippet"]["title"],
                    "subscribers": None if cs.get("hiddenSubscriberCount") else int(cs.get("subscriberCount", 0)),
                    "total_views": int(cs.get("viewCount", 0)), "video_count": int(cs.get("videoCount", 0))},
        "videos": videos,
    }


def _report(rows_req) -> list[dict]:
    res = rows_req.execute()
    cols = [h["name"] for h in res.get("columnHeaders", [])]
    return [dict(zip(cols, r)) for r in res.get("rows", [])]


def video_analytics(video_id: str | None = None, days: int = 28) -> dict:
    """Analytics for the channel (or one video) over the last `days` days."""
    import datetime as dt
    ya = _analytics()
    end = dt.date.today()
    start = end - dt.timedelta(days=days)
    base = {"ids": "channel==MINE", "startDate": start.isoformat(), "endDate": end.isoformat()}
    if video_id:
        base["filters"] = f"video=={video_id}"
    metrics = ("views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,"
               "subscribersGained,likes,shares")
    out: dict = {"scope": f"video {video_id}" if video_id else "whole channel",
                 "start_date": base["startDate"], "end_date": base["endDate"]}
    totals = _report(ya.reports().query(**base, metrics=metrics))
    out["totals"] = totals[0] if totals else {}
    out["traffic_sources"] = _report(ya.reports().query(
        **base, metrics="views,estimatedMinutesWatched", dimensions="insightTrafficSourceType", sort="-views"))
    if video_id:
        try:
            out["retention"] = _report(ya.reports().query(
                **base, metrics="audienceWatchRatio,relativeRetentionPerformance",
                dimensions="elapsedVideoTimeRatio"))
        except HttpError as e:
            out["retention"] = f"not available: {e.reason}"
    else:
        out["retention"] = "only available for a single video (pass video_id)"
        out["per_video"] = _report(ya.reports().query(
            **base, metrics=metrics, dimensions="video", sort="-views", maxResults=200))
    return out

"""LinkedIn posts to the member's own profile: text, link, images, PDF documents and
video (Images / Documents / Videos APIs + Posts API).

Needs the self-serve "Share on LinkedIn" product (w_member_social). LinkedIn gives
self-serve apps no refresh token: the login lasts 60 days, then rerun setup_linkedin.py.
"""
import math
import os
import re
import time

import requests

from config import LI_CONFIG, LI_VERSION, load_json

API = "https://api.linkedin.com/rest"
TEXT_MAX = 3000
_RESERVED = re.compile(r"([\\|{}@\[\]()<>*_~#])")


def _cfg() -> dict:
    cfg = load_json(LI_CONFIG)
    if not cfg:
        raise RuntimeError("LinkedIn is not connected. Run: python setup_linkedin.py")
    if time.time() > cfg.get("expires_at", 0):
        raise RuntimeError("LinkedIn login expired (60-day limit). Run: python setup_linkedin.py")
    return cfg


def _headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Linkedin-Version": LI_VERSION,
        "X-Restli-Protocol-Version": "2.0.0",
        "Content-Type": "application/json",
    }


def _check(r: requests.Response) -> requests.Response:
    if r.status_code >= 400:
        raise RuntimeError(f"LinkedIn API error {r.status_code}: {r.text[:500]}")
    return r


def to_commentary(text: str) -> str:
    """LinkedIn post text uses 'little text' format: reserved characters must be escaped,
    and hashtags need a template or they are cut off."""
    out, last = [], 0
    for m in re.finditer(r"#(\w+)", text):
        out.append(_RESERVED.sub(r"\\\1", text[last:m.start()]))
        out.append("{hashtag|\\#|" + m.group(1) + "}")
        last = m.end()
    out.append(_RESERVED.sub(r"\\\1", text[last:]))
    return "".join(out)


def account_info() -> dict:
    cfg = _cfg()
    days_left = math.floor((cfg["expires_at"] - time.time()) / 86400)
    return {"name": cfg.get("name"), "login_expires_in_days": days_left}


def post_video(path: str, text: str, title: str = "", timeout_s: int = 900) -> dict:
    cfg = _cfg()
    token, author = cfg["access_token"], cfg["person_urn"]
    h = _headers(token)

    # 1. register the upload (videos use the multi-part Videos API)
    size = os.path.getsize(path)
    init = _check(requests.post(
        f"{API}/videos?action=initializeUpload", headers=h, timeout=60,
        json={"initializeUploadRequest": {"owner": author, "fileSizeBytes": size,
                                          "uploadCaptions": False, "uploadThumbnail": False}},
    )).json()["value"]
    video_urn = init["video"]

    # 2. upload each part (LinkedIn splits into ~4 MB ranges) and keep the ETags
    etags = []
    with open(path, "rb") as f:
        for part in init["uploadInstructions"]:
            f.seek(part["firstByte"])
            chunk = f.read(part["lastByte"] - part["firstByte"] + 1)
            r = _check(requests.put(part["uploadUrl"], data=chunk, timeout=600,
                                    headers={"Authorization": f"Bearer {token}",
                                             "Content-Type": "application/octet-stream"}))
            etags.append(r.headers.get("etag", "").strip('"'))

    # 3. finish the upload
    _check(requests.post(
        f"{API}/videos?action=finalizeUpload", headers=h, timeout=60,
        json={"finalizeUploadRequest": {"video": video_urn,
                                        "uploadToken": init.get("uploadToken", ""),
                                        "uploadedPartIds": etags}},
    ))

    # 4. wait until LinkedIn has processed it, then post
    _wait_available("videos", video_urn, h, timeout_s)
    return _create_post(text, {"media": {"title": title, "id": video_urn}})


def _wait_available(kind: str, urn: str, h: dict, timeout_s: int) -> None:
    path = requests.utils.quote(urn, safe="")
    deadline = time.time() + timeout_s
    while True:
        status = _check(requests.get(f"{API}/{kind}/{path}", headers=h, timeout=30)).json()
        st = status.get("status")
        if st == "AVAILABLE":
            return
        if st in ("PROCESSING_FAILED", "FAILED"):
            raise RuntimeError(f"LinkedIn could not process the {kind[:-1]}: "
                               f"{status.get('processingFailureReason', st)}")
        if time.time() > deadline:
            raise RuntimeError(f"LinkedIn still processing after {timeout_s}s ({urn}).")
        time.sleep(3)


def _upload_simple(kind: str, path: str, timeout_s: int = 300) -> str:
    """Upload one image or document (Images / Documents API) and return its URN."""
    cfg = _cfg()
    h = _headers(cfg["access_token"])
    init = _check(requests.post(
        f"{API}/{kind}?action=initializeUpload", headers=h, timeout=60,
        json={"initializeUploadRequest": {"owner": cfg["person_urn"]}},
    )).json()["value"]
    urn = init.get("image") or init.get("document")
    with open(path, "rb") as f:
        _check(requests.put(init["uploadUrl"], data=f, timeout=600, headers={
            "Authorization": f"Bearer {cfg['access_token']}",
            "Content-Type": "application/octet-stream"}))
    _wait_available(kind, urn, h, timeout_s)
    return urn


def _create_post(text: str, content: dict | None = None) -> dict:
    cfg = _cfg()
    body = {
        "author": cfg["person_urn"],
        "commentary": to_commentary(text),
        "visibility": "PUBLIC",
        "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [],
                         "thirdPartyDistributionChannels": []},
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    if content:
        body["content"] = content
    r = _check(requests.post(f"{API}/posts", headers=_headers(cfg["access_token"]),
                             timeout=60, json=body))
    post_urn = r.headers.get("x-restli-id", "")
    return {"post_urn": post_urn,
            "url": f"https://www.linkedin.com/feed/update/{post_urn}/" if post_urn else None}


def post_text(text: str, link_url: str | None = None, link_title: str | None = None,
              link_description: str | None = None) -> dict:
    """Text-only post, or a post with a link card when link_url is given."""
    content = None
    if link_url:
        article = {"source": link_url, "title": link_title or link_url}
        if link_description:
            article["description"] = link_description
        content = {"article": article}
    return _create_post(text, content)


def post_images(paths: list[str], text: str, alt_texts: list[str] | None = None) -> dict:
    """One image, or 2-20 images shown as a multi-image post."""
    alt_texts = alt_texts or [""] * len(paths)
    urns = [_upload_simple("images", p) for p in paths]
    if len(urns) == 1:
        content = {"media": {"id": urns[0], "altText": alt_texts[0]}}
    else:
        content = {"multiImage": {"images": [{"id": u, "altText": a}
                                             for u, a in zip(urns, alt_texts)]}}
    return _create_post(text, content)


def post_document(path: str, title: str, text: str) -> dict:
    """A PDF shown as a swipeable carousel in the feed."""
    urn = _upload_simple("documents", path, timeout_s=600)
    return _create_post(text, {"media": {"title": title, "id": urn}})

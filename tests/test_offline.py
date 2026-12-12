"""Offline tests: validation, previews and text formatting. No accounts, no network."""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

os.environ["SOCIAL_UPLOADER_HOME"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

import linkedin  # noqa: E402
import server  # noqa: E402


@pytest.fixture
def files(tmp_path):
    video = tmp_path / "clip.mp4"
    photo = tmp_path / "pic.jpg"
    pdf = tmp_path / "slides.pdf"
    for f in (video, photo, pdf):
        f.write_bytes(b"x")
    return {"video": str(video), "photo": str(photo), "pdf": str(pdf)}


def test_all_tools_registered():
    names = {t.name for t in asyncio.run(server.mcp.list_tools())}
    assert {"upload_youtube", "upload_instagram_reel", "instagram_post", "instagram_story",
            "instagram_stats", "upload_linkedin", "linkedin_post", "post_everywhere",
            "channel_stats", "video_analytics", "accounts_status"} <= names


def test_linkedin_commentary_escapes_and_tags():
    out = linkedin.to_commentary("Agents (explained) #AI @me_too")
    assert out == r"Agents \(explained\) {hashtag|\#|AI} \@me\_too"


def test_youtube_limits():
    assert server._yt_problems("x" * 101, "", [])
    assert server._yt_problems("ok", "a < b", [])
    assert server._yt_problems("ok", "fine", ["t"]) == []


def test_instagram_hashtag_limit():
    assert server._ig_problems("#a #b #c #d #e") == []
    assert server._ig_problems("#a #b #c #d #e #f")


def test_nothing_posts_without_confirmation(files):
    for result in (
        server.upload_youtube(files["video"], "Title", "Desc"),
        server.upload_instagram_reel(files["video"], "caption"),
        server.instagram_post([files["photo"], files["video"]], "caption"),
        server.instagram_story(files["photo"]),
        server.upload_linkedin(files["video"], "text"),
        server.linkedin_post("hello", image_paths=[files["photo"]]),
        server.post_everywhere(files["video"], "T", "D", "cap", linkedin_text="li"),
    ):
        assert result["status"].startswith("preview only"), result


def test_instagram_single_video_is_a_reel(files):
    res = server.instagram_post([files["video"]], "caption")
    assert "Reel" in res["problems"][0]


def test_linkedin_one_attachment_only(files):
    res = server.linkedin_post("x", image_paths=[files["photo"]], link_url="https://a.b")
    assert res["status"] == "fix these first"


def test_linkedin_pdf_needs_title(files):
    res = server.linkedin_post("x", pdf_path=files["pdf"])
    assert any("pdf_title" in p for p in res["problems"])


def test_missing_file_is_an_error():
    with pytest.raises(FileNotFoundError):
        server.inspect_video("does-not-exist.mp4")

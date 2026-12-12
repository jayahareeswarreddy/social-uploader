"""One-time YouTube login. Opens a browser, you pick your channel's Google account.

Needs youtube_client_secret.json (an OAuth "Desktop app" client from Google Cloud)
in ~/.social-uploader/. See README.md, step 1.
"""
import sys

from google_auth_oauthlib.flow import InstalledAppFlow

from config import YT_CLIENT_SECRET, YT_TOKEN
from youtube import SCOPES, channel_info

if not YT_CLIENT_SECRET.exists():
    sys.exit(f"Put your OAuth client file at {YT_CLIENT_SECRET} first (README step 1).")

flow = InstalledAppFlow.from_client_secrets_file(str(YT_CLIENT_SECRET), SCOPES)
creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")
YT_TOKEN.write_text(creds.to_json(), encoding="utf-8")
print("Connected YouTube channel:", channel_info()["title"])
print("Saved login to", YT_TOKEN)

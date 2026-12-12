"""One-time Instagram connection. Pick one of two ways (README step 2):

1. Facebook Page-linked: turns a Graph API Explorer token into a Page token that never
   expires. Needs the Instagram account linked to a Facebook Page.
2. Instagram only: no Facebook Page. Uses the token from your Meta app's
   "API setup with Instagram login" page. Lasts 60 days and renews itself while in use.
"""
import getpass
import sys
import time

import requests

from config import GRAPH_VERSION, IG_CONFIG, save_json

DAY = 86400


def fail(data):
    sys.exit(f"Meta API error: {data['error'].get('message') if 'error' in data else data}")


def facebook_linked():
    graph = f"https://graph.facebook.com/{GRAPH_VERSION}"

    def get(path, **params):
        data = requests.get(f"{graph}/{path}", params=params, timeout=30).json()
        if "error" in data:
            fail(data)
        return data

    app_id = input("Meta App ID: ").strip()
    app_secret = getpass.getpass("Meta App Secret (hidden): ").strip()
    short_token = getpass.getpass("User access token from Graph API Explorer (hidden): ").strip()

    long_user = get("oauth/access_token", grant_type="fb_exchange_token", client_id=app_id,
                    client_secret=app_secret, fb_exchange_token=short_token)["access_token"]
    pages = get("me/accounts", fields="name,access_token,instagram_business_account{id,username}",
                access_token=long_user)["data"]
    linked = [p for p in pages if p.get("instagram_business_account")]
    if not linked:
        sys.exit("No Facebook Page with a linked Instagram professional account was found.\n"
                 "Link Instagram to a Page (README step 2), and tick that Page when "
                 "granting the token. Or rerun and choose option 2 (no Facebook).")
    page = linked[0]
    if len(linked) > 1:
        for i, p in enumerate(linked):
            print(f"[{i}] {p['name']} -> @{p['instagram_business_account']['username']}")
        page = linked[int(input("Which one? "))]

    ig = page["instagram_business_account"]
    save_json(IG_CONFIG, {
        "login": "facebook",
        "ig_user_id": ig["id"],
        "username": ig["username"],
        "page_name": page["name"],
        "access_token": page["access_token"],  # Page token from a long-lived user token: no expiry
    })
    print(f"Connected Instagram @{ig['username']} (via Facebook Page '{page['name']}')")


def instagram_only():
    graph = f"https://graph.instagram.com/{GRAPH_VERSION}"
    token = getpass.getpass("Instagram access token from your app's "
                            "'Generate token' button (hidden): ").strip()
    secret = getpass.getpass("Instagram App Secret, to make the token long-lived "
                             "(hidden, Enter to skip): ").strip()

    now = int(time.time())
    expires_at = now + 60 * DAY  # tokens from the app dashboard are already 60-day tokens
    if secret:
        data = requests.get("https://graph.instagram.com/access_token", timeout=30, params={
            "grant_type": "ig_exchange_token", "client_secret": secret,
            "access_token": token}).json()
        if "access_token" in data:
            token, expires_at = data["access_token"], now + int(data.get("expires_in", 60 * DAY))
        else:
            print("(Token was already long-lived; keeping it.)")

    me = requests.get(f"{graph}/me", timeout=30, params={
        "fields": "user_id,username", "access_token": token}).json()
    if "error" in me or "user_id" not in me:
        fail(me)
    save_json(IG_CONFIG, {
        "login": "instagram",
        "ig_user_id": str(me["user_id"]),
        "username": me["username"],
        "access_token": token,
        "renewed_at": now,
        "expires_at": expires_at,
    })
    print(f"Connected Instagram @{me['username']} (Instagram only, no Facebook). "
          "The login renews itself each week while you use the tool.")


print("How do you want to connect Instagram?\n"
      "  1) Through a Facebook Page (videos upload directly, login never expires)\n"
      "  2) Instagram only, no Facebook (needs cloudflared, login renews itself)")
choice = input("1 or 2: ").strip()
if choice == "1":
    facebook_linked()
elif choice == "2":
    instagram_only()
else:
    sys.exit("Please run again and type 1 or 2.")
print("Saved to", IG_CONFIG)

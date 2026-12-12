"""One-time LinkedIn login (repeat every 60 days). Opens a browser; you log in and allow.

Needs a LinkedIn developer app with the products "Share on LinkedIn" and
"Sign In with LinkedIn using OpenID Connect", and this redirect URL added under Auth:
    http://localhost:8765/callback
See README step 3.
"""
import getpass
import http.server
import secrets
import sys
import time
import urllib.parse
import webbrowser

import requests

from config import LI_CONFIG, save_json

REDIRECT = "http://localhost:8765/callback"
SCOPES = "openid profile w_member_social"

import os  # noqa: E402

client_id = input("LinkedIn Client ID: ").strip().strip("'\"")
client_secret = os.environ.get("LINKEDIN_CLIENT_SECRET", "").strip().strip("'\"")
if client_secret:
    print("Using the Client Secret from LINKEDIN_CLIENT_SECRET.")
else:
    client_secret = getpass.getpass(
        "LinkedIn Client Secret (hidden; if paste does nothing, right-click to paste): "
    ).strip().strip("'\"")
# Show only the shape, so a bad paste is easy to spot without revealing the secret.
print(f"Client ID: {client_id} ({len(client_id)} characters)")
print(f"Client Secret received: {len(client_secret)} characters, "
      f"starts with '{client_secret[:4]}'" if client_secret else "Client Secret is EMPTY")
if not client_id or not client_secret:
    sys.exit("Client ID and Client Secret are both needed (LinkedIn app -> Auth tab).")
state = secrets.token_urlsafe(16)
result = {}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        result.update({k: v[0] for k, v in q.items()})
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<h2>LinkedIn connected. You can close this tab.</h2>")

    def log_message(self, *args):
        pass


auth_url = "https://www.linkedin.com/oauth/v2/authorization?" + urllib.parse.urlencode({
    "response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT,
    "scope": SCOPES, "state": state,
})
server = http.server.HTTPServer(("localhost", 8765), Handler)
print("Opening LinkedIn in your browser...")
webbrowser.open(auth_url)
while "code" not in result and "error" not in result:
    server.handle_request()

if "error" in result:
    sys.exit(f"LinkedIn said no: {result.get('error_description', result['error'])}")
if result.get("state") != state:
    sys.exit("Login response did not match this request; try again.")

tok = requests.post("https://www.linkedin.com/oauth/v2/accessToken", timeout=30, data={
    "grant_type": "authorization_code", "code": result["code"], "redirect_uri": REDIRECT,
    "client_id": client_id, "client_secret": client_secret,
}).json()
if "access_token" not in tok:
    sys.exit(f"Token exchange failed: {tok}")

me = requests.get("https://api.linkedin.com/v2/userinfo", timeout=30,
                  headers={"Authorization": f"Bearer {tok['access_token']}"}).json()
if "sub" not in me:
    sys.exit(f"Could not read your profile: {me}")

save_json(LI_CONFIG, {
    "access_token": tok["access_token"],
    "expires_at": int(time.time()) + int(tok.get("expires_in", 0)),
    "person_urn": f"urn:li:person:{me['sub']}",
    "name": me.get("name"),
})
print(f"Connected LinkedIn: {me.get('name')} (login valid for "
      f"{int(tok.get('expires_in', 0)) // 86400} days)")
print("Saved to", LI_CONFIG)

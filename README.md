# social-uploader

**Let Claude post your videos and photos to YouTube, Instagram and LinkedIn, and read how they perform.**

social-uploader is an [MCP](https://modelcontextprotocol.io) server. Once it's connected, you can say:

> "Post `reel.mp4` to YouTube and Instagram, and share it on LinkedIn."

Claude checks the file, writes a title, description, tags and a caption for each platform, **shows you a preview**, and posts only after you say yes. Then it gives you the links.

It runs on your own computer with your own developer keys. Nothing goes through a third-party service, and your logins never leave your machine.

---

## What it can do

| | Post | Read stats |
|---|---|---|
| **YouTube** | Videos and Shorts: public, unlisted, private or scheduled; custom thumbnail | Views, likes, comments, watch time, retention curve, traffic sources |
| **Instagram** | Reels, photos, carousels (up to 20 photos/videos), Stories | Followers; per post: views, reach, likes, comments, saves, shares, Reel watch time |
| **LinkedIn** | Text, photo (1–20), video, PDF carousel and link posts on your profile | Not available (LinkedIn doesn't offer it to personal apps) |

<details>
<summary><b>All 13 tools</b></summary>

| Tool | What it does |
|---|---|
| `accounts_status` | Which accounts are connected, and when logins expire |
| `inspect_video` | Duration, size and resolution; whether it qualifies as a Short / Reel |
| `upload_youtube` | Upload a video to YouTube |
| `upload_instagram_reel` | Publish a Reel |
| `instagram_post` | Photo post, or a carousel of 2–20 photos/videos |
| `instagram_story` | Photo or video Story |
| `upload_linkedin` | Video post on LinkedIn |
| `linkedin_post` | Text, photo, PDF carousel or link post on LinkedIn |
| `post_everywhere` | One video to YouTube + Instagram (+ LinkedIn), each with its own text |
| `channel_stats` | Your recent YouTube uploads with views, likes and comments |
| `video_analytics` | YouTube Analytics for the channel or one video |
| `instagram_stats` | Your recent Instagram posts with their insights |
| `recent_uploads` | Everything posted through this tool, with links |

</details>

### Safety built in

- **Preview first, always.** Every posting tool returns a preview until it's called again with `confirmed=True`, and Claude is told never to do that without your OK.
- **Checks before posting:** title and caption length, Instagram's 5-hashtag limit, file type, and the right shape for Shorts and Reels.
- **Logins stay local:** they're stored in `~/.social-uploader/`, outside the project folder, so they can't be committed by accident.

---

## Setup

You need **Python 3.10+**, **ffmpeg** (for checking videos and converting photos) and **[Claude Code](https://claude.com/claude-code)** or Claude Desktop.

### Step 1: Install

```bash
git clone https://github.com/jayahareeswarreddy/social-uploader.git
cd social-uploader
pip install -r requirements.txt
```

Then connect only the platforms you want. Each takes 5–10 minutes.

### Step 2: Connect YouTube

1. Open the [Google Cloud Console](https://console.cloud.google.com), create a project, search for **YouTube Data API v3** and click **Enable**. To use the stats tools, enable **YouTube Analytics API** too.
2. Go to **Google Auth Platform → Overview → Get started**:
   - App name: anything, for example `social-uploader`. Support email: yours.
   - Audience: **External**. Contact email: yours. Accept the policy, then **Create**.
3. **Audience:** add your Gmail under **Test users**, then click **Publish app**. Otherwise the login expires every 7 days.
4. **Clients → Create client → Desktop app.** Download the JSON and save it as:
   ```
   ~/.social-uploader/youtube_client_secret.json
   ```
   On Windows that's `C:\Users\<you>\.social-uploader\youtube_client_secret.json`.
5. Run:
   ```bash
   python setup_youtube.py
   ```
   Log in with the account that owns your channel. On the *"Google hasn't verified this app"* screen, click **Advanced → Go to social-uploader**; that's expected for your own app.

> **YouTube limits:** until your Google project passes YouTube's free [API audit](https://support.google.com/youtube/contact/yt_api_form), uploads made through the API stay **private**; switch them to public in YouTube Studio. The default quota allows about **6 uploads a day**.

### Step 3: Connect LinkedIn

1. Log in to linkedin.com, then open **[Create an app](https://www.linkedin.com/developers/apps/new)**.
   - **LinkedIn Page:** type `Default Company Page` and pick **"Default Company Page for Individual Developer"** from the list. This page can't be changed later. Your posts still go to your own profile.
   - Add any square logo, accept the terms, and click **Create app**.
2. **Products** tab: request **Share on LinkedIn** and **Sign In with LinkedIn using OpenID Connect**. Both are approved instantly.
3. **Auth** tab: add this redirect URL and click **Update**:
   ```
   http://localhost:8765/callback
   ```
4. Copy the **Primary Client Secret** with the copy button, then run:
   ```bash
   # PowerShell
   $env:LINKEDIN_CLIENT_SECRET = "<your client secret>"
   # macOS / Linux
   export LINKEDIN_CLIENT_SECRET="<your client secret>"

   python setup_linkedin.py
   ```
   Enter your **Client ID**, click **Allow** in the browser, and you'll see `Connected LinkedIn: <your name>`.

   The secret goes in an environment variable because pasting into a hidden prompt can silently fail on Windows. If the script reports `invalid_client`, the secret didn't arrive intact.

> **LinkedIn limit:** personal apps get no refresh token, so the login lasts **60 days**. `accounts_status` shows the days left; run `setup_linkedin.py` again when it runs out.

### Step 4: Connect Instagram

Your Instagram must be a **Creator or Business** account (in the app: *Settings → Account type and tools → Switch to professional account*). Then pick one of two ways; `setup_instagram.py` asks which:

| | **A: Through a Facebook Page** | **B: Instagram only** |
|---|---|---|
| Facebook Page | Required | **Not needed** |
| Videos | Uploaded straight from your computer | Fetched by Instagram through a temporary link (needs cloudflared) |
| Login | Never expires | 60 days, renewed automatically each week while in use |

<details>
<summary><b>Option B: Instagram only (no Facebook)</b></summary>

1. At [Meta for Developers](https://developers.facebook.com/apps), create an app and choose the use case **Manage messaging & content on Instagram**. You need a free Meta developer login, but your Instagram stays unlinked from Facebook.
2. Open **Instagram → API setup with Instagram login**.
3. **App roles → Roles → Instagram Testers:** add your username. Accept the invite in Instagram under *Settings → Website permissions → Apps and websites → Tester invites*.
4. Under **Generate access tokens**, add your account and allow `instagram_business_basic`, `instagram_business_content_publish` and `instagram_business_manage_insights`. Copy the token.
5. Run `python setup_instagram.py`, choose **2**, and paste the token. Optionally add the Instagram App Secret when asked.

</details>

<details>
<summary><b>Option A: Through a Facebook Page</b></summary>

1. Link your professional Instagram to a Facebook Page (*Instagram → Settings → Accounts Center*).
2. At [Meta for Developers](https://developers.facebook.com/apps), create a **Business** app and add the **Instagram** product with **Facebook Login for Business**. Note the App ID and App Secret (*App settings → Basic*).
3. In the [Graph API Explorer](https://developers.facebook.com/tools/explorer), select your app and generate a token with `instagram_basic`, `instagram_content_publish`, `instagram_manage_insights`, `pages_show_list`, `pages_read_engagement` and `business_management`. Tick your Page and Instagram account.
4. Run `python setup_instagram.py`, choose **1**, and paste the App ID, App Secret and token. You get a Page token that doesn't expire.

</details>

**cloudflared:** Instagram only accepts photos (and, with option B, videos) from a web link. For each post, the tool shares just that file through a free [Cloudflare quick tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/do-more-with-tunnels/trycloudflare/) at a random address, and closes it once Instagram has downloaded it. No Cloudflare account is needed. Install [cloudflared](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/) and either put it on your PATH or set `CLOUDFLARED` to its full path.

### Step 5: Add it to Claude

**Claude Code:**
```bash
claude mcp add --scope user social-uploader -- python /full/path/to/social-uploader/server.py
```
If `claude` isn't on your PATH but you use the VS Code extension, run the same command with the `claude.exe` inside `~/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/`.

**Claude Desktop:** add this to `claude_desktop_config.json`:
```json
{
  "mcpServers": {
    "social-uploader": {
      "command": "python",
      "args": ["/full/path/to/social-uploader/server.py"]
    }
  }
}
```

Restart Claude, then ask: **"check my social accounts"**.

---

## Using it

```text
Post ~/Videos/attention.mp4 to YouTube and Instagram.
Make a LinkedIn post about my new project, with these 3 screenshots.
Turn slides.pdf into a LinkedIn carousel.
Post these 5 photos as an Instagram carousel.
How did my last 10 Shorts do? Which hooks worked best?
Which Instagram reels got the most saves this month?
```

---

## Limits and notes

- **Instagram:** Reels must be 3 seconds to 15 minutes, MP4/MOV (H.264 + AAC); 9:16 looks best. There's no draft mode, so a confirmed post goes live immediately. Up to 5 hashtags per post.
- **LinkedIn:** posts go live immediately. Hashtags and special characters are converted to LinkedIn's text format automatically.
- **YouTube:** see the audit and quota note in step 2.
- **Settings you can override with environment variables:** `SOCIAL_UPLOADER_HOME` (where logins are kept), `IG_GRAPH_VERSION` (default `v25.0`), `LINKEDIN_VERSION` (default `202606`), `CLOUDFLARED`.

## Development

```bash
pip install -r requirements.txt pytest
pytest
```

The tests run offline: no accounts, no network.

## License

[MIT](LICENSE)

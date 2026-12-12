"""Give a local file a temporary public https link, for APIs that only fetch from a URL.

Serves only the named files, under a random path, through a Cloudflare quick tunnel
(free, no account). Everything is shut down when the `with` block ends.
"""
import contextlib
import http.server
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path

import requests

def _exe() -> str:
    exe = os.environ.get("CLOUDFLARED") or shutil.which("cloudflared")
    if exe:
        return exe
    raise RuntimeError("cloudflared not found. Install it and put it on PATH, "
                       "or set CLOUDFLARED to its full path.")


def _wait_public_dns(host: str, deadline: float) -> None:
    """Wait until public DNS (Cloudflare's DNS-over-HTTPS) resolves the new hostname."""
    while time.time() < deadline:
        try:
            r = requests.get("https://cloudflare-dns.com/dns-query", timeout=10,
                             params={"name": host, "type": "A"},
                             headers={"accept": "application/dns-json"})
            if r.json().get("Answer"):
                time.sleep(3)
                return
        except (requests.RequestException, ValueError):
            pass
        time.sleep(2)
    raise RuntimeError(f"Tunnel {host} did not appear in public DNS in time.")


@contextlib.contextmanager
def public_urls(paths: list[str], wait_s: int = 60):
    """Yield one public URL per file in `paths`."""
    token = secrets.token_urlsafe(24)
    files = {f"/{token}/{i}{Path(p).suffix.lower()}": Path(p) for i, p in enumerate(paths)}

    class Handler(http.server.BaseHTTPRequestHandler):
        def _serve(self, body: bool):
            f = files.get(self.path.split("?")[0])
            if not f:
                self.send_error(404)
                return
            ctype = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
                     ".mp4": "video/mp4", ".mov": "video/quicktime",
                     ".pdf": "application/pdf"}.get(f.suffix.lower(), "application/octet-stream")
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(f.stat().st_size))
            self.end_headers()
            if body:
                with f.open("rb") as fh:
                    shutil.copyfileobj(fh, self.wfile)

        def do_GET(self):
            self._serve(True)

        def do_HEAD(self):
            self._serve(False)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    proc = subprocess.Popen(
        [_exe(), "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        # Wait for the URL and for a live connection to Cloudflare. Reachability is not
        # checked from this PC: the platform fetches the file from its own servers, and
        # some local DNS resolvers block or lag on trycloudflare.com names.
        base, registered, deadline = None, False, time.time() + wait_s
        while time.time() < deadline and not (base and registered):
            line = proc.stderr.readline()
            if not line and proc.poll() is not None:
                break
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
            if m:
                base = m.group(0)
            if "Registered tunnel connection" in line:
                registered = True
        if not (base and registered):
            raise RuntimeError("cloudflared did not open a tunnel.")
        # keep draining cloudflared's log so it never blocks on a full pipe
        threading.Thread(target=lambda: [None for _ in proc.stderr], daemon=True).start()
        _wait_public_dns(base[len("https://"):], deadline)
        yield [base + route for route in files]
    finally:
        proc.terminate()
        server.shutdown()

"""Downloads STALKER's mods (built DLLs) from their public releases and checks them."""
from __future__ import annotations

import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from . import H3Error, __version__

REPO = "STALKERLOVESONG/FootlongMods-releases"
MAX_FILE = 64 << 20
HOSTS = ("github.com", "githubusercontent.com")


def fetch(url: str, limit: int = MAX_FILE) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"H3Loader/{__version__}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read(limit + 1)
    except (urllib.error.URLError, OSError) as exc:
        raise H3Error(f"Download failed: {url} ({exc}). Check your internet connection.") from exc
    if len(data) > limit:
        raise H3Error(f"{url} is bigger than expected; not using it.")
    return data


def latest(get=fetch, repo: str = REPO) -> tuple[str, dict[str, bytes]]:
    """(version, {name: data}) of the newest release. Every file must match manifest.json."""
    try:
        release = json.loads(get(f"https://api.github.com/repos/{repo}/releases/latest", 4 << 20))
        urls = {a["name"]: a["browser_download_url"] for a in release["assets"]}
        listing = json.loads(get(urls["manifest.json"], 1 << 20).decode("utf-8-sig"))
        version, files = str(listing["version"]), list(listing["files"])
        wanted = [(str(f["name"]), str(f["sha256"]).lower()) for f in files]
    except (KeyError, TypeError, ValueError) as exc:
        raise H3Error("The mod release has no usable manifest.json; no mods were installed.") from exc
    out: dict[str, bytes] = {}
    for name, sha in wanted:
        if not re.fullmatch(r"[A-Za-z0-9_.\-]+\.dll", name):
            raise H3Error(f"The mod release lists a file that isn't a plain DLL ({name!r}); no mods were installed.")
        url = urls.get(name, "")
        part = urllib.parse.urlsplit(url)
        host = part.hostname or ""
        if part.scheme != "https" or not any(host == h or host.endswith("." + h) for h in HOSTS):
            raise H3Error(f"The mod release has no download for {name}; no mods were installed.")
        data = get(url, MAX_FILE)
        if hashlib.sha256(data).hexdigest() != sha:
            raise H3Error(f"{name} doesn't match its SHA-256 in manifest.json; no mods were installed.")
        out[name] = data
    if not out:
        raise H3Error("The mod release is empty; no mods were installed.")
    return version, out

#!/usr/bin/env python3
"""Resolve Spotify track/album/playlist links into YouTube search queries.

Reads one JSON line on stdin:

    {"urls": ["https://open.spotify.com/track/<id>", "https://www.youtube.com/watch?v=<id>"]}

For each Spotify link it fetches the server-rendered embed page
(https://open.spotify.com/embed/<kind>/<id>), reads the __NEXT_DATA__ JSON, and
turns every track into a `ytsearch1:<artist> - <title>` query. Non-Spotify
URLs are passed through unchanged, so a mixed paste works too. Albums and
playlists expand to one query per track (Spotify's embed caps the list at 50,
and the cap is enforced here as well). Responses are read with a hard byte
limit so a hostile or broken server cannot exhaust memory.

Prints one JSON line on stdout:

    {"ok": true, "urls": ["ytsearch1:...", ...], "resolved": N}

The media title never enters a child process; it only appears inside the
`ytsearch1:` URL that yt-dlp receives, exactly like a link the user pasted.
"""
from __future__ import annotations

import json
import re
import sys
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

KINDS = ("track", "album", "playlist")

# Spotify's embed page is a few hundred kilobytes; anything larger is not a
# page this resolver can use. The bounded read keeps a hostile or broken
# response from being buffered whole in memory.
MAX_BYTES = 4 * 1024 * 1024
# Spotify's own embed caps albums and playlists at 50 tracks; enforce the cap
# here so a tampered response cannot expand without bound.
MAX_TRACKS = 50


def log(message: str) -> None:
    print(f"spotify-resolve: {message}", file=sys.stderr)


def fetch(url: str) -> tuple[str, str]:
    """Return (html text, final url). urllib follows redirects.

    Reads at most MAX_BYTES; an oversized response is rejected instead of
    being buffered whole."""
    request = urllib.request.Request(
        url, headers={"User-Agent": UA, "Accept-Language": "en"})
    with urllib.request.urlopen(request, timeout=20) as response:
        declared = response.headers.get("Content-Length")
        if declared is not None and str(declared).isdigit() and int(declared) > MAX_BYTES:
            raise ValueError("response too large")
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("response too large")
        return data.decode("utf-8", "replace"), response.geturl()


def is_spotify(url: str) -> bool:
    low = url.lower()
    if re.match(r"^https?://spotify\.link/", low):
        return True
    if re.match(r"^https?://(open\.spotify\.com|spotify\.com)/", low):
        return bool(re.search(r"/(track|album|playlist)/", low))
    return False


def normalize_space(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("\u00a0", " ")).strip()


def normalize(url: str) -> tuple[str, str]:
    """Return (kind, id), resolving spotify.link shortlinks and /embed/ and
    /intl-xx/ prefixes."""
    parsed = urllib.parse.urlsplit(url.strip())
    if (parsed.hostname or "").lower() == "spotify.link":
        _, final_url = fetch(url.strip())
        parsed = urllib.parse.urlsplit(final_url)

    parts = [p for p in parsed.path.split("/") if p]
    if not parts:
        raise ValueError("empty path")
    if parts[0].lower() == "embed":
        parts = parts[1:]
    if len(parts) >= 2 and re.fullmatch(r"intl-[A-Za-z]{2}(-[A-Za-z]{2})?", parts[0]):
        parts = parts[1:]
    if not parts or parts[0].lower() not in KINDS:
        raise ValueError("unsupported spotify path")
    kind = parts[0].lower()
    if len(parts) < 2 or not parts[1]:
        raise ValueError("missing id")
    return kind, parts[1]


def extract_next_data(html: str):
    match = re.search(
        r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
        html, re.S)
    if not match:
        return None
    return json.loads(match.group(1))


def query_for(title: str, authors: str) -> str:
    title = normalize_space(title)
    authors = normalize_space(authors)
    if not authors:
        return f"ytsearch1:{title}" if title else ""
    if not title:
        return f"ytsearch1:{authors}"
    return f"ytsearch1:{authors} - {title}"


def queries_for(kind: str, entity_id: str) -> list[str]:
    html, _final = fetch(f"https://open.spotify.com/embed/{kind}/{entity_id}")
    data = extract_next_data(html)
    if not data:
        raise ValueError("no embed data")
    entity = (data.get("props", {}).get("pageProps", {})
              .get("state", {}).get("data", {}).get("entity"))
    if not entity:
        raise ValueError("no entity")

    if entity.get("type") == "track":
        title = entity.get("title") or entity.get("name") or ""
        artists = ", ".join(
            a.get("name", "") for a in entity.get("artists") or []
            if isinstance(a, dict) and a.get("name"))
        query = query_for(title, artists)
        return [query] if query else []

    tracks = entity.get("trackList")
    if not isinstance(tracks, list):
        tracks = []
    queries = []
    for track in tracks[:MAX_TRACKS]:
        if not isinstance(track, dict):
            continue
        query = query_for(track.get("title") or "", track.get("subtitle") or "")
        if query:
            queries.append(query)
    return queries


def resolve_urls(urls: list) -> list[str]:
    resolved: list[str] = []
    for url in urls:
        value = str(url or "").strip()
        if not value:
            continue
        if not is_spotify(value):
            resolved.append(value)
            continue
        try:
            kind, entity_id = normalize(value)
            resolved.extend(queries_for(kind, entity_id))
        except Exception:
            log("skipped an unresolved Spotify link")
    return resolved


def main() -> int:
    line = sys.stdin.readline()
    if not line.strip():
        log("missing input")
        return 2
    try:
        payload = json.loads(line)
        urls = payload.get("urls")
        if not isinstance(urls, list) or not urls:
            raise ValueError("missing urls")
    except Exception:
        log("invalid input")
        return 2

    resolved = resolve_urls(urls)
    if not resolved:
        log("nothing could be resolved")
        return 1
    print(json.dumps({"ok": True, "urls": resolved, "resolved": len(resolved)}))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        # Never emit a traceback that could contain a URL or title.
        log("internal failure")
        sys.exit(1)

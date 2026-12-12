#!/usr/bin/env python3
"""Regression tests for the Spotify link resolver.

Run from the plugin root:
    python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
HELPER = PLUGIN / "bin" / "spotify-resolve.py"


def load_module():
    spec = importlib.util.spec_from_file_location("spotify_resolve", str(HELPER))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def embed_html(entity: dict) -> str:
    payload = {
        "props": {"pageProps": {"state": {"data": {"entity": entity}}}},
    }
    return ('<html><head><title>x</title></head><body>'
            f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(payload)}</script>'
            '</body></html>')


def track_entity(title: str, artists: list[str]) -> dict:
    return {"type": "track", "title": title, "name": title,
            "artists": [{"name": name} for name in artists]}


def playlist_entity(tracks: list[tuple[str, str]]) -> dict:
    return {"type": "playlist", "name": "P",
            "trackList": [{"title": t, "subtitle": s} for t, s in tracks]}


class SpotifyResolveTests(unittest.TestCase):
    def test_track_becomes_one_search(self) -> None:
        mod = load_module()
        mod.fetch = lambda url: (embed_html(track_entity("Blinding Lights", ["The Weeknd"])), url)

        result = mod.queries_for("track", "id")

        self.assertEqual(result, ["ytsearch1:The Weeknd - Blinding Lights"])

    def test_playlist_expands_every_track(self) -> None:
        mod = load_module()
        mod.fetch = lambda url: (
            embed_html(playlist_entity([("DtMF", "Bad Bunny"), ("Housewife", "Tate McRae")])), url)

        result = mod.queries_for("playlist", "id")

        self.assertEqual(len(result), 2)
        self.assertEqual(result[0], "ytsearch1:Bad Bunny - DtMF")
        self.assertEqual(result[1], "ytsearch1:Tate McRae - Housewife")

    def test_album_track_without_artist_uses_title(self) -> None:
        mod = load_module()
        mod.fetch = lambda url: (embed_html(track_entity("Untitled", [])), url)

        result = mod.queries_for("track", "id")

        self.assertEqual(result, ["ytsearch1:Untitled"])

    def test_track_without_title_or_artist_is_dropped(self) -> None:
        mod = load_module()
        mod.fetch = lambda url: (embed_html(track_entity("", [])), url)

        result = mod.queries_for("track", "id")

        self.assertEqual(result, [])

    def test_normalize_strips_embed_and_intl(self) -> None:
        mod = load_module()
        mod.fetch = lambda url: (embed_html(track_entity("T", ["A"])), url)

        self.assertEqual(mod.normalize("https://open.spotify.com/intl-de/track/abc?x=1"), ("track", "abc"))
        self.assertEqual(mod.normalize("https://open.spotify.com/embed/album/def"), ("album", "def"))

    def test_spotify_link_shortlink_follows_redirect(self) -> None:
        mod = load_module()
        redirects = {"https://spotify.link/short": "https://open.spotify.com/track/abc?go=1"}
        mod.fetch = lambda url: (
            embed_html(track_entity("T", ["A"])), redirects.get(url, url))

        kind, entity_id = mod.normalize("https://spotify.link/short")

        self.assertEqual((kind, entity_id), ("track", "abc"))

    def test_mixed_urls_pass_non_spotify_through(self) -> None:
        mod = load_module()
        calls = []
        def fake_fetch(url):
            calls.append(url)
            return embed_html(track_entity("Blinding Lights", ["The Weeknd"])), url
        mod.fetch = fake_fetch

        result = mod.resolve_urls([
            "https://open.spotify.com/track/abc",
            "https://www.youtube.com/watch?v=video",
        ])

        self.assertEqual(len(result), 2)
        self.assertEqual(result[1], "https://www.youtube.com/watch?v=video")
        self.assertEqual(result[0], "ytsearch1:The Weeknd - Blinding Lights")

    def test_artist_and_show_links_are_not_spotify(self) -> None:
        mod = load_module()
        mod.fetch = None

        self.assertFalse(mod.is_spotify("https://open.spotify.com/artist/abc"))
        self.assertFalse(mod.is_spotify("https://open.spotify.com/show/abc"))
        self.assertTrue(mod.is_spotify("https://open.spotify.com/playlist/abc"))

    def test_failed_spotify_link_is_skipped_not_fatal(self) -> None:
        mod = load_module()

        def fake_fetch(url):
            raise OSError("network down")
        mod.fetch = fake_fetch

        result = mod.resolve_urls([
            "https://open.spotify.com/track/broken",
            "https://www.youtube.com/watch?v=ok",
        ])

        self.assertEqual(result, ["https://www.youtube.com/watch?v=ok"])

    def test_playlist_expansion_is_capped(self) -> None:
        mod = load_module()
        tracks = [(f"Title {i}", f"Artist {i}") for i in range(60)]
        mod.fetch = lambda url: (embed_html(playlist_entity(tracks)), url)

        result = mod.queries_for("playlist", "id")

        self.assertEqual(len(result), mod.MAX_TRACKS)

    def test_fetch_rejects_declared_oversized_response(self) -> None:
        mod = load_module()

        class Response:
            headers = {"Content-Length": str(10 * 1024 * 1024)}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, size=-1):
                raise AssertionError("an oversized response must not be read")

            def geturl(self):
                return "https://open.spotify.com/embed/track/x"

        original = mod.urllib.request.urlopen
        try:
            mod.urllib.request.urlopen = lambda *args, **kwargs: Response()
            with self.assertRaises(ValueError):
                mod.fetch("https://open.spotify.com/embed/track/x")
        finally:
            mod.urllib.request.urlopen = original

    def test_fetch_caps_response_without_length(self) -> None:
        mod = load_module()

        class Response:
            headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, size=-1):
                # Simulate a server that streams far past the byte limit.
                return b"x" * max(size, 0)

            def geturl(self):
                return "https://open.spotify.com/embed/track/x"

        original = mod.urllib.request.urlopen
        try:
            mod.urllib.request.urlopen = lambda *args, **kwargs: Response()
            with self.assertRaises(ValueError):
                mod.fetch("https://open.spotify.com/embed/track/x")
        finally:
            mod.urllib.request.urlopen = original


if __name__ == "__main__":
    unittest.main()

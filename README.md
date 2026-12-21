# yt-dlp Downloads for Omarchy

A bar widget for [Omarchy](https://omarchy.org/) that downloads audio and video
with `yt-dlp` without leaving the desktop.

- Audio: **Opus** (default), MP3, FLAC, ALAC, WavPack, M4A (AAC), WAV,
  AC-3 (Dolby Digital) and E-AC-3 (Dolby Digital Plus, experimental)
- Video: MP4, MKV, WebM, AV1 and VP9
- Best-available quality by default; lower bitrates and resolution caps per download
- AV1, VP9, WavPack and the Dolby formats are converted by FFmpeg in the same
  private, no-title-in-argv pipeline as the metadata step
- Separate default folders for audio and video, editable per download, with a
  native folder picker and one-click shortcuts for extra folders
- One-at-a-time queue that keeps running when the popup closes; the bar shows
  live progress and the queue has cancel/retry/open-folder actions
- Clipboard prefill, native completion notifications, metadata and cover art
- Playlist downloads, browser-cookie support, and a configurable filename template
- **Spotify link bypass**: paste a Spotify track, album or playlist link and it
  resolves to YouTube search matches and downloads them (see below)

## Requirements

- Omarchy 4.x (the Quickshell shell with the plugin system)
- `yt-dlp` and `ffmpeg` (both are present on a stock Omarchy install)
- `python-mutagen` for Opus cover art and Opus text tags, and for FLAC cover
  art (MP3/M4A cover art works without it)
- `zenity` for the folder picker (stock Omarchy install)
- `wl-paste` for clipboard prefill (stock Omarchy install)

Check the shell can see both download tools:

```bash
yt-dlp --version
ffmpeg -version
```

## Install

Install from GitHub:

```bash
omarchy plugin add https://github.com/Alibest69420/omarchy-ytdlp.git --enable
```

Or install a local checkout by copying this directory to
`~/.config/omarchy/plugins/ddrglazer.ytdlp/`, then:

```bash
omarchy-shell shell rescanPlugins
omarchy plugin enable ddrglazer.ytdlp
```

It lands in the left side of the bar by default. Move it with:

```bash
omarchy bar move ddrglazer.ytdlp --section right --index 4
```

### Choose placement during install

Omarchy's own installer only clones and enables a plugin; it does not run
repository install hooks or ask where the widget should go. This repo includes
a small helper that runs after installation and asks for the bar section:

```bash
omarchy plugin add https://github.com/Alibest69420/omarchy-ytdlp.git --enable --yes
~/.config/omarchy/plugins/ddrglazer.ytdlp/install.sh
```

It offers **left**, **right**, or **center** (default: left). For unattended
installs:

```bash
~/.config/omarchy/plugins/ddrglazer.ytdlp/install.sh right
```

The helper uses the normal `omarchy plugin add` and `omarchy bar move`
commands and leaves saved settings untouched.

## Remove

```bash
omarchy plugin disable ddrglazer.ytdlp
omarchy plugin remove ddrglazer.ytdlp --yes
```

`disable` takes it off the bar; `remove` deletes the plugin folder. Saved
settings remain in `~/.config/omarchy/shell.json`; delete the
`ddrglazer.ytdlp` entry there if you want to clear them too.

## Safety

This plugin runs unsandboxed inside `omarchy-shell`, like every Omarchy shell
plugin. It:

- writes only its own inline entry in `~/.config/omarchy/shell.json`, and only
  when you press **Apply** in settings
- writes downloads only to folders you choose
- never requests elevated privileges and does not modify system configuration
- invokes `yt-dlp`, `ffmpeg`, `zenity`, `wl-paste`, `xdg-open`, `stat`, and
  `omarchy-notification-send`

`yt-dlp` downloads from the URLs you paste, so normal network access applies.

## Use

- **Left-click** the bar icon to open the downloader.
- **Right-click** to open settings.
- **Middle-click** to open the last completed download folder.
- Paste a link, choose format, quality and folder, press **Enter** or
  **Download**. Multiple links can be pasted separated by spaces or commas.
- The popup can be closed while a download runs; progress stays in the bar.
- Click the gear, or right-click the bar icon, for defaults, folders, cookies
  and output options.
- Paste a Spotify `track`, `album` or `playlist` link (or a `spotify.link`
  shortlink) and it is resolved to YouTube search matches and downloaded at
  the same format/quality/folder.
- Before downloading, the plugin checks the files the job will write. If one
  already exists in the output folder (including a converted file that would
  replace an existing one), the download pauses with a "<name> already exists
  in the same directory" notice and the popup opens with **Continue** (replace
  the listed files) and **Stop** (keep them) buttons. Nothing is downloaded
  or replaced until you choose. Every conflicting file is
  listed under the row (collapsible with the caret button), so you can see
  exactly what would be replaced before choosing. **Continue only replaces
  the files you were shown**; any other file that appears afterwards is refused
  rather than replaced, and every other output is published atomically without
  replacing an existing file. Stopping keeps the reason visible on the job row.

## Spotify link bypass

Spotify does not expose downloadable streams, so a Spotify link is translated
before it reaches yt-dlp. The plugin fetches the public, server-rendered
Spotify embed page for the link, reads the track list from it (no Spotify
account or API key needed), and enqueues one `ytsearch1:"artist - title"`
YouTube search per track. Non-Spotify links in the same paste pass through
unchanged.

- A **track** becomes one download (the top YouTube match).
- An **album or playlist** becomes one download per track. Spotify's embed
  limits the list to 50 tracks, which also caps how much is queued at once;
  the resolver enforces the same 50-track cap itself.
- Embed responses are read with a hard 4 MiB byte limit, so a broken or
  hostile response cannot exhaust memory.
- The match is YouTube's best result for the search, so a rare track may
  surface a cover, lyric video or live version. There is no way to force the
  exact release through this route.
- Resolution uses the embed page's own metadata, so a title never enters a
  child process command line; it only appears in the `ytsearch1:` URL that
  yt-dlp receives, exactly like a pasted link.

## Quality notes

- **Opus "best"** re-encodes at 192 kbps only when the source is not already
  Opus; yt-dlp copies a matching source stream instead of re-encoding it.
  Cover art for Opus and FLAC needs `python-mutagen`; without it the plugin
  skips the cover instead of failing the download.

## Private metadata

The **Write metadata tags** setting does not use yt-dlp's `--embed-metadata`.
Instead:

1. yt-dlp writes an info JSON and thumbnail into a mode-0700 tmpfs directory.
2. yt-dlp reports the exact final `filepath` and `infojson_filename` for every
   item, including playlist items. The helper receives that explicit manifest
   on stdin and never searches the filesystem by remote ID.
3. The file, info and title markers are JSON-encoded, so a malicious title or
   path cannot inject extra manifest lines.
4. `bin/embed-metadata.py` writes tags with mutagen (Opus) or an ffmetadata file
   passed to ffmpeg (MP3, FLAC, ALAC, WavPack, M4A, WAV, MP4, MKV, WebM, AV1,
   VP9). Raw AC-3/E-AC-3 streams cannot carry tags or cover art, so those are
   skipped instead of failing the download. Every target must
   resolve inside the selected output folder, be a regular file with one link,
   and contain no symlinks or parent components.
5. The helper overwrites and deletes the info JSON, ffmetadata file, leftover
   thumbnails and the temporary directory immediately after the tags are written.

Downloads never write directly into the chosen folder. yt-dlp writes into a
fresh mode-0700 staging directory inside it; `bin/publish-downloads.py` then
moves each file to its final path. Only destinations you approved may be
replaced (atomic `os.replace`); every other output is published atomically with
`os.link`, which refuses a file that appeared mid-run instead of overwriting
it. The staging directory is removed when the job finishes.

With an ID-only filename template, the title, artist and tag values never enter
a child process command line. The media URL is still passed to yt-dlp as usual.
The embedded tags remain in the media file by design. For private media, use
`%(id)s.%(ext)s` and keep the download folder at mode 0700 so other local users
cannot read the file or its tags.

The regression suite is runnable without the shell:

```bash
python3 -m unittest discover -s tests -v
```

It covers malicious IDs (`../`, `*`, `?`, `[]`), parent-component targets,
absolute paths, symlinks and hard links, with decoy files outside the output
directory that must remain unchanged.
- **MP3 "best"** uses V0 VBR (roughly 245 kbps). Choosing 320/256/192/128/96
  kbps forces a CBR transcode.
- **M4A "best"** keeps a matching AAC source; otherwise it re-encodes at the
  best setting. Lower bitrates are available.
- **FLAC and WAV** are lossless containers, but sources are usually lossy. The
  conversion preserves what the source has; it cannot restore detail. The
  popup says this when either is selected.
- **Video** downloads the best video and best audio streams with yt-dlp, capped
  at the resolution you choose. MP4 prefers MP4/AAC streams and remuxes
  single-file sources into MP4; MKV accepts the best available streams and
  remuxes them into MKV; WebM keeps WebM sources and re-encodes other sources
  to WebM, since WebM only supports VP8/VP9/AV1 video with Vorbis/Opus audio.
- **AV1 and VP9** re-encode the downloaded video with FFmpeg (SVT-AV1 and
  libvpx-vp9) into MKV and copy the audio. Both are open, royalty-free codecs;
  the encode is slower than a plain remux, which the popup notes.
- **AC-3 and E-AC-3** are converted by FFmpeg's open Dolby encoders from a
  lossless WAV intermediate. Raw Dolby streams have no tag facility, so text
  tags and cover art are skipped; the download still completes. E-AC-3 uses
  FFmpeg's experimental Dolby Digital Plus encoder, and the format itself is a
  proprietary Dolby specification.
- **ALAC and WavPack** are lossless. ALAC lands in an M4A container (like AAC)
  and keeps cover art; WavPack keeps text tags but skips cover art.

## Dolby formats & legal notice

The plugin does not implement any Dolby codec itself. AC-3 and E-AC-3 are
produced by invoking FFmpeg's open-source `ac3` / `eac3` encoders, which must
be present on your system (they are on a stock Omarchy install).

- **"Dolby", "Dolby Digital" and "Dolby Digital Plus" are trademarks of
  Dolby Laboratories.** This plugin is not affiliated with, endorsed by, or
  sponsored by Dolby Laboratories. The names are used only to identify the
  audio formats.
- **AC-3 (Dolby Digital)** core patents have largely expired, but **E-AC-3
  (Dolby Digital Plus)** is a proprietary format whose patent status varies by
  jurisdiction. Check applicable law in your country before using it.
- **You are responsible for your own use.** The plugin only shells out to
  ffmpeg and yt-dlp; it does not distribute any Dolby code or binaries.

## Settings

The settings page writes plain values into this widget's inline entry in
`~/.config/omarchy/shell.json`. Defaults:

| Key | Default | Meaning |
| --- | --- | --- |
| `barIconSize` | `16` | Bar glyph size in pixels (12–22) |
| `defaultFormat` | `opus` | Format for new downloads |
| `defaultQuality` | `best` | Quality for new downloads |
| `audioDir` | `~/Music` | Default audio folder |
| `videoDir` | `~/Videos` | Default video folder |
| `favorites` | empty | Comma-separated extra folder shortcuts |
| `filenameTemplate` | `%(title)s.%(ext)s` | Relative yt-dlp output template (no absolute path, `..`, or `TYPE:` prefix) |
| `cookiesBrowser` | `none` | `chromium`, `chrome`, `brave`, `firefox`, or `edge` |
| `playlists` | `false` | Download full playlists |
| `embedMetadata` | `true` | Write tags |
| `embedThumbnail` | `true` | Embed cover art in audio |
| `notifications` | `true` | Desktop notification on finish/failure |
| `autoPaste` | `true` | Prefill an empty field from the clipboard |

The filename template must stay relative to the output folder: absolute paths,
`..` components and `TYPE:` prefixes are rejected before yt-dlp is started,
because they would override the staging path. `$` is rejected in the template
and in the output/temporary paths: yt-dlp expands environment variables before
preparing filenames, so a relative-looking template could otherwise become
absolute. yt-dlp is also invoked with `--ignore-config`, so a local yt-dlp
config file cannot reintroduce path or filesystem options that bypass staging.

## IPC

The plugin exposes a `ddrglazer.ytdlp` IPC target:

Bar widgets register their own IPC target, so call it directly rather than
through the shell target:

```bash
# Open the popup
quickshell ipc -p /usr/share/omarchy/shell call ddrglazer.ytdlp open

# Download a URL with current defaults
quickshell ipc -p /usr/share/omarchy/shell call ddrglazer.ytdlp download "https://example.com/video"

# Full control (JSON string)
quickshell ipc -p /usr/share/omarchy/shell call ddrglazer.ytdlp enqueue \
  '{"urls":["https://example.com/video"],"format":"flac","quality":"best","dir":"~/Music/Lossless"}'

# Queue state as JSON
quickshell ipc -p /usr/share/omarchy/shell call ddrglazer.ytdlp status
```

Queue state is in memory: restarting the shell (`omarchy restart shell`) stops
active downloads and clears the queue. Finished files stay in their folders.

## Files

```
manifest.json      Plugin metadata and defaults
Panel.qml          Bar widget, popup lifecycle, notifications, IPC
DownloadEngine.qml Sequential yt-dlp queue, progress parsing, ffmpeg conversion step
bin/check-destinations.py Pre-download check for destination files that already exist
bin/convert-media.py  Private ffmpeg conversion for AC-3, E-AC-3, WavPack, AV1, VP9
bin/embed-metadata.py Private tmpfs metadata helper and cleanup
bin/spotify-resolve.py Spotify link -> ytsearch resolver
tests/             Regression tests for path confinement and link rejection
install.sh         Installer wrapper with bar placement prompt
Card.qml           Download popup
GroupedDropdown.qml Format picker with "Video" / "Audio" sections
JobRow.qml         One queue row (including the Continue/Stop conflict prompt)
Settings.qml       Settings page
SettingsToggle.qml Small labeled switch used by settings
Formats.js         Format/quality catalogue and display helpers
.qmllint.ini       Shared qmllint settings (mirrors omarchy-shell's)
```

## License

MIT. See [LICENSE](LICENSE).

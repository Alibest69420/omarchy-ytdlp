.pragma library

// Format catalogue and display helpers shared by the panel, the popup and the
// settings page. Audio formats are downloaded with yt-dlp -x, video formats
// with yt-dlp's best video + best audio selectors.

var AUDIO_FORMATS = [
  { value: "opus", label: "Opus" },
  { value: "mp3", label: "MP3" },
  { value: "flac", label: "FLAC" },
  { value: "alac", label: "ALAC" },
  { value: "wv", label: "WavPack" },
  { value: "m4a", label: "M4A (AAC)" },
  { value: "wav", label: "WAV" },
  { value: "ac3", label: "AC-3 (Dolby Digital)" },
  { value: "eac3", label: "E-AC-3 (experimental)" }
]

var VIDEO_FORMATS = [
  { value: "mp4", label: "MP4" },
  { value: "mkv", label: "MKV" },
  { value: "webm", label: "WebM" },
  { value: "av1", label: "AV1 (MKV)" },
  { value: "vp9", label: "VP9 (MKV)" }
]

var SHORT_LABELS = {
  opus: "OPUS",
  mp3: "MP3",
  flac: "FLAC",
  alac: "ALAC",
  wv: "WV",
  m4a: "M4A",
  wav: "WAV",
  ac3: "AC-3",
  eac3: "E-AC-3",
  mp4: "MP4",
  mkv: "MKV",
  webm: "WEBM",
  av1: "AV1",
  vp9: "VP9"
}

function allFormats() {
  return AUDIO_FORMATS.concat(VIDEO_FORMATS)
}

// The format picker renders two titled sections. Header entries carry
// `header: true` and no `value`, so the grouped dropdown knows not to select
// them. Internal logic below keeps using the flattened allFormats().
function groupedFormats() {
  var list = [{ header: true, label: "Video" }]
  for (var i = 0; i < VIDEO_FORMATS.length; i++) list.push(VIDEO_FORMATS[i])
  list.push({ header: true, label: "Audio" })
  for (var j = 0; j < AUDIO_FORMATS.length; j++) list.push(AUDIO_FORMATS[j])
  return list
}

function formatEntry(format) {
  var all = allFormats()
  for (var i = 0; i < all.length; i++)
    if (all[i].value === format) return all[i]
  return all[0]
}

function hasFormat(format) {
  return allFormats().some(function(entry) { return entry.value === format })
}

function formatLabel(format) {
  return formatEntry(format).label
}

function shortLabel(format) {
  return SHORT_LABELS[String(format)] || String(format || "").toUpperCase()
}

function isVideo(format) {
  return VIDEO_FORMATS.some(function(entry) { return entry.value === format })
}

function isAudio(format) {
  return !isVideo(format)
}

function isLosslessContainer(format) {
  return format === "flac" || format === "wav" || format === "alac" || format === "wv"
}

// Codecs yt-dlp's -x/--audio-format cannot produce directly. They are first
// extracted to a lossless WAV and converted in a private ffmpeg step.
function extractFormat(format) {
  if (format === "ac3" || format === "eac3" || format === "wv") return "wav"
  return format
}

// The extension of the file a finished job leaves behind. yt-dlp reports the
// source extension for audio extraction, so the destination is rebuilt with
// this one. ALAC is an M4A container; AV1 and VP9 are written as MKV.
function finalExt(format) {
  if (format === "alac") return "m4a"
  if (format === "av1" || format === "vp9") return "mkv"
  return format
}

// True when the download needs the plugin-side ffmpeg conversion step after
// yt-dlp finishes.
function needsConversion(format) {
  if (isVideo(format)) return format === "av1" || format === "vp9"
  return format === "ac3" || format === "eac3" || format === "wv"
}

// Raw AC-3 and E-AC-3 elementary streams carry no tag facility, so text
// metadata is skipped instead of failing the download.
function supportsTags(format) {
  return format !== "ac3" && format !== "eac3"
}

// Cover art is written by ffmpeg (MP3/M4A/ALAC) or mutagen (Opus/FLAC). WAV,
// WavPack, AC-3 and E-AC-3 have no supported picture path here, and video never
// gets cover art, so those skip the thumbnail.
function supportsThumbnail(format) {
  return format === "mp3" || format === "m4a" || format === "alac"
    || format === "opus" || format === "flac"
}

function qualityOptions(format) {
  if (isVideo(format)) {
    return [
      { value: "best", label: "Best available" },
      { value: "2160", label: "2160p (4K)" },
      { value: "1440", label: "1440p" },
      { value: "1080", label: "1080p" },
      { value: "720", label: "720p" },
      { value: "480", label: "480p" },
      { value: "360", label: "360p" }
    ]
  }
  if (format === "flac") return [{ value: "best", label: "Lossless FLAC" }]
  if (format === "alac") return [{ value: "best", label: "Lossless ALAC" }]
  if (format === "wv") return [{ value: "best", label: "Lossless WavPack" }]
  if (format === "wav") return [{ value: "best", label: "Lossless PCM" }]
  if (format === "ac3") {
    return [
      { value: "best", label: "Best (640 kbps)" },
      { value: "448K", label: "448 kbps" },
      { value: "384K", label: "384 kbps" },
      { value: "256K", label: "256 kbps" },
      { value: "192K", label: "192 kbps" }
    ]
  }
  if (format === "eac3") {
    return [
      { value: "best", label: "Best (640 kbps)" },
      { value: "448K", label: "448 kbps" },
      { value: "384K", label: "384 kbps" },
      { value: "256K", label: "256 kbps" },
      { value: "192K", label: "192 kbps" }
    ]
  }
  if (format === "mp3") {
    return [
      { value: "best", label: "Best (V0 VBR)" },
      { value: "320K", label: "320 kbps" },
      { value: "256K", label: "256 kbps" },
      { value: "192K", label: "192 kbps" },
      { value: "128K", label: "128 kbps" },
      { value: "96K", label: "96 kbps" }
    ]
  }
  if (format === "m4a") {
    return [
      { value: "best", label: "Best (source AAC)" },
      { value: "256K", label: "256 kbps" },
      { value: "192K", label: "192 kbps" },
      { value: "128K", label: "128 kbps" },
      { value: "96K", label: "96 kbps" }
    ]
  }
  // opus
  return [
    { value: "best", label: "Best available" },
    { value: "192K", label: "192 kbps" },
    { value: "160K", label: "160 kbps" },
    { value: "128K", label: "128 kbps" },
    { value: "96K", label: "96 kbps" },
    { value: "64K", label: "64 kbps" }
  ]
}

function qualityLabel(format, quality) {
  var options = qualityOptions(format)
  for (var i = 0; i < options.length; i++)
    if (options[i].value === quality) return options[i].label
  return quality === "best" ? "Best" : String(quality)
}

function hasQuality(format, quality) {
  return qualityOptions(format).some(function(option) { return option.value === quality })
}

function defaultDir(format, audioDir, videoDir) {
  return isVideo(format) ? videoDir : audioDir
}

function bytes(value) {
  var n = Number(value)
  if (!isFinite(n) || n <= 0) return ""
  var units = ["B", "KiB", "MiB", "GiB", "TiB"]
  var i = 0
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i++ }
  return (i === 0 ? Math.round(n) : n.toFixed(n >= 100 ? 0 : 1)) + " " + units[i]
}

function speed(value) {
  var text = bytes(value)
  return text === "" ? "" : text + "/s"
}

function eta(value) {
  var n = Number(value)
  if (!isFinite(n) || n < 0) return ""
  n = Math.round(n)
  var hours = Math.floor(n / 3600)
  var minutes = Math.floor((n % 3600) / 60)
  var seconds = n % 60
  function pad(number) { return number < 10 ? "0" + number : String(number) }
  if (hours > 0) return hours + ":" + pad(minutes) + ":" + pad(seconds)
  return minutes + ":" + pad(seconds)
}

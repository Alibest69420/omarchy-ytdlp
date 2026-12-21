import QtQuick
import Quickshell
import Quickshell.Io
import "Formats.js" as Formats

// The download queue. One yt-dlp process at a time; everything else waits in
// `jobs`. Progress and the final file path come from yt-dlp's --print and
// --progress-template output, so no scraping of human-readable log lines is
// needed.
//
// Metadata embedding is a separate private post-processing step. yt-dlp writes
// its info JSON and thumbnail into a 0700 tmpfs directory, then
// bin/embed-metadata.py writes tags from there. The title never enters a child
// process argument, and the temporary metadata is overwritten and removed.
Item {
  id: engine

  visible: false
  width: 0
  height: 0

  property var settings: ({})
  property bool mutagenOk: false
  property var jobs: []
  property int activeJobId: -1
  property int nextId: 1
  property bool cancelRequested: false
  property string stderrText: ""
  property string lastStderr: ""
  property var lastCommand: []
  property int statJobId: -1
  property int metadataJobId: -1
  property int convertJobId: -1
  property int publishJobId: -1
  property int probeJobId: -1
  property int checkJobId: -1
  property bool _dirty: false

  readonly property string metadataHelper: {
    var raw = String(Qt.resolvedUrl("bin/embed-metadata.py"))
    if (raw.indexOf("file://") === 0) raw = raw.slice(7)
    try { return decodeURIComponent(raw) } catch (error) { return raw }
  }

  readonly property string convertHelper: {
    var raw = String(Qt.resolvedUrl("bin/convert-media.py"))
    if (raw.indexOf("file://") === 0) raw = raw.slice(7)
    try { return decodeURIComponent(raw) } catch (error) { return raw }
  }

  readonly property string checkHelper: {
    var raw = String(Qt.resolvedUrl("bin/check-destinations.py"))
    if (raw.indexOf("file://") === 0) raw = raw.slice(7)
    try { return decodeURIComponent(raw) } catch (error) { return raw }
  }

  readonly property string publishHelper: {
    var raw = String(Qt.resolvedUrl("bin/publish-downloads.py"))
    if (raw.indexOf("file://") === 0) raw = raw.slice(7)
    try { return decodeURIComponent(raw) } catch (error) { return raw }
  }

  signal changed()
  signal finished(var job)
  signal started(var job)
  // Emitted when a job pauses on an existing destination file and needs the
  // user's decision (continue or stop).
  signal attention()

  readonly property var currentJob: jobById(activeJobId)
  readonly property bool busy: activeJobId >= 0
  readonly property real progress: currentJob ? Math.max(0, Math.min(100, Number(currentJob.progress) || 0)) : 0
  readonly property int queuedCount: countStatus("queued")
  readonly property int doneCount: countStatus("done")
  readonly property int errorCount: countStatus("error")
  readonly property int finishedCount: doneCount + errorCount + countStatus("cancelled")
  readonly property bool needsConfirmation: countStatus("confirming") > 0

  readonly property var options: ({
    playlists: setting("playlists", false),
    cookies: String(setting("cookiesBrowser", "none")),
    template: String(setting("filenameTemplate", "%(title)s.%(ext)s")),
    embedMetadata: setting("embedMetadata", true),
    embedThumbnail: setting("embedThumbnail", true)
  })

  function setting(name, fallback) {
    var value = settings ? settings[name] : undefined
    return value === undefined || value === null || value === "" ? fallback : value
  }

  function home() {
    return Quickshell.env("HOME") || "/home/" + (Quickshell.env("USER") || "")
  }

  function expandPath(path) {
    var value = String(path || "").trim()
    if (value === "") return home() + "/Downloads"
    if (value === "~") return home()
    if (value.indexOf("~/") === 0) return home() + value.slice(1)
    return value
  }

  // Helpers require an absolute outdir. A bare relative setting is treated as
  // relative to the home directory instead of the shell's unknown CWD.
  function absoluteDir(job) {
    var value = expandPath(job.dir)
    if (value.indexOf("/") !== 0) value = home() + "/" + value
    var trimmed = value.replace(/\/+$/, "")
    return trimmed === "" ? "/" : trimmed
  }

  function jobById(id) {
    if (id === undefined || id === null || id < 0) return null
    for (var i = 0; i < jobs.length; i++)
      if (jobs[i].id === id) return jobs[i]
    return null
  }

  function indexOf(id) {
    for (var i = 0; i < jobs.length; i++)
      if (jobs[i].id === id) return i
    return -1
  }

  function countStatus(status) {
    var total = 0
    for (var i = 0; i < jobs.length; i++)
      if (jobs[i].status === status) total++
    return total
  }

  function notifyNow() {
    _dirty = false
    jobs = jobs.slice()
    changed()
  }

  function notifySoon() {
    if (_dirty) return
    _dirty = true
    notifyTimer.restart()
  }

  Timer {
    id: notifyTimer
    interval: 220
    repeat: false
    onTriggered: if (engine._dirty) engine.notifyNow()
  }

  function enqueue(urls, format, quality, directory) {
    var list = urls || []
    if (list.length === 0) return
    if (!Formats.hasFormat(format)) format = "opus"
    if (!Formats.hasQuality(format, quality)) quality = "best"
    var embedMeta = Boolean(options.embedMetadata) && Formats.supportsTags(format)
    var embedThumb = Boolean(options.embedThumbnail) && Formats.supportsThumbnail(format)
    for (var i = 0; i < list.length; i++) {
      var url = String(list[i] || "").trim()
      if (url === "") continue
      jobs.push({
        id: nextId++,
        url: url,
        title: url,
        format: format,
        quality: quality,
        dir: directory,
        status: "queued",
        progress: 0,
        downloaded: 0,
        total: 0,
        speed: 0,
        eta: -1,
        filepath: "",
        privateDir: "",
        manifest: [],
        files: [],
        fileCount: 0,
        conflicts: [],
        _stage: "",
        // Only the exact destinations shown to the user may be replaced.
        _approved: [],
        _plannedPaths: [],
        // yt-dlp writes into a private staging dir inside the output folder;
        // the publish helper moves files into their final paths atomically.
        _stageDir: "",
        _publishRecords: [],
        _recordError: false,
        _pendingFile: "",
        _pendingInfo: "",
        error: "",
        playlists: Boolean(options.playlists),
        cookies: String(options.cookies),
        template: String(options.template),
        embedMetadata: embedMeta,
        embedThumbnail: embedThumb
      })
    }
    notifyNow()
    pump()
  }

  function pump() {
    if (activeJobId >= 0) return
    var next = null
    for (var i = 0; i < jobs.length; i++) {
      if (jobs[i].status === "queued") { next = jobs[i]; break }
    }
    if (!next) return

    activeJobId = next.id
    cancelRequested = false
    stderrText = ""
    next.status = "starting"
    next.progress = 0
    next.speed = 0
    next.eta = -1
    next.error = ""
    notifyNow()
    started(next)

    if (next.embedMetadata && metadataHelper === "") {
      finishJob(next, "error", "The private metadata helper is missing")
      return
    }

    startProbe(next)
  }

  // Before downloading, ask yt-dlp which files it would write (no download)
  // and pause for the user if any of them already exist.
  // An absolute template (or one with traversal) overrides -P and makes
  // yt-dlp write outside the staging directory before this app can check the
  // result. Only relative, stage-contained templates are accepted.
  function safeTemplate(raw) {
    var value = String(raw || "").trim()
    if (value === "") return "%(title)s.%(ext)s"
    // yt-dlp runs os.path.expandvars() on the template before substitution;
    // a literal "$HOME/..." would expand to an absolute path and bypass -P.
    if (value.indexOf("$") >= 0) return ""
    if (value.indexOf(String.fromCharCode(0)) >= 0) return ""
    if (value.charAt(0) === "/" || value.charAt(0) === "\\" || value.charAt(0) === "~") return ""
    if (/^[A-Za-z]:/.test(value)) return ""
    if (/:[\\/]/.test(value)) return ""
    // Only yt-dlp's real OUTTMPL_TYPES keys (and comma-separated lists of
    // them) redirect a file category. Ordinary text before a colon, such as
    // "Song: Title", is a literal relative filename and stays in staging.
    var categories = [
      "chapter", "subtitle", "thumbnail", "description", "annotation", "infojson",
      "link", "pl_video", "pl_thumbnail", "pl_description", "pl_infojson"
    ]
    var colon = value.indexOf(":")
    if (colon > 0) {
      var names = value.slice(0, colon).toLowerCase().split(",")
      var allCategories = true
      for (var c = 0; c < names.length; c++)
        if (categories.indexOf(names[c]) < 0) allCategories = false
      if (allCategories) return ""
    }
    var parts = value.split(/[\\/]/)
    for (var i = 0; i < parts.length; i++)
      if (parts[i] === ".." || parts[i] === ".") return ""
    return value
  }

  // yt-dlp also expandvars() the -P paths, so a "$" in a generated directory
  // name could redirect its writes outside staging as well.
  function envSafePath(path) {
    return String(path || "").indexOf("$") < 0
  }

  function startProbe(job) {
    var template = safeTemplate(job.template)
    if (template === "") {
      finishJob(job, "error", "The filename template must be a relative path without environment variables")
      return
    }
    if (!envSafePath(absoluteDir(job))) {
      finishJob(job, "error", "The output folder path contains a $ that yt-dlp would expand")
      return
    }
    job.template = template
    job.status = "starting"
    job._stage = "download"
    probeJobId = job.id
    probeProc.command = buildCommand(job, true)
    probeProc.running = true
  }

  // Destination paths the job will write, worked out from yt-dlp's reported
  // filename with the final extension. Audio conversions also claim the WAV
  // step they write first.
  function plannedDestinations(text, format) {
    var paths = []
    var lines = String(text || "").split("\n")
    for (var i = 0; i < lines.length; i++) {
      var line = lines[i].trim()
      if (line.indexOf("YTDLP_DEST:") !== 0) continue
      var name = markerValue(line, "YTDLP_DEST:")
      if (typeof name !== "string" || name === "" || name === "NA") continue
      var base = name.replace(/\.[^.\/]+$/, "")
      paths.push(base + "." + Formats.finalExt(format))
      if (Formats.isAudio(format) && Formats.needsConversion(format))
        paths.push(base + "." + Formats.extractFormat(format))
    }
    return paths
  }

  // The helper's report: the list of existing destination paths (empty when
  // none exist), or null when the report is unusable.
  function readDestinationReport(text) {
    var raw = String(text || "").trim()
    if (raw === "") return null
    try {
      var parsed = JSON.parse(raw)
      if (!parsed || (parsed.status !== "clear" && parsed.status !== "conflict")) return null
      if (!Array.isArray(parsed.conflicts)) return null
      var list = []
      for (var i = 0; i < parsed.conflicts.length; i++) {
        var entry = parsed.conflicts[i]
        var path = entry && entry.file
        if (typeof path === "string" && path !== "") list.push(path)
      }
      return list
    } catch (error) {
      return null
    }
  }

  function startDestinationCheck(job, paths) {
    checkJobId = job.id
    // Remember the plan so a "Continue" can re-check it before downloading.
    job._plannedPaths = paths
    checkProc.payload = { paths: paths, approved: job._approved }
    checkProc.command = ["python3", checkHelper]
    checkProc.running = true
  }

  // Start the real download. The private metadata directory (tmpfs) is created
  // first when needed; the staging directory is always created next so yt-dlp
  // never writes directly into the user's output folder.
  function beginDownload(job) {
    if (job.embedMetadata || job.embedThumbnail) {
      var base = Quickshell.env("XDG_RUNTIME_DIR") || "/dev/shm"
      privateDirProc.command = ["mktemp", "-d", base + "/ytdlp-private.XXXXXXXX"]
      privateDirProc.running = true
      return
    }

    prepareStage(job)
  }

  function prepareStage(job) {
    var base = absoluteDir(job)
    stageDirProc.command = ["mktemp", "-d", base + "/.ytdlp-stage.XXXXXXXX"]
    stageDirProc.running = true
  }

  // A staging directory must be a fresh, direct child of the chosen output
  // directory so the publish helper can atomically link or rename its files.
  function isStageDir(job, dir) {
    var base = absoluteDir(job)
    var prefix = base + "/.ytdlp-stage."
    return dir.indexOf(prefix) === 0 && dir.length > prefix.length
      && dir.lastIndexOf("/") === prefix.lastIndexOf("/")
  }

  function startProc(job) {
    if (!envSafePath(job._stageDir) || !envSafePath(job.privateDir)) {
      finishJob(job, "error", "A temporary directory path contains a $ that yt-dlp would expand")
      return
    }
    var command = buildCommand(job)
    lastCommand = command
    proc.command = command
    proc.running = true
  }

  function buildCommand(job, probe) {
    // The probe only asks yt-dlp for the destination filename (before_dl runs
    // with --skip-download, without downloading) and writes nothing else.
    var args = probe ? [
      "yt-dlp",
      // User config files can add filesystem options (-P, -o, --paths,
      // --exec) that bypass staging; never load them.
      "--ignore-config",
      "--no-colors",
      "--no-warnings",
      "--skip-download",
      "--print", "before_dl:YTDLP_DEST:%(filename)j"
    ] : [
      "yt-dlp",
      "--ignore-config",
      "--newline",
      "--no-colors",
      "--progress",
      "--progress-delta", "1",
      "--no-simulate",
      "--print", "before_dl:YTDLP_TITLE:%(title)j",
      "--print", "after_move:YTDLP_FILE:%(filepath)j",
      "--progress-template",
      "download:YTDLP_DL:%(progress.downloaded_bytes)s|%(progress.total_bytes)s|%(progress.total_bytes_estimate)s|%(progress.speed)s|%(progress.eta)s|%(progress._percent_str)s"
    ]
    if (!probe && job.embedMetadata)
      args.push("--print", "after_move:YTDLP_INFO:%(infojson_filename)j")
    // The real download writes only into this job's private staging directory,
    // never into the user's output folder, so yt-dlp needs no overwrite
    // permission. The publish helper decides atomically which staged files may
    // replace an existing destination.
    args.push(job.playlists ? "--yes-playlist" : "--no-playlist")
    if (job.cookies && job.cookies !== "none") args.push("--cookies-from-browser", job.cookies)
    args.push("-P", probe ? absoluteDir(job) : job._stageDir)
    args.push("-o", job.template || "%(title)s.%(ext)s")

    if (!probe && job.embedMetadata) {
      // The JSON and any thumbnail live only in the private tmpfs directory.
      args.push("--write-info-json")
      args.push("-P", "infojson:" + job.privateDir)
    }
    if (!probe && job.embedThumbnail) {
      args.push("-P", "thumbnail:" + job.privateDir)
      args.push("-o", "thumbnail:%(id)s.%(ext)s")
    }

    var format = job.format
    if (Formats.isVideo(format)) {
      var cap = job.quality === "best" ? "" : "[height<=" + String(job.quality) + "]"
      var selector
      if (format === "mp4") {
        selector = "bv*" + cap + "[ext=mp4]+ba[ext=m4a]/b" + cap + "[ext=mp4]/bv*" + cap + "+ba/b" + cap
        args.push("--merge-output-format", "mp4")
        // --merge-output-format is ignored when no merge is required, so remux
        // single-file sources into MP4 as well.
        args.push("--remux-video", "mp4")
      } else if (format === "webm") {
        selector = "bv*" + cap + "[ext=webm]+ba[ext=webm]/b" + cap + "[ext=webm]/bv*" + cap + "+ba/b" + cap
        // WebM only supports VP8/VP9/AV1 video with Vorbis/Opus audio, so a
        // non-WebM source must be re-encoded rather than remuxed. yt-dlp skips
        // this when the download is already WebM.
        args.push("--recode-video", "webm")
      } else {
        selector = "bv*" + cap + "+ba/b" + cap
        args.push("--merge-output-format", "mkv")
        // --merge-output-format is ignored when no merge is required, so remux
        // single-file sources (for example a pre-muxed MP4) into MKV as well.
        args.push("--remux-video", "mkv")
      }
      args.push("-f", selector)
    } else {
      // AC-3, E-AC-3 and WavPack are not in yt-dlp's -x codec table, so they
      // are extracted to a lossless WAV and converted by convert-media.py.
      var extract = Formats.extractFormat(format)
      args.push("-f", "bestaudio/best")
      args.push("-x")
      args.push("--audio-format", extract)
      if (!Formats.isLosslessContainer(extract)) {
        // 0 is the best VBR setting for MP3; explicit bitrates otherwise.
        if (String(job.quality) === "best")
          args.push("--audio-quality", extract === "opus" ? "192K" : "0")
        else
          args.push("--audio-quality", String(job.quality))
      }
      if (!probe && job.embedThumbnail) {
        // Opus and FLAC cover art is written with mutagen; MP3/M4A/ALAC use
        // ffmpeg. Formats without artwork support already have embedThumbnail
        // cleared at enqueue.
        var needsMutagen = format === "opus" || format === "flac"
        if (!needsMutagen || engine.mutagenOk) {
          args.push("--embed-thumbnail")
          args.push("--convert-thumbnails", "jpg")
        }
      }
    }

    // Metadata is written after yt-dlp by embed-metadata.py, not by yt-dlp:
    // yt-dlp would put the tag values into ffmpeg's command line.
    args.push(job.url)
    return args
  }

  function handleLine(line) {
    var job = currentJob
    if (!job) return
    var text = String(line || "").trim()
    if (text === "") return

    if (text.indexOf("YTDLP_TITLE:") === 0) {
      var title = markerValue(text, "YTDLP_TITLE:")
      if (typeof title === "string" && title !== "" && title !== "NA") job.title = title
      notifySoon()
      return
    }

    if (text.indexOf("YTDLP_FILE:") === 0) {
      var staged = markerValue(text, "YTDLP_FILE:")
      if (typeof staged !== "string" || staged === "" || staged === "NA") {
        job._recordError = true
        notifySoon()
        return
      }
      var dest = finalPath(job, staged)
      if (dest === "") {
        job._recordError = true
        notifySoon()
        return
      }
      job.filepath = dest
      job.fileCount = Number(job.fileCount || 0) + 1
      if (!job.files) job.files = []
      job.files.push(dest)
      if (!job._publishRecords) job._publishRecords = []
      job._publishRecords.push({ staged: staged, final: dest, info: "" })
      job._pendingFile = dest
      pairManifest(job)
      job.progress = 100
      job.status = "processing"
      notifySoon()
      return
    }

    if (text.indexOf("YTDLP_INFO:") === 0) {
      var info = markerValue(text, "YTDLP_INFO:")
      if (typeof info !== "string" || info === "" || info === "NA") {
        job._recordError = true
        notifySoon()
        return
      }
      job._pendingInfo = info
      pairManifest(job)
      notifySoon()
      return
    }

    if (text.indexOf("YTDLP_DL:") === 0) {
      var parts = text.slice("YTDLP_DL:".length).split("|")
      var downloaded = number(parts[0])
      var total = number(parts[1])
      if (!(total > 0)) total = number(parts[2])
      var speed = number(parts[3])
      var eta = number(parts[4])
      var percent = parseFloat(String(parts[5] || "").replace("%", ""))

      job.downloaded = downloaded > 0 ? downloaded : 0
      job.total = total > 0 ? total : 0
      job.speed = speed > 0 ? speed : 0
      job.eta = eta >= 0 ? eta : -1
      if (job.total > 0) job.progress = Math.min(100, (job.downloaded / job.total) * 100)
      else if (isFinite(percent)) job.progress = Math.min(100, percent)
      job.status = job.progress >= 99.9 ? "processing" : "downloading"
      notifySoon()
    }
  }

  function markerValue(text, prefix) {
    var raw = String(text || "").slice(prefix.length).trim()
    if (raw === "") return ""
    try {
      var parsed = JSON.parse(raw)
      if (parsed === null || parsed === undefined) return ""
      return typeof parsed === "string" ? parsed : String(parsed)
    } catch (error) {
      return null
    }
  }

  function pairManifest(job) {
    if (job._pendingFile === "" || job._pendingInfo === "") return
    job.manifest.push({ file: job._pendingFile, info: job._pendingInfo })
    for (var i = 0; i < job._publishRecords.length; i++)
      if (job._publishRecords[i].final === job._pendingFile)
        job._publishRecords[i].info = job._pendingInfo
    job._pendingFile = ""
    job._pendingInfo = ""
    notifySoon()
  }

  // Map a file yt-dlp wrote in the staging dir to its final destination. The
  // staging dir is a direct child of the output folder, so only the relative
  // part of the path is carried over. Reject any traversal in that part.
  function finalPath(job, staged) {
    var stage = String(job._stageDir || "").replace(/\/+$/, "")
    var value = String(staged || "")
    var prefix = stage + "/"
    if (stage === "" || value.indexOf(prefix) !== 0) return ""
    var relative = value.slice(prefix.length)
    var parts = relative.split("/")
    for (var i = 0; i < parts.length; i++)
      if (parts[i] === "" || parts[i] === "." || parts[i] === "..") return ""
    return absoluteDir(job) + "/" + relative
  }

  function number(value) {
    var n = parseFloat(String(value === undefined || value === null ? "" : value))
    return isFinite(n) ? n : -1
  }

  function effectiveBitrate(job) {
    if (job.format !== "ac3" && job.format !== "eac3") return ""
    var digits = String(job.quality === "best" ? "640" : job.quality)
      .replace(/[^0-9]/g, "")
    return digits === "" ? "640" : digits
  }

  // Publish staged files into the output folder. Only paths the user approved
  // may replace an existing file; every other output is created atomically.
  function startPublish(job) {
    job.status = "processing"
    job.conflicts = []
    notifyNow()
    publishJobId = job.id
    publishProc.payload = {
      outdir: absoluteDir(job),
      stagedir: job._stageDir,
      records: job._publishRecords,
      approved: job._approved
    }
    publishProc.command = ["python3", publishHelper]
    publishProc.running = true
  }

  function startConversion(job) {
    var records
    if (job.manifest && job.manifest.length > 0) {
      records = job.manifest
    } else if (job.files && job.files.length > 0) {
      records = job.files.map(function(file) { return { file: file, info: "" } })
    } else {
      finishJob(job, "error", "No files were produced to convert")
      return
    }
    job.status = "processing"
    job.conflicts = []
    notifyNow()
    convertJobId = job.id
    convertProc.payload = {
      outdir: absoluteDir(job),
      records: records,
      target: job.format,
      bitrate: effectiveBitrate(job),
      // Only the exact destinations the user approved may be replaced; every
      // other output is published without replacing an existing file.
      approved: job._approved
    }
    convertProc.command = ["python3", convertHelper]
    convertProc.running = true
  }

  function startMetadata(job) {
    job.status = "processing"
    notifyNow()
    metadataJobId = job.id
    metadataProc.payload = {
      private_dir: job.privateDir,
      outdir: absoluteDir(job),
      records: job.manifest
    }
    metadataProc.command = ["python3", metadataHelper]
    metadataProc.running = true
  }

  function readConvertResult(text) {
    var raw = String(text || "").trim()
    if (raw === "") return null
    try {
      var parsed = JSON.parse(raw)
      if (!parsed || !Array.isArray(parsed.records)) return null
      for (var i = 0; i < parsed.records.length; i++) {
        var record = parsed.records[i]
        if (!record || typeof record.file !== "string" || record.file === "") return null
        if (typeof record.info !== "string") return null
      }
      return parsed.records
    } catch (error) {
      return null
    }
  }

  // Parse the conflict report of an "ask" conversion run: the full paths of
  // the existing destination files, or null when the report is unusable.
  function readConvertConflicts(text) {
    var raw = String(text || "").trim()
    if (raw === "") return null
    try {
      var parsed = JSON.parse(raw)
      if (!parsed || parsed.status !== "conflict" || !Array.isArray(parsed.conflicts)) return null
      var list = []
      for (var i = 0; i < parsed.conflicts.length; i++) {
        var entry = parsed.conflicts[i]
        var path = typeof entry === "string" ? entry : (entry && entry.file)
        if (typeof path === "string" && path !== "") list.push(path)
      }
      return list.length > 0 ? list : null
    } catch (error) {
      return null
    }
  }

  // The conflict reason naming the existing file(s); `list` holds the full
  // paths of the refused destinations. Only the file name is shown, never
  // the directory (the row already knows where the job is writing).
  function conflictMessage(list) {
    list = list || []
    if (list.length === 0) return "This file already exists in the same directory"
    var name = String(list[0]).split("/").pop()
    if (list.length === 1) return name + " already exists in the same directory"
    return name + " and " + (list.length - 1) + " more already exist in the same directory"
  }

  // The reason shown while a conversion waits for the user's decision, when
  // the user stops instead of continuing, and when a conversion is refused
  // because the destination exists.
  function conflictLabel(job) {
    return conflictMessage((job && job.conflicts) || [])
  }

  // The user's decision on a paused job: continue applies ONLY to the files
  // that were shown, stopping cancels the job (keeping the reason in its
  // message) and leaves everything untouched. Approvals accumulate across
  // prompts so a file accepted earlier does not have to be confirmed again.
  function resolveConflict(id, proceed) {
    var job = jobById(id)
    if (!job || job.status !== "confirming") return
    if (!proceed) {
      finishJob(job, "cancelled", conflictLabel(job))
      return
    }
    var seen = {}
    for (var i = 0; i < job._approved.length; i++) seen[job._approved[i]] = true
    for (var j = 0; j < job.conflicts.length; j++) {
      var path = job.conflicts[j]
      if (!seen[path]) {
        job._approved.push(path)
        seen[path] = true
      }
    }
    job.conflicts = []
    if (job._stage === "download") {
      job.status = "starting"
      notifyNow()
      // Re-check: a file that appeared after the prompt is a new conflict and
      // must not be overwritten just because the user approved other files.
      if (job._plannedPaths.length > 0) startDestinationCheck(job, job._plannedPaths)
      else beginDownload(job)
      return
    }
    if (job._stage === "publish") {
      // The staged files are still intact; retry publication with the newly
      // approved destinations added to the allowlist.
      startPublish(job)
      return
    }
    startConversion(job)
  }

  function lastError(text) {
    var lines = String(text || "").split("\n")
    for (var i = lines.length - 1; i >= 0; i--) {
      var line = lines[i].trim()
      if (line.indexOf("ERROR:") === 0) return line.replace(/^ERROR:\s*/, "")
    }
    for (var j = lines.length - 1; j >= 0; j--) {
      var candidate = lines[j].trim()
      if (candidate === "" || candidate.indexOf("Type yt-dlp") === 0 || candidate.indexOf("Usage:") === 0) continue
      var lower = candidate.toLowerCase()
      if (lower.indexOf("error:") >= 0) return candidate.replace(/^.*?error:\s*/i, "")
    }
    for (var k = lines.length - 1; k >= 0; k--)
      if (lines[k].trim() !== "") return lines[k].trim()
    return ""
  }

  function cleanupTemp(job) {
    if (!job) return
    if (job.privateDir) {
      var priv = String(job.privateDir)
      job.privateDir = ""
      if (priv.indexOf("ytdlp-private.") >= 0)
        Quickshell.execDetached(["rm", "-rf", "--", priv])
    }
    if (job._stageDir) {
      var stage = String(job._stageDir)
      job._stageDir = ""
      if (isStageDir(job, stage))
        Quickshell.execDetached(["rm", "-rf", "--", stage])
      job._publishRecords = []
    }
  }

  function cleanupStage(job) {
    if (!job || !job._stageDir) return
    var stage = String(job._stageDir)
    job._stageDir = ""
    if (isStageDir(job, stage))
      Quickshell.execDetached(["rm", "-rf", "--", stage])
    job._publishRecords = []
  }

  function startStat(job) {
    if (!job || !job.filepath) return
    statJobId = job.id
    statProc.command = ["stat", "-c", "%s", "--", job.filepath]
    statProc.running = true
  }

  function finishJob(job, status, message) {
    if (!job) {
      activeJobId = -1
      pump()
      return
    }

    job.status = status
    job.error = message || ""
    job.conflicts = []
    job.speed = 0
    job.eta = -1

    if (status === "done") {
      job.progress = 100
      if (job.filepath) startStat(job)
      else if (!(job.total > 0)) job.total = job.downloaded
    } else if (status === "cancelled") {
      job.progress = 0
    }

    cleanupTemp(job)
    activeJobId = -1
    cancelRequested = false
    notifyNow()
    if (status === "done" || status === "error") finished(job)
    pump()
  }

  function handleExit(exitCode) {
    var job = currentJob
    if (!job) {
      activeJobId = -1
      pump()
      return
    }

    var cancelled = cancelRequested || job.status === "cancelling"
    cancelRequested = false
    job.speed = 0
    job.eta = -1

    if (cancelled) {
      finishJob(job, "cancelled", "")
      return
    }

    if (exitCode !== 0) {
      lastStderr = String(stderrText || "")
      finishJob(job, "error", lastError(stderrText) || ("yt-dlp exited with code " + exitCode))
      return
    }

    if (job.embedMetadata) {
      if (!job.privateDir) {
        finishJob(job, "error", "The private metadata directory is missing")
        return
      }
      if (job._recordError) {
        finishJob(job, "error", "Metadata records were invalid")
        return
      }
      if (Number(job.fileCount || 0) !== (job.manifest ? job.manifest.length : 0)) {
        finishJob(job, "error", "Metadata records were incomplete")
        return
      }
      if (!job.manifest || job.manifest.length === 0) {
        finishJob(job, "error", "No metadata records were produced")
        return
      }
    }

    if (!job._publishRecords || job._publishRecords.length === 0) {
      finishJob(job, "error", "No files were produced to publish")
      return
    }

    startPublish(job)
  }

  function afterPublish(job, records) {
    job.manifest = records
    job.fileCount = records.length
    if (records.length > 0) job.filepath = records[records.length - 1].file
    // All staged files have been moved into place by the helper.
    cleanupStage(job)

    if (Formats.needsConversion(job.format)) {
      startConversion(job)
      return
    }

    if (job.embedMetadata) {
      startMetadata(job)
      return
    }

    finishJob(job, "done", "")
  }

  function cancel(id) {
    var index = indexOf(id)
    if (index < 0) return
    var job = jobs[index]
    if (job.status === "queued") {
      job.status = "cancelled"
      cleanupTemp(job)
      notifyNow()
      return
    }
    if (job.id !== activeJobId) return
    cancelRequested = true
    job.status = "cancelling"
    notifyNow()
    if (probeProc.running) probeProc.running = false
    else if (checkProc.running) checkProc.running = false
    else if (privateDirProc.running) privateDirProc.running = false
    else if (stageDirProc.running) stageDirProc.running = false
    else if (proc.running) proc.running = false
    else if (publishProc.running) publishProc.running = false
    else if (convertProc.running) convertProc.running = false
    else if (metadataProc.running) metadataProc.running = false
    else finishJob(job, "cancelled", "")
  }

  function retry(id) {
    var job = jobById(id)
    if (!job) return
    if (job.status !== "error" && job.status !== "cancelled") return
    cleanupTemp(job)
    job.status = "queued"
    job.progress = 0
    job.downloaded = 0
    job.total = 0
    job.speed = 0
    job.eta = -1
    job.error = ""
    job.filepath = ""
    job.privateDir = ""
    job.manifest = []
    job.files = []
    job.fileCount = 0
    job.conflicts = []
    job._stage = ""
    job._stageDir = ""
    job._publishRecords = []
    job._approved = []
    job._plannedPaths = []
    job._recordError = false
    job._pendingFile = ""
    job._pendingInfo = ""
    notifyNow()
    pump()
  }

  function clearFinished() {
    var kept = []
    for (var i = 0; i < jobs.length; i++) {
      var status = jobs[i].status
      if (status === "done" || status === "error" || status === "cancelled") {
        cleanupTemp(jobs[i])
        continue
      }
      kept.push(jobs[i])
    }
    jobs = kept
    notifyNow()
  }

  // Lists the destination files yt-dlp would write, without downloading.
  Process {
    id: probeProc
    command: []
    stdout: StdioCollector {
      id: probeOut
      waitForEnd: true
    }
    stderr: StdioCollector {
      id: probeErr
      waitForEnd: true
    }
    onExited: function(exitCode) {
      var job = engine.jobById(engine.probeJobId)
      engine.probeJobId = -1
      if (!job) {
        engine.pump()
        return
      }
      if (engine.cancelRequested || job.status === "cancelling") {
        engine.cancelRequested = false
        engine.finishJob(job, "cancelled", "")
        return
      }
      if (exitCode !== 0) {
        engine.finishJob(job, "error", engine.lastError(probeErr.text) || ("yt-dlp exited with code " + exitCode))
        return
      }
      var paths = engine.plannedDestinations(probeOut.text, job.format)
      if (paths.length === 0) {
        engine.beginDownload(job)
        return
      }
      engine.startDestinationCheck(job, paths)
    }
  }

  // Checks the planned destinations. Any existing file pauses the job for the
  // user's decision; otherwise the download starts.
  Process {
    id: checkProc
    property var payload: ({})
    command: ["python3", checkHelper]
    stdinEnabled: true
    onStarted: write(JSON.stringify(checkProc.payload) + "\n")
    stdout: StdioCollector {
      id: checkOut
      waitForEnd: true
    }
    onExited: function(exitCode) {
      var job = engine.jobById(engine.checkJobId)
      engine.checkJobId = -1
      if (!job) {
        engine.pump()
        return
      }
      if (engine.cancelRequested || job.status === "cancelling") {
        engine.cancelRequested = false
        engine.finishJob(job, "cancelled", "")
        return
      }
      var conflicts = exitCode === 0 ? engine.readDestinationReport(checkOut.text) : null
      if (conflicts === null) {
        engine.finishJob(job, "error", "Could not check the destination files")
        return
      }
      if (conflicts.length > 0) {
        job.status = "confirming"
        job._stage = "download"
        job.conflicts = conflicts
        engine.notifyNow()
        engine.attention()
        return
      }
      engine.beginDownload(job)
    }
  }

  // Create an unpredictable, mode-0700 tmpfs directory for metadata. mktemp
  // guarantees the directory did not already exist.
  Process {
    id: privateDirProc
    command: []
    stdout: StdioCollector {
      id: privateDirOut
      waitForEnd: true
    }
    onExited: function(exitCode) {
      var job = engine.currentJob
      if (!job) {
        engine.pump()
        return
      }
      // Capture the path even if we are cancelling or mktemp failed after
      // creating it, so finishJob can remove the tmpfs directory.
      var dir = String(privateDirOut.text || "").trim()
      if (dir !== "" && dir.indexOf("ytdlp-private.") >= 0)
        job.privateDir = dir
      if (engine.cancelRequested || job.status === "cancelling") {
        engine.cancelRequested = false
        engine.finishJob(job, "cancelled", "")
        return
      }
      if (exitCode !== 0) {
        engine.finishJob(job, "error", "Could not create a private metadata directory")
        return
      }
      if (dir === "") {
        engine.finishJob(job, "error", "Could not create a private metadata directory")
        return
      }
      job.privateDir = dir
      engine.notifyNow()
      engine.prepareStage(job)
    }
  }

  // Staging is created inside the output directory (same filesystem, so the
  // publish helper's atomic link/rename works). yt-dlp writes only here; no
  // blanket --force-overwrites is needed and no user file can be clobbered.
  Process {
    id: stageDirProc
    command: []
    stdout: StdioCollector {
      id: stageDirOut
      waitForEnd: true
    }
    stderr: StdioCollector { waitForEnd: true }
    onExited: function(exitCode) {
      var job = engine.currentJob
      if (!job) {
        engine.pump()
        return
      }
      var dir = String(stageDirOut.text || "").trim()
      if (dir !== "" && engine.isStageDir(job, dir)) job._stageDir = dir
      if (engine.cancelRequested || job.status === "cancelling") {
        engine.cancelRequested = false
        engine.finishJob(job, "cancelled", "")
        return
      }
      if (exitCode !== 0 || job._stageDir === "") {
        engine.finishJob(job, "error", "Could not create a staging directory in the output folder")
        return
      }
      engine.notifyNow()
      engine.startProc(job)
    }
  }

  // The helper reads the private info JSON, writes tags, and removes every
  // temporary metadata file. Its argv contains paths only, never the title.
  Process {
    id: metadataProc
    property var payload: ({})
    command: ["python3", metadataHelper]
    stdinEnabled: true
    onStarted: write(JSON.stringify(metadataProc.payload) + "\n")
    stdout: StdioCollector { waitForEnd: true }
    stderr: StdioCollector {
      id: metadataErr
      waitForEnd: true
    }
    onExited: function(exitCode) {
      var job = engine.jobById(engine.metadataJobId)
      engine.metadataJobId = -1
      if (!job) {
        engine.pump()
        return
      }
      if (engine.cancelRequested || job.status === "cancelling") {
        engine.cancelRequested = false
        engine.finishJob(job, "cancelled", "")
        return
      }
      if (exitCode === 0) engine.finishJob(job, "done", "")
      else engine.finishJob(job, "error", "Metadata could not be written privately")
    }
  }

  // Publish the staged downloads. An existing destination that the user did
  // not approve stops with exit code 3 and pauses the job for another decision;
  // staged files stay intact until the user continues or stops.
  Process {
    id: publishProc
    property var payload: ({})
    command: ["python3", publishHelper]
    stdinEnabled: true
    onStarted: write(JSON.stringify(publishProc.payload) + "\n")
    stdout: StdioCollector {
      id: publishOut
      waitForEnd: true
    }
    stderr: StdioCollector {
      id: publishErr
      waitForEnd: true
    }
    onExited: function(exitCode) {
      var job = engine.jobById(engine.publishJobId)
      engine.publishJobId = -1
      if (!job) {
        engine.pump()
        return
      }
      if (engine.cancelRequested || job.status === "cancelling") {
        engine.cancelRequested = false
        engine.finishJob(job, "cancelled", "")
        return
      }
      if (exitCode === 3) {
        var conflicts = engine.readConvertConflicts(publishOut.text)
        if (!conflicts) {
          engine.finishJob(job, "error", engine.conflictLabel(job))
          return
        }
        job.status = "confirming"
        job._stage = "publish"
        job.conflicts = conflicts
        engine.notifyNow()
        engine.attention()
        return
      }
      if (exitCode !== 0) {
        var publishStderr = String(publishErr.text || "")
        if (publishStderr.indexOf("destination exists") >= 0) {
          var refused = engine.readConvertConflicts(publishOut.text)
          engine.finishJob(job, "error", engine.conflictMessage(refused))
          return
        }
        engine.finishJob(job, "error", "Could not publish the downloaded files")
        return
      }
      var records = engine.readConvertResult(publishOut.text)
      if (!records) {
        engine.finishJob(job, "error", "The published file manifest was invalid")
        return
      }
      engine.afterPublish(job, records)
    }
  }

  // Private ffmpeg conversion for codecs yt-dlp cannot produce (AC-3, E-AC-3,
  // WavPack, AV1 and VP9). The helper publishes each result atomically, removes
  // the intermediate, and returns the final file paths so the metadata helper
  // sees the converted files. An existing destination that the user did not
  // approve stops the run with exit code 3 and the job waits in "confirming"
  // for the user's decision (resolveConflict). Only approved destinations are
  // replaced; other outputs are created atomically without replacing a file.
  Process {
    id: convertProc
    property var payload: ({})
    command: ["python3", convertHelper]
    stdinEnabled: true
    onStarted: write(JSON.stringify(convertProc.payload) + "\n")
    stdout: StdioCollector {
      id: convertOut
      waitForEnd: true
    }
    stderr: StdioCollector {
      id: convertErr
      waitForEnd: true
    }
    onExited: function(exitCode) {
      var job = engine.jobById(engine.convertJobId)
      engine.convertJobId = -1
      if (!job) {
        engine.pump()
        return
      }
      if (engine.cancelRequested || job.status === "cancelling") {
        engine.cancelRequested = false
        engine.finishJob(job, "cancelled", "")
        return
      }
      if (exitCode === 3) {
        var conflicts = engine.readConvertConflicts(convertOut.text)
        if (!conflicts) {
          // Exit code 3 always means a destination conflict, so the reason is
          // known even when the report itself is unusable.
          engine.finishJob(job, "error", engine.conflictLabel(job))
          return
        }
        // Pause the job (it stays the active job, so the queue waits) and ask
        // the shell to show the choice to the user.
        job.status = "confirming"
        job._stage = "convert"
        job.conflicts = conflicts
        engine.notifyNow()
        engine.attention()
        return
      }
      if (exitCode !== 0) {
        // A destination that appeared while the helper was running is refused
        // with "destination exists" on stderr; the helper names the refused
        // files in its conflict report, so show that reason instead of a
        // generic conversion failure.
        var convertStderr = String(convertErr.text || "")
        if (convertStderr.indexOf("destination exists") >= 0) {
          var raced = engine.readConvertConflicts(convertOut.text)
          engine.finishJob(job, "error", engine.conflictMessage(raced))
          return
        }
        engine.finishJob(job, "error", "Could not convert to " + Formats.shortLabel(job.format))
        return
      }
      var updated = engine.readConvertResult(convertOut.text)
      if (!updated) {
        engine.finishJob(job, "error", "The converted file manifest was invalid")
        return
      }
      job.manifest = updated
      job.fileCount = updated.length
      if (updated.length > 0) job.filepath = updated[updated.length - 1].file
      if (job.embedMetadata) engine.startMetadata(job)
      else engine.finishJob(job, "done", "")
    }
  }

  // The download size is not the final file size after audio conversion, so
  // replace it with the on-disk size once the file has moved into place.
  Process {
    id: statProc
    command: []
    stdout: StdioCollector {
      id: statCollector
      waitForEnd: true
    }
    onExited: function(exitCode) {
      if (exitCode === 0 && engine.statJobId >= 0) {
        var job = engine.jobById(engine.statJobId)
        var size = parseFloat(String(statCollector.text || "").trim())
        if (job && isFinite(size) && size > 0) {
          job.total = size
          engine.notifyNow()
        }
      }
      engine.statJobId = -1
    }
  }

  Process {
    id: proc
    command: []

    stdout: SplitParser {
      onRead: function(line) { engine.handleLine(String(line)) }
    }

    stderr: StdioCollector {
      id: stderrCollector
      waitForEnd: true
      onStreamFinished: engine.stderrText = text
    }

    onExited: function(exitCode, exitStatus) {
      if (engine.stderrText === "" && stderrCollector.text !== "")
        engine.stderrText = stderrCollector.text
      engine.handleExit(exitCode)
    }
  }
}

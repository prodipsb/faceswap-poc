<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{{ $title ?? 'FaceSwap Studio' }} — AI Face Swap</title>
  <script src="https://cdn.tailwindcss.com"></script>
  @verbatim
  <style>
    body { background: radial-gradient(1200px 600px at 80% -10%, rgba(99,102,241,.14), transparent), #0b0f19; color: #e2e8f0; font-family: Inter, system-ui, sans-serif; }
    .glass { background: rgba(17,24,39,.78); backdrop-filter: blur(12px); border: 1px solid rgba(148,163,184,.14); }
    .drop-active { border-color: #6366f1 !important; background: rgba(99,102,241,.08) !important; }
    input[type="range"] { accent-color: #6366f1; }
    .spin { animation: spin 1s linear infinite; } @keyframes spin { to { transform: rotate(360deg); } }
    .toast { animation: fade .25s ease-out; } @keyframes fade { from { opacity: 0; transform: translateY(8px); } }
  </style>
  @endverbatim
</head>
<body class="min-h-screen flex flex-col">
  <script>
    window.FACESWAP_CONFIG = {
      // Point this at your FastAPI service, or at a Laravel proxy route (recommended, see README).
      apiBase: @json($apiBase ?? config('services.faceswap.url', '')),
      // Laravel CSRF for same-origin proxy routes; add 'X-API-Key' here only for server-rendered trusted pages.
      headers: @json(array_merge(['X-CSRF-TOKEN' => csrf_token()], $apiHeaders ?? []))
    };
  </script>

  <header class="border-b border-slate-800/80 bg-slate-950/70 sticky top-0 z-20 backdrop-blur">
    <div class="max-w-7xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between">
      <div class="flex items-center gap-3">
        <div class="w-9 h-9 rounded-xl bg-gradient-to-br from-indigo-500 to-purple-600 flex items-center justify-center font-bold text-white shadow-lg shadow-indigo-500/20">FS</div>
        <div>
          <h1 class="font-semibold text-slate-100 tracking-tight leading-none">FaceSwap Studio</h1>
          <p class="text-xs text-slate-400 mt-1 hidden sm:block">AI face swap for images &amp; videos</p>
        </div>
      </div>
      <div class="flex items-center gap-2 text-xs">
        <span id="badge-api" class="px-2.5 py-1 rounded-full bg-slate-800 text-slate-400 border border-slate-700">Connecting…</span>
        <span id="badge-restorer" class="px-2.5 py-1 rounded-full bg-slate-800 text-slate-400 border border-slate-700 hidden sm:inline">Enhancer…</span>
      </div>
    </div>
  </header>

  <main class="max-w-7xl w-full mx-auto px-4 sm:px-6 py-8 grid grid-cols-1 lg:grid-cols-12 gap-6 flex-1">
    <section class="lg:col-span-5 flex flex-col gap-6">
      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-1 gap-4">
        <div id="drop-source" tabindex="0" role="button" aria-label="Choose source face image"
             class="glass rounded-2xl p-4 border-2 border-dashed border-slate-700/80 hover:border-indigo-500/60 focus:border-indigo-500 outline-none transition cursor-pointer">
          <input id="input-source" type="file" accept="image/jpeg,image/png,image/webp,image/bmp" class="hidden" />
          <div class="flex items-center justify-between mb-2">
            <span class="text-xs font-semibold uppercase tracking-wider text-indigo-400">1. Source face (image)</span>
            <span id="source-name" class="text-xs text-slate-400 truncate max-w-[140px]">No file</span>
          </div>
          <div class="h-44 rounded-xl bg-slate-900/90 flex items-center justify-center overflow-hidden border border-slate-800">
            <img id="preview-source" class="hidden w-full h-full object-contain" alt="Source preview" />
            <div id="placeholder-source" class="text-center px-4">
              <p class="text-sm font-medium text-slate-300">Drop a face photo or click to browse</p>
              <p class="text-xs text-slate-500 mt-1">Clear, front-facing JPG / PNG / WebP works best</p>
            </div>
          </div>
        </div>

        <div id="drop-target" tabindex="0" role="button" aria-label="Choose target image or video"
             class="glass rounded-2xl p-4 border-2 border-dashed border-slate-700/80 hover:border-purple-500/60 focus:border-purple-500 outline-none transition cursor-pointer">
          <input id="input-target" type="file" accept="image/jpeg,image/png,image/webp,image/bmp,video/mp4,video/quicktime,video/webm,video/x-matroska,video/x-msvideo" class="hidden" />
          <div class="flex items-center justify-between mb-2">
            <span class="text-xs font-semibold uppercase tracking-wider text-purple-400">2. Target (video or image)</span>
            <span id="target-name" class="text-xs text-slate-400 truncate max-w-[140px]">No file</span>
          </div>
          <div class="h-44 rounded-xl bg-slate-900/90 flex items-center justify-center overflow-hidden border border-slate-800">
            <img id="preview-target-img" class="hidden w-full h-full object-contain" alt="Target preview" />
            <video id="preview-target-vid" class="hidden w-full h-full object-contain" controls muted></video>
            <div id="placeholder-target" class="text-center px-4">
              <p class="text-sm font-medium text-slate-300">Drop target video or image</p>
              <p id="limits-hint" class="text-xs text-slate-500 mt-1">MP4, MOV, WebM, JPG, PNG</p>
            </div>
          </div>
        </div>
      </div>

      <div class="glass rounded-2xl p-5 flex flex-col gap-4">
        <h2 class="text-sm font-semibold text-slate-200">Blending &amp; quality</h2>
        <div>
          <div class="flex justify-between text-xs mb-1"><label for="ctrl-color" class="text-slate-400">Skin colour match</label><span id="val-color" class="text-slate-200 font-mono">0.55</span></div>
          <input id="ctrl-color" type="range" min="0" max="1" step="0.05" value="0.55" class="w-full" />
        </div>
        <div>
          <div class="flex justify-between text-xs mb-1"><label for="ctrl-jaw" class="text-slate-400">Jawline feather</label><span id="val-jaw" class="text-slate-200 font-mono">0.65</span></div>
          <input id="ctrl-jaw" type="range" min="0" max="1" step="0.05" value="0.65" class="w-full" />
        </div>
        <div id="clip-wrap" class="hidden rounded-xl bg-slate-900/80 border border-slate-800 p-3">
          <div class="flex justify-between text-xs mb-2">
            <span class="text-slate-300 font-medium">Clip range <span id="clip-limit" class="text-slate-500"></span></span>
            <span id="val-clip" class="text-slate-200 font-mono">0:00 – 2:00</span>
          </div>
          <div class="grid grid-cols-2 gap-4">
            <div>
              <div class="flex justify-between text-xs mb-1"><label for="ctrl-start" class="text-slate-400">Start</label><span id="val-start" class="text-slate-200 font-mono">0:00</span></div>
              <input id="ctrl-start" type="range" min="0" max="0" step="1" value="0" class="w-full" />
            </div>
            <div>
              <div class="flex justify-between text-xs mb-1"><label for="ctrl-end" class="text-slate-400">End</label><span id="val-end" class="text-slate-200 font-mono">2:00</span></div>
              <input id="ctrl-end" type="range" min="1" max="120" step="1" value="120" class="w-full" />
            </div>
          </div>
          <div class="relative h-2 mt-3 rounded-full bg-slate-800 overflow-hidden" aria-hidden="true"><div id="clip-bar" class="absolute inset-y-0 bg-gradient-to-r from-indigo-500 to-purple-500 rounded-full" style="left:0;width:100%"></div></div>
          <p class="text-[11px] text-slate-400 mt-1.5">Selected length: <span id="val-len" class="font-mono text-slate-200">2:00</span></p>
          <button id="btn-clip-preview" type="button" class="mt-3 w-full py-1.5 rounded-lg text-xs bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 transition">Preview selected range</button>
          <p id="clip-note" class="text-[11px] text-slate-500 mt-2">Only this part of the video is face-swapped.</p>
        </div>
        <div id="fps-control-wrap" class="hidden">
          <div class="flex justify-between text-xs mb-1"><label for="ctrl-fps" class="text-slate-400">Video FPS cap (lower = much faster)</label><span id="val-fps" class="text-slate-200 font-mono">12 fps</span></div>
          <input id="ctrl-fps" type="range" min="6" max="30" step="2" value="12" class="w-full" />
          <div class="flex justify-between text-xs mt-3 mb-1"><label for="ctrl-height" class="text-slate-400">Max video height</label><span id="val-height" class="text-slate-200 font-mono">720p</span></div>
          <select id="ctrl-height" class="w-full bg-slate-900 border border-slate-800 rounded-lg text-xs p-2">
            <option value="480">480p (fastest)</option><option value="720" selected>720p</option><option value="1080">1080p</option><option value="0">Original</option>
          </select>
          <p class="text-[11px] text-slate-500 mt-2">Tip: keep "Face enhance" off for videos on small servers; it is the slowest step.</p>
        </div>
        <div class="grid grid-cols-2 gap-3 pt-1">
          <label class="flex items-center gap-2.5 p-2.5 rounded-xl bg-slate-900/80 border border-slate-800 cursor-pointer text-xs">
            <input id="ctrl-restorer" type="checkbox" checked class="rounded accent-indigo-500" /><span>Face enhance (GFPGAN)</span>
          </label>
          <label class="flex items-center gap-2.5 p-2.5 rounded-xl bg-slate-900/80 border border-slate-800 cursor-pointer text-xs">
            <input id="ctrl-all-faces" type="checkbox" class="rounded accent-indigo-500" /><span>Swap all faces</span>
          </label>
        </div>
        <div class="flex gap-2">
          <button id="btn-run" disabled class="flex-1 py-3 rounded-xl font-semibold text-sm text-white bg-gradient-to-r from-indigo-600 to-purple-600 hover:from-indigo-500 hover:to-purple-500 disabled:opacity-40 disabled:cursor-not-allowed transition shadow-lg shadow-indigo-600/20">Start face swap</button>
          <button id="btn-cancel" class="hidden px-4 rounded-xl text-sm font-medium bg-slate-800 hover:bg-rose-900/60 text-slate-200 border border-slate-700 transition">Cancel</button>
        </div>
        <p class="text-[11px] leading-relaxed text-slate-500">Only use photos and videos of people who have given you consent. Output may be subject to local deepfake and privacy laws.</p>
      </div>
    </section>

    <section class="lg:col-span-7 glass rounded-2xl p-6 flex flex-col justify-between min-h-[540px]">
      <div class="flex items-center justify-between gap-3 border-b border-slate-800 pb-4">
        <div class="min-w-0">
          <h2 class="text-base font-semibold text-slate-100">Output preview</h2>
          <p id="status-text" class="text-xs text-slate-400 mt-0.5 truncate" aria-live="polite">Upload a source face and target media to begin</p>
        </div>
        <div class="flex items-center gap-2 shrink-0">
          <button id="btn-cleanup" class="hidden px-3 py-1.5 rounded-lg text-xs bg-slate-800 hover:bg-rose-950/70 text-slate-300 hover:text-rose-300 border border-slate-700 transition">Delete from server</button>
          <a id="btn-download" href="#" class="hidden px-4 py-1.5 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 text-white transition">Download</a>
        </div>
      </div>

      <div class="flex-1 flex flex-col items-center justify-center my-6 rounded-xl bg-slate-950/90 border border-slate-800/90 overflow-hidden relative p-4">
        <div id="empty-state" class="text-center max-w-sm">
          <div class="w-12 h-12 rounded-2xl bg-slate-900 border border-slate-800 mx-auto mb-3 flex items-center justify-center text-slate-500 text-lg">✦</div>
          <p class="text-sm font-medium text-slate-300">Rendered output will appear here</p>
          <p class="text-xs text-slate-500 mt-1">Original video audio is preserved automatically</p>
        </div>
        <div id="busy-state" class="hidden text-center">
          <div class="w-10 h-10 mx-auto mb-3 rounded-full border-2 border-slate-700 border-t-indigo-500 spin"></div>
          <p id="busy-text" class="text-sm text-slate-300">Working…</p>
        </div>
        <img id="result-img" class="hidden max-h-[440px] w-auto object-contain rounded-lg" alt="Swapped result" />
        <video id="result-vid" class="hidden max-h-[440px] w-full rounded-lg" controls playsinline></video>
      </div>

      <div>
        <div class="flex justify-between text-xs text-slate-400 mb-1.5">
          <span id="progress-label">Idle</span><span id="progress-pct" class="font-mono">0%</span>
        </div>
        <div class="w-full h-2 rounded-full bg-slate-900 overflow-hidden border border-slate-800" role="progressbar" aria-valuemin="0" aria-valuemax="100">
          <div id="progress-bar" class="h-full bg-gradient-to-r from-indigo-500 to-purple-500 transition-all duration-300" style="width:0%"></div>
        </div>
      </div>
    </section>
  </main>

  <div id="toasts" class="fixed bottom-4 right-4 z-50 flex flex-col gap-2"></div>

  @verbatim
  <script>
    (() => {
      const CFG = window.FACESWAP_CONFIG;
      const API = (CFG.apiBase || "").replace(/\/+$/, "") + "/api/v1";
      const $ = (id) => document.getElementById(id);
      const IMG_EXT = ["jpg", "jpeg", "png", "webp", "bmp"];
      const VID_EXT = ["mp4", "mov", "avi", "mkv", "webm"];
      const ext = (f) => (f.name.split(".").pop() || "").toLowerCase();

      let sourceFile = null, targetFile = null, jobId = null, timer = null, objectUrl = null, runStart = 0;
      let limits = { max_image_mb: 15, max_video_mb: 200, max_video_seconds: 120 };

      function api(path, opts = {}) {
        opts.headers = Object.assign({ Accept: "application/json" }, CFG.headers || {}, opts.headers || {});
        return fetch(API + path, opts).then(async (res) => {
          if (!res.ok) {
            let msg = res.statusText;
            try { const j = await res.json(); msg = typeof j.detail === "string" ? j.detail : (j.detail && j.detail[0] && j.detail[0].msg) || j.message || msg; } catch (_) {}
            const e = new Error(msg); e.status = res.status; throw e;
          }
          return res;
        });
      }

      function toast(msg, kind = "info") {
        const el = document.createElement("div");
        const colors = kind === "error" ? "bg-rose-950 border-rose-800 text-rose-200" : kind === "ok" ? "bg-emerald-950 border-emerald-800 text-emerald-200" : "bg-slate-900 border-slate-700 text-slate-200";
        el.className = `toast max-w-xs px-4 py-2.5 rounded-xl border text-sm shadow-xl ${colors}`;
        el.textContent = msg;
        $("toasts").appendChild(el);
        setTimeout(() => el.remove(), 5000);
      }

      function setProgress(pct, label) {
        $("progress-bar").style.width = pct + "%";
        $("progress-pct").textContent = pct + "%";
        $("progress-bar").parentElement.setAttribute("aria-valuenow", pct);
        if (label) { $("progress-label").textContent = label; $("status-text").textContent = label; $("busy-text").textContent = label; }
      }

      function setBusy(busy) {
        $("btn-run").disabled = busy || !(sourceFile && targetFile);
        $("btn-cancel").classList.toggle("hidden", !busy);
        $("busy-state").classList.toggle("hidden", !busy);
        if (busy) $("empty-state").classList.add("hidden");
      }

      function resetResult() {
        $("btn-download").classList.add("hidden");
        $("btn-cleanup").classList.add("hidden");
        for (const id of ["result-img", "result-vid"]) $(id).classList.add("hidden");
        if (objectUrl) { URL.revokeObjectURL(objectUrl); objectUrl = null; }
      }

      // ---- capabilities
      api("/capabilities").then((r) => r.json()).then((d) => {
        limits = d.limits || limits;
        $("badge-api").textContent = "API online";
        $("badge-api").className = "px-2.5 py-1 rounded-full bg-emerald-950/80 text-emerald-300 border border-emerald-800";
        const rb = $("badge-restorer");
        if (d.restorer_available) {
          rb.textContent = "Enhancer ready";
          rb.className = "px-2.5 py-1 rounded-full bg-emerald-950/80 text-emerald-300 border border-emerald-800 hidden sm:inline";
        } else {
          rb.textContent = "Enhancer unavailable";
          $("ctrl-restorer").checked = false; $("ctrl-restorer").disabled = true;
        }
        $("limits-hint").textContent = `MP4, MOV, WebM, JPG, PNG · video up to ${limits.max_video_mb} MB / ${limits.max_video_seconds || "∞"}s`;
      }).catch((e) => {
        $("badge-api").textContent = e.status === 401 ? "Unauthorized" : "API offline";
        $("badge-api").className = "px-2.5 py-1 rounded-full bg-rose-950/80 text-rose-300 border border-rose-800";
        toast(e.status === 401 ? "API key rejected." : "Cannot reach the face swap API.", "error");
      });

      // ---- sliders
      $("ctrl-color").oninput = (e) => $("val-color").textContent = (+e.target.value).toFixed(2);
      $("ctrl-jaw").oninput = (e) => $("val-jaw").textContent = (+e.target.value).toFixed(2);
      $("ctrl-height").onchange = (e) => $("val-height").textContent = e.target.value === "0" ? "original" : e.target.value + "p";
      $("ctrl-fps").oninput = (e) => $("val-fps").textContent = `${e.target.value} fps`;

      // ---- clip range (video): pick any window up to the server limit
      const fmt = (t) => { t = Math.max(0, Math.round(t)); return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`; };
      let vidDuration = 0, previewStop = null;
      const maxClip = () => limits.max_video_seconds || Infinity;

      function updateClip(from) {
        const cap = Math.min(maxClip(), vidDuration);
        let st = +$("ctrl-start").value, en = +$("ctrl-end").value;
        if (from === "start") {
          if (en <= st) en = Math.min(vidDuration, st + 1);
          if (en - st > cap) en = st + cap;
          if (en - st < 1) st = en - 1;
        } else {
          if (en <= st) st = Math.max(0, en - 1);
          if (en - st > cap) st = en - cap;
        }
        $("ctrl-start").value = st; $("ctrl-end").value = en;
        $("val-start").textContent = fmt(st);
        $("val-end").textContent = fmt(en);
        $("val-len").textContent = fmt(en - st);
        $("val-clip").textContent = `${fmt(st)} – ${fmt(en)}`;
        $("clip-bar").style.left = (st / vidDuration * 100) + "%";
        $("clip-bar").style.width = ((en - st) / vidDuration * 100) + "%";
        const v = $("preview-target-vid");
        if (v.readyState > 0) v.currentTime = from === "end" ? Math.max(st, en - 2) : st;
      }

      function setupClip(duration) {
        vidDuration = Math.floor(duration) || 0;
        const wrap = $("clip-wrap");
        if (!vidDuration) { wrap.classList.add("hidden"); return; }
        const cap = Math.min(maxClip(), vidDuration);
        for (const id of ["ctrl-start", "ctrl-end"]) { $(id).min = id === "ctrl-end" ? 1 : 0; $(id).max = id === "ctrl-end" ? vidDuration : vidDuration - 1; }
        $("ctrl-start").value = 0;
        $("ctrl-end").value = cap;
        $("clip-limit").textContent = Number.isFinite(maxClip()) ? `(max ${fmt(maxClip())} of ${fmt(vidDuration)})` : `(of ${fmt(vidDuration)})`;
        wrap.classList.remove("hidden");
        updateClip("end");
      }

      $("ctrl-start").oninput = () => updateClip("start");
      $("ctrl-end").oninput = () => updateClip("end");
      $("btn-clip-preview").onclick = () => {
        const v = $("preview-target-vid"), s = +$("ctrl-start").value, l = +$("ctrl-end").value - s;
        v.currentTime = s;
        v.play();
        clearInterval(previewStop);
        previewStop = setInterval(() => { if (v.currentTime >= s + l || v.paused) { v.pause(); clearInterval(previewStop); } }, 200);
      };

      // ---- dropzones
      function bindDropzone(dropId, inputId, onFile) {
        const zone = $(dropId), input = $(inputId);
        zone.onclick = () => input.click();
        zone.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } };
        input.onchange = (e) => { if (e.target.files[0]) onFile(e.target.files[0]); input.value = ""; };
        zone.ondragover = (e) => { e.preventDefault(); zone.classList.add("drop-active"); };
        zone.ondragleave = () => zone.classList.remove("drop-active");
        zone.ondrop = (e) => { e.preventDefault(); zone.classList.remove("drop-active"); if (e.dataTransfer.files[0]) onFile(e.dataTransfer.files[0]); };
      }

      bindDropzone("drop-source", "input-source", (file) => {
        if (!IMG_EXT.includes(ext(file))) return toast("Source must be an image (JPG, PNG, WebP).", "error");
        if (file.size > limits.max_image_mb * 1048576) return toast(`Image exceeds ${limits.max_image_mb} MB.`, "error");
        sourceFile = file;
        $("source-name").textContent = file.name;
        $("placeholder-source").classList.add("hidden");
        $("preview-source").src = URL.createObjectURL(file);
        $("preview-source").classList.remove("hidden");
        setBusy(false);
      });

      bindDropzone("drop-target", "input-target", (file) => {
        const e = ext(file), isVideo = VID_EXT.includes(e);
        if (!isVideo && !IMG_EXT.includes(e)) return toast("Unsupported target file type.", "error");
        const cap = isVideo ? limits.max_video_mb : limits.max_image_mb;
        if (file.size > cap * 1048576) return toast(`File exceeds ${cap} MB.`, "error");
        targetFile = file;
        $("target-name").textContent = file.name;
        $("placeholder-target").classList.add("hidden");
        const url = URL.createObjectURL(file);
        $("fps-control-wrap").classList.toggle("hidden", !isVideo);
        if (isVideo && !$("ctrl-restorer").disabled) $("ctrl-restorer").checked = false;
        $("preview-target-img").classList.toggle("hidden", isVideo);
        $("preview-target-vid").classList.toggle("hidden", !isVideo);
        $("clip-wrap").classList.add("hidden");
        if (isVideo) {
          const v = $("preview-target-vid");
          v.onloadedmetadata = () => setupClip(v.duration);
          v.src = url;
        } else {
          $("preview-target-img").src = url;
        }
        setBusy(false);
      });

      // ---- run
      $("btn-run").onclick = async () => {
        if (!sourceFile || !targetFile) return;
        resetResult();
        runStart = Date.now();
        setBusy(true);
        setProgress(3, "Uploading media…");

        const form = new FormData();
        form.append("source_file", sourceFile);
        form.append("target_file", targetFile);
        form.append("color_blend", $("ctrl-color").value);
        form.append("jaw_taper", $("ctrl-jaw").value);
        form.append("use_restorer", $("ctrl-restorer").checked);
        form.append("swap_all_faces", $("ctrl-all-faces").checked);
        form.append("max_fps", $("ctrl-fps").value);
        form.append("max_height", $("ctrl-height").value);
        if (!$("clip-wrap").classList.contains("hidden")) {
          form.append("start_sec", $("ctrl-start").value);
          form.append("duration_sec", +$("ctrl-end").value - +$("ctrl-start").value);
        }

        try {
          const job = await (await api("/swap", { method: "POST", body: form })).json();
          jobId = job.job_id;
          poll();
        } catch (err) {
          setBusy(false); setProgress(0, "Idle");
          $("empty-state").classList.remove("hidden");
          toast(err.message, "error");
        }
      };

      $("btn-cancel").onclick = async () => {
        if (!jobId) return;
        $("btn-cancel").disabled = true;
        try { await api(`/jobs/${jobId}/cancel`, { method: "POST" }); } catch (e) { toast(e.message, "error"); }
        $("btn-cancel").disabled = false;
      };

      function poll() {
        clearInterval(timer);
        let failures = 0;
        timer = setInterval(async () => {
          try {
            const job = await (await api(`/jobs/${jobId}`)).json();
            failures = 0;
            let label = job.message;
            if (job.status === "queued" && job.queue_position) label = `Queued — position ${job.queue_position}`;
            if (job.status === "processing" && job.progress > 8) {
              const el = (Date.now() - (runStart || Date.now())) / 1000;
              const eta = Math.max(0, Math.round(el * (100 - job.progress) / job.progress));
              label += ` · ~${eta >= 60 ? Math.round(eta / 60) + " min" : eta + " s"} left`;
            }
            setProgress(job.progress, label);

            if (job.status === "completed") { clearInterval(timer); await showResult(job); }
            else if (job.status === "failed") { clearInterval(timer); fail(job.message); }
            else if (job.status === "cancelled") { clearInterval(timer); setBusy(false); setProgress(0, "Cancelled"); $("empty-state").classList.remove("hidden"); }
          } catch (e) {
            if (e.status === 404 || ++failures > 5) { clearInterval(timer); fail(e.message); }
          }
        }, 1000);
      }

      function fail(msg) {
        setBusy(false);
        $("empty-state").classList.remove("hidden");
        setProgress(0, "Failed: " + msg);
        toast(msg, "error");
      }

      async function showResult(job) {
        try {
          // Fetch as blob so API-key / CSRF headers apply and the file can be downloaded directly.
          const blob = await (await api(`/jobs/${job.job_id}/result`, { headers: { Accept: "*/*" } })).blob();
          objectUrl = URL.createObjectURL(blob);
        } catch (e) { return fail(e.message); }

        setBusy(false);
        setProgress(100, "Done");
        const el = job.is_video ? $("result-vid") : $("result-img");
        el.src = objectUrl;
        el.classList.remove("hidden");
        const dl = $("btn-download");
        dl.href = objectUrl;
        dl.download = `faceswap_${job.job_id}.${job.is_video ? "mp4" : "jpg"}`;
        dl.classList.remove("hidden");
        $("btn-cleanup").classList.remove("hidden");
        toast("Face swap complete.", "ok");
      }

      $("btn-cleanup").onclick = async () => {
        if (!jobId) return;
        try {
          await api(`/jobs/${jobId}`, { method: "DELETE" });
          $("btn-cleanup").classList.add("hidden");
          toast("Files deleted from server.", "ok");
        } catch (e) { toast(e.message, "error"); }
      };

      setBusy(false);
    })();
  </script>
  @endverbatim
</body>
</html>

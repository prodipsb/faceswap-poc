"""FaceSwap Studio API.

REST service for swapping faces in images and videos.
Interactive docs: /docs (Swagger) and /redoc.

Configuration (environment variables):
  FACESWAP_API_KEY        If set, every /api/v1 call needs header  X-API-Key: <key>
  FACESWAP_CORS_ORIGINS   Comma separated origins, e.g. https://app.example.com  (default: none)
  FACESWAP_MAX_IMAGE_MB   Max upload size for images          (default 15)
  FACESWAP_MAX_VIDEO_MB   Max upload size for videos          (default 200)
  FACESWAP_MAX_VIDEO_SEC  Max video duration in seconds       (default 120, 0 = unlimited)
  FACESWAP_JOB_TTL_MIN    Minutes before finished jobs are purged (default 60)
  FACESWAP_MAX_QUEUE      Max queued+running jobs             (default 20)
"""
import hmac
import logging
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

# Load .env (next to this file) before reading settings; real env vars take precedence.
_env_file = Path(__file__).with_name(".env")
if _env_file.exists():
    for _line in _env_file.read_text().splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip().strip("\"'"))

from engine import FaceSwapEngine

log = logging.getLogger("faceswap")
logging.basicConfig(level=logging.INFO)

API_KEY = os.environ.get("FACESWAP_API_KEY", "").strip()
MAX_IMAGE_BYTES = int(float(os.environ.get("FACESWAP_MAX_IMAGE_MB", 15)) * 1024 * 1024)
MAX_VIDEO_BYTES = int(float(os.environ.get("FACESWAP_MAX_VIDEO_MB", 200)) * 1024 * 1024)
MAX_VIDEO_SEC = int(os.environ.get("FACESWAP_MAX_VIDEO_SEC", 120))
JOB_TTL_SEC = int(float(os.environ.get("FACESWAP_JOB_TTL_MIN", 60)) * 60)
MAX_QUEUE = int(os.environ.get("FACESWAP_MAX_QUEUE", 20))

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
VIDEO_EXT = {".mp4", ".mov", ".avi", ".mkv", ".webm"}

WORKSPACE = Path("workspace")
WORKSPACE.mkdir(exist_ok=True)
STATIC_DIR = Path("static")
STATIC_DIR.mkdir(exist_ok=True)

app = FastAPI(
    title="FaceSwap Studio API",
    version="2.0.0",
    description="Asynchronous face swapping for images and videos. "
                "Submit a job, poll its status, download the result.",
)

origins = [o.strip() for o in os.environ.get("FACESWAP_CORS_ORIGINS", "").split(",") if o.strip()]
if origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

app.mount("/static", StaticFiles(directory="static"), name="static")

engine = FaceSwapEngine()
if not shutil.which("ffmpeg"):
    log.warning("ffmpeg not found on PATH: video swaps will fail")
jobs: Dict[str, Dict[str, Any]] = {}
job_lock = threading.Lock()
worker_semaphore = threading.Semaphore(1)  # serialize jobs to protect CPU/RAM


# --------------------------------------------------------------------------- auth
def require_api_key(x_api_key: Optional[str] = Header(default=None)) -> None:
    if not API_KEY:
        return
    if not x_api_key or not hmac.compare_digest(x_api_key, API_KEY):
        raise HTTPException(status_code=401, detail="Invalid or missing API key.")


# --------------------------------------------------------------------------- helpers
def _public(job: Dict[str, Any]) -> Dict[str, Any]:
    queued = [j for j in jobs.values() if j["status"] == "queued"]
    queued.sort(key=lambda j: j["created_at"])
    position = None
    if job["status"] == "queued":
        position = next((i + 1 for i, j in enumerate(queued) if j["job_id"] == job["job_id"]), None)
    return {
        "job_id": job["job_id"],
        "status": job["status"],
        "progress": job["progress"],
        "message": job["message"],
        "is_video": job["is_video"],
        "queue_position": position,
        "created_at": job["created_at"],
        "output_url": job["output_url"],
        "error": job.get("error"),
    }


def _set(job_id: str, **fields) -> None:
    with job_lock:
        if job_id in jobs:
            jobs[job_id].update(fields)


async def _save_upload(upload: UploadFile, dest: Path, limit: int) -> None:
    size = 0
    with dest.open("wb") as fh:
        while chunk := await upload.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                fh.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(413, f"File '{upload.filename}' exceeds {limit // (1024 * 1024)} MB limit.")
            fh.write(chunk)
    if size == 0:
        raise HTTPException(400, f"File '{upload.filename}' is empty.")


def _purge_job(job_id: str) -> None:
    with job_lock:
        job = jobs.pop(job_id, None)
    if job:
        shutil.rmtree(job["job_dir"], ignore_errors=True)


def _janitor() -> None:
    while True:
        time.sleep(60)
        now = time.time()
        with job_lock:
            stale = [
                jid for jid, j in jobs.items()
                if j["status"] in {"completed", "failed", "cancelled"} and now - j["created_at"] > JOB_TTL_SEC
            ]
        for jid in stale:
            _purge_job(jid)
            log.info("Purged expired job %s", jid)


threading.Thread(target=_janitor, daemon=True).start()


def run_job(job_id: str, source_path: Path, target_path: Path, output_path: Path, is_video: bool, params: dict) -> None:
    with worker_semaphore:
        if jobs.get(job_id, {}).get("cancel"):
            _set(job_id, status="cancelled", message="Cancelled", progress=0)
            return
        try:
            _set(job_id, status="processing", message="Analyzing faces...", progress=5)
            if is_video:
                def on_progress(pct: int, msg: str):
                    _set(job_id, progress=pct, message=msg)

                engine.process_video(
                    str(source_path), str(target_path), str(output_path),
                    progress_cb=on_progress,
                    should_cancel=lambda: bool(jobs.get(job_id, {}).get("cancel")),
                    max_seconds=MAX_VIDEO_SEC,
                    **params,
                )
            else:
                engine.process_image(str(source_path), str(target_path), str(output_path), **params)

            _set(job_id, status="completed", progress=100, message="Ready",
                 output_url=f"/api/v1/jobs/{job_id}/result")
        except InterruptedError:
            _set(job_id, status="cancelled", message="Cancelled")
        except Exception as exc:  # noqa: BLE001
            log.exception("Job %s failed", job_id)
            _set(job_id, status="failed", message=str(exc), error=str(exc))
        finally:
            # inputs are no longer needed; keep only the output
            source_path.unlink(missing_ok=True)
            target_path.unlink(missing_ok=True)


# --------------------------------------------------------------------------- routes
@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def index():
    return (STATIC_DIR / "index.html").read_text(encoding="utf-8")


@app.get("/api/v1/health", tags=["system"])
def health():
    with job_lock:
        active = sum(1 for j in jobs.values() if j["status"] in {"queued", "processing"})
    return {"status": "ok", "active_jobs": active}


@app.get("/api/v1/diagnostics", tags=["system"], dependencies=[Depends(require_api_key)])
def diagnostics():
    """Checks everything a swap job needs. Open /api/v1/diagnostics in a browser when swaps fail."""
    import sys
    ffmpeg = shutil.which("ffmpeg")
    checks = {
        "ffmpeg": {"ok": bool(ffmpeg), "detail": ffmpeg or "not found on PATH (videos will fail): sudo apt install ffmpeg"},
        "swapper_model": {"ok": os.path.exists(engine_swapper_path()), "detail": engine_swapper_path()},
        "restorer_model": {"ok": engine.restorer is not None, "detail": "optional (GFPGAN)"},
        "workspace_writable": {"ok": os.access(WORKSPACE, os.W_OK), "detail": str(WORKSPACE.resolve())},
    }
    return {"python": sys.version.split()[0], "cwd": os.getcwd(), "checks": checks,
            "all_ok": all(c["ok"] for k, c in checks.items() if k != "restorer_model")}


def engine_swapper_path() -> str:
    return os.environ.get("FACESWAP_SWAPPER_PATH", "models/inswapper_128.onnx")


@app.get("/api/v1/capabilities", tags=["system"], dependencies=[Depends(require_api_key)])
def capabilities():
    return {
        "restorer_available": engine.restorer is not None,
        "execution_provider": "CPUExecutionProvider",
        "auth_required": bool(API_KEY),
        "limits": {
            "max_image_mb": MAX_IMAGE_BYTES // (1024 * 1024),
            "max_video_mb": MAX_VIDEO_BYTES // (1024 * 1024),
            "max_video_seconds": MAX_VIDEO_SEC,
            "job_ttl_minutes": JOB_TTL_SEC // 60,
        },
        "formats": {"image": sorted(IMAGE_EXT), "video": sorted(VIDEO_EXT)},
    }


@app.post("/api/v1/swap", status_code=202, tags=["jobs"], dependencies=[Depends(require_api_key)])
async def create_swap_job(
    source_file: UploadFile = File(..., description="Image containing the face to use"),
    target_file: UploadFile = File(..., description="Image or video to place the face into"),
    color_blend: float = Form(0.55, ge=0.0, le=1.0),
    jaw_taper: float = Form(0.65, ge=0.0, le=1.0),
    use_restorer: bool = Form(True),
    swap_all_faces: bool = Form(False),
    max_fps: int = Form(12, ge=5, le=60),
    max_height: int = Form(720, ge=0, le=2160, description="Downscale videos taller than this (0 = keep original)"),
    start_sec: float = Form(0.0, ge=0.0, description="Video only: start of the clip range in seconds"),
    duration_sec: float = Form(0.0, ge=0.0, description="Video only: clip length in seconds (0 = until the end)"),
):
    src_ext = Path(source_file.filename or "").suffix.lower()
    tgt_ext = Path(target_file.filename or "").suffix.lower()
    if src_ext not in IMAGE_EXT:
        raise HTTPException(415, f"Source must be an image ({', '.join(sorted(IMAGE_EXT))}).")
    if tgt_ext not in IMAGE_EXT | VIDEO_EXT:
        raise HTTPException(415, "Target must be an image or video (mp4, mov, avi, mkv, webm).")

    with job_lock:
        active = sum(1 for j in jobs.values() if j["status"] in {"queued", "processing"})
    if active >= MAX_QUEUE:
        raise HTTPException(429, "Server is busy, please retry shortly.", headers={"Retry-After": "30"})

    is_video = tgt_ext in VIDEO_EXT
    job_id = uuid.uuid4().hex[:12]
    job_dir = WORKSPACE / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    source_path = job_dir / f"source{src_ext}"
    target_path = job_dir / f"target{tgt_ext}"
    output_path = job_dir / ("output.mp4" if is_video else "output.jpg")

    try:
        await _save_upload(source_file, source_path, MAX_IMAGE_BYTES)
        await _save_upload(target_file, target_path, MAX_VIDEO_BYTES if is_video else MAX_IMAGE_BYTES)
    except HTTPException:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise

    params = {
        "color_blend": color_blend,
        "jaw_taper": jaw_taper,
        "use_restorer": use_restorer,
        "swap_all_faces": swap_all_faces,
    }
    if is_video:
        params["max_fps"] = max_fps
        params["max_height"] = max_height
        params["start_sec"] = start_sec
        params["duration_sec"] = duration_sec

    with job_lock:
        jobs[job_id] = {
            "job_id": job_id, "status": "queued", "progress": 0, "message": "Queued...",
            "is_video": is_video, "created_at": time.time(), "output_path": str(output_path),
            "job_dir": str(job_dir), "output_url": None, "cancel": False, "error": None,
        }
        snapshot = _public(jobs[job_id])

    threading.Thread(
        target=run_job, args=(job_id, source_path, target_path, output_path, is_video, params), daemon=True
    ).start()
    return snapshot


@app.get("/api/v1/jobs", tags=["jobs"], dependencies=[Depends(require_api_key)])
def list_jobs():
    with job_lock:
        items = sorted(jobs.values(), key=lambda j: j["created_at"], reverse=True)
        return {"jobs": [_public(j) for j in items]}


@app.get("/api/v1/jobs/{job_id}", tags=["jobs"], dependencies=[Depends(require_api_key)])
def get_job(job_id: str):
    with job_lock:
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(404, "Job not found.")
        return _public(job)


@app.get("/api/v1/jobs/{job_id}/result", tags=["jobs"], dependencies=[Depends(require_api_key)])
def download_result(job_id: str):
    with job_lock:
        job = jobs.get(job_id)
        if not job or job["status"] != "completed":
            raise HTTPException(404, "Result not ready.")
        out_path = Path(job["output_path"])
        media_type = "video/mp4" if job["is_video"] else "image/jpeg"
    if not out_path.exists():
        raise HTTPException(410, "Result no longer available.")
    return FileResponse(out_path, media_type=media_type, filename=f"faceswap_{job_id}{out_path.suffix}")


@app.post("/api/v1/jobs/{job_id}/cancel", tags=["jobs"], dependencies=[Depends(require_api_key)])
def cancel_job(job_id: str):
    with job_lock:
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(404, "Job not found.")
        if job["status"] in {"queued", "processing"}:
            job["cancel"] = True
            job["message"] = "Cancelling..."
        return _public(job)


@app.delete("/api/v1/jobs/{job_id}", tags=["jobs"], dependencies=[Depends(require_api_key)])
def delete_job(job_id: str):
    with job_lock:
        job = jobs.get(job_id)
        if job and job["status"] in {"queued", "processing"}:
            raise HTTPException(409, "Job is still running; cancel it first.")
    _purge_job(job_id)
    return {"deleted": True}

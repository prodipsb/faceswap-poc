import os
import time
import uuid
import threading
from pathlib import Path
from typing import Dict, Any

from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from engine import FaceSwapEngine

WORKSPACE = Path("workspace")
WORKSPACE.mkdir(exist_ok=True)
STATIC_DIR = Path("static")
STATIC_DIR.mkdir(exist_ok=True)

app = FastAPI(title="FaceSwap Studio")
app.mount("/static", StaticFiles(directory="static"), name="static")

engine = FaceSwapEngine()
jobs: Dict[str, Dict[str, Any]] = {}
job_lock = threading.Lock()
worker_semaphore = threading.Semaphore(1)  # Serialize jobs to protect CPU/RAM on smartivr-uat


def run_job(job_id: str, source_path: Path, target_path: Path, output_path: Path, is_video: bool, params: dict) -> None:
    with worker_semaphore:
        try:
            with job_lock:
                jobs[job_id]["status"] = "processing"
                jobs[job_id]["message"] = "Analyzing faces..."
                jobs[job_id]["progress"] = 5

            if is_video:
                def on_progress(pct: int, msg: str):
                    with job_lock:
                        jobs[job_id]["progress"] = pct
                        jobs[job_id]["message"] = msg

                engine.process_video(
                    str(source_path),
                    str(target_path),
                    str(output_path),
                    progress_cb=on_progress,
                    **params,
                )
            else:
                engine.process_image(
                    str(source_path),
                    str(target_path),
                    str(output_path),
                    **params,
                )

            with job_lock:
                jobs[job_id]["status"] = "completed"
                jobs[job_id]["progress"] = 100
                jobs[job_id]["message"] = "Ready"
                jobs[job_id]["output_url"] = f"/api/jobs/{job_id}/result"
        except Exception as exc:
            with job_lock:
                jobs[job_id]["status"] = "failed"
                jobs[job_id]["message"] = str(exc)


@app.get("/", response_class=HTMLResponse)
def index():
    return (STATIC_DIR / "index.html").read_text(encoding="utf-8")


@app.get("/api/capabilities")
def capabilities():
    return {
        "restorer_available": engine.restorer is not None,
        "execution_provider": "CPUExecutionProvider",
    }


@app.post("/api/swap")
async def create_swap_job(
    source_file: UploadFile = File(...),
    target_file: UploadFile = File(...),
    color_blend: float = Form(0.55),
    jaw_taper: float = Form(0.65),
    use_restorer: bool = Form(True),
    swap_all_faces: bool = Form(False),
    max_fps: int = Form(24),
):
    job_id = uuid.uuid4().hex[:12]
    job_dir = WORKSPACE / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    src_ext = Path(source_file.filename or "source.jpg").suffix.lower() or ".jpg"
    tgt_ext = Path(target_file.filename or "target.jpg").suffix.lower() or ".jpg"

    is_video = tgt_ext in {".mp4", ".mov", ".avi", ".mkv", ".webm"}
    out_ext = ".mp4" if is_video else ".jpg"

    source_path = job_dir / f"source{src_ext}"
    target_path = job_dir / f"target{tgt_ext}"
    output_path = job_dir / f"output{out_ext}"

    source_path.write_bytes(await source_file.read())
    target_path.write_bytes(await target_file.read())

    params = {
        "color_blend": float(color_blend),
        "jaw_taper": float(jaw_taper),
        "use_restorer": bool(use_restorer),
        "swap_all_faces": bool(swap_all_faces),
    }
    if is_video:
        params["max_fps"] = int(max_fps)

    with job_lock:
        jobs[job_id] = {
            "job_id": job_id,
            "status": "queued",
            "progress": 0,
            "message": "Queued...",
            "is_video": is_video,
            "created_at": time.time(),
            "output_path": str(output_path),
            "job_dir": str(job_dir),
            "output_url": None,
        }

    thread = threading.Thread(
        target=run_job,
        args=(job_id, source_path, target_path, output_path, is_video, params),
        daemon=True,
    )
    thread.start()
    return {"job_id": job_id, "is_video": is_video}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    with job_lock:
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        return {
            "job_id": job["job_id"],
            "status": job["status"],
            "progress": job["progress"],
            "message": job["message"],
            "is_video": job["is_video"],
            "output_url": job["output_url"],
        }


@app.get("/api/jobs/{job_id}/result")
def download_result(job_id: str):
    with job_lock:
        job = jobs.get(job_id)
        if not job or job["status"] != "completed":
            raise HTTPException(status_code=404, detail="Result not ready")
        out_path = Path(job["output_path"])
        media_type = "video/mp4" if job["is_video"] else "image/jpeg"
        filename = f"faceswap_{job_id}{out_path.suffix}"
    return FileResponse(out_path, media_type=media_type, filename=filename)


@app.delete("/api/jobs/{job_id}")
def cleanup_job(job_id: str):
    import shutil
    with job_lock:
        job = jobs.pop(job_id, None)
    if job and os.path.exists(job["job_dir"]):
        shutil.rmtree(job["job_dir"], ignore_errors=True)
    return {"deleted": True}

# FaceSwap Studio

Face swap API and web UI for images and videos, built on InsightFace `inswapper_128` with an optional GFPGAN face restorer. Runs on CPU, so no GPU is required.

> **Use responsibly:** only swap faces with the subject's consent.

## Features
- Image and video face swapping (FastAPI backend, single-page UI at `/`)
- Async job queue with progress, queue position, cancel and delete
- API-key auth, upload size/duration limits, CORS allow-list, auto-purge of old jobs
- Tuning options: color blend, jaw taper, GFPGAN restoring, swap all faces, FPS cap, downscale
- Laravel Blade view and proxy controller that keeps the API key server-side

## Requirements
- Python 3.10+
- `ffmpeg` on `PATH` (needed for video; `sudo apt install ffmpeg`)
- Model files in `./models`:
  - `inswapper_128.onnx` (required)
  - `GFPGANv1.4.onnx` (optional, enables face restoring)

## Quick start
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env && export $(grep -v '^#' .env | xargs)
uvicorn app:app --host 0.0.0.0 --port 8000
```
- UI: http://localhost:8000/
- Swagger docs: http://localhost:8000/docs
- Troubleshooting: `/api/v1/diagnostics` checks ffmpeg, models and workspace permissions.

## Configuration (environment variables)
| Variable | Default | Description |
|---|---|---|
| `FACESWAP_API_KEY` | _(empty)_ | If set, required in the `X-API-Key` header. Empty disables auth. |
| `FACESWAP_CORS_ORIGINS` | _(empty)_ | Comma-separated allowed origins |
| `FACESWAP_MAX_IMAGE_MB` | 15 | Max image upload size |
| `FACESWAP_MAX_VIDEO_MB` | 200 | Max video upload size |
| `FACESWAP_MAX_VIDEO_SEC` | 120 | Max video duration |
| `FACESWAP_JOB_TTL_MIN` | 60 | Finished jobs are purged after this many minutes |
| `FACESWAP_MAX_QUEUE` | 20 | Max active jobs before returning 429 |
| `FACESWAP_THREADS` | CPU count | ONNX/OpenMP thread count |
| `FACESWAP_DET_SIZE` | 320 | Per-frame detector size (640 is about 4x slower) |
| `FACESWAP_SWAPPER_PATH` | `models/inswapper_128.onnx` | Swapper model path |
| `FACESWAP_RESTORER_PATH` | `models/GFPGANv1.4.onnx` | Restorer model path |

## API
Base path `/api/v1`. Send `X-API-Key` when auth is enabled.

| Method | Path | Purpose |
|---|---|---|
| POST | `/swap` | Create a job (returns 202 + job) |
| GET | `/jobs` | List jobs |
| GET | `/jobs/{id}` | Status, progress, queue position |
| GET | `/jobs/{id}/result` | Download output (`.jpg` / `.mp4`) |
| POST | `/jobs/{id}/cancel` | Cancel a queued/running job |
| DELETE | `/jobs/{id}` | Delete job files |
| GET | `/capabilities` | Limits, formats, restorer availability |
| GET | `/diagnostics` | Environment checks |
| GET | `/health` | Liveness (no auth) |

`/swap` is `multipart/form-data`:

| Field | Default | Notes |
|---|---|---|
| `source_file` | required | Image with the face to use |
| `target_file` | required | Image or video (mp4, mov, avi, mkv, webm) |
| `color_blend` | 0.55 | 0–1; lower keeps more source identity |
| `jaw_taper` | 0.65 | 0–1; softens jaw/chin blending |
| `use_restorer` | true | GFPGAN enhancement |
| `swap_all_faces` | false | Swap every face, not just the main one |
| `max_fps` | 12 | 5–60; video frame rate cap |
| `max_height` | 720 | Downscale taller videos (0 = keep original) |

```bash
curl -H "X-API-Key: $KEY" \
  -F source_file=@face.jpg -F target_file=@clip.mp4 \
  http://localhost:8000/api/v1/swap
# then poll /api/v1/jobs/<id> and download /api/v1/jobs/<id>/result
```
Jobs run one at a time. Video speed on small CPUs depends mostly on `max_fps`, `max_height`, `FACESWAP_DET_SIZE` and `FACESWAP_THREADS`.

## Project layout
```
app.py            FastAPI app: routes, auth, job queue
engine.py         Swap engine (detection, swapping, blending, restoring, video pipeline)
static/index.html Web UI
facepic.py        Standalone single-image script (source.jpg + target.jpg -> swapped_test.jpg)
bk_facepic.py     Older backup of the script
laravel/          Blade view + proxy controller
models/           ONNX models (git-ignored)
workspace/        Job files at runtime (git-ignored)
```

## Laravel integration
Copy the files from `laravel/` into your app:
- `resources/views/tools/faceswap.blade.php`: Blade copy of `static/index.html` (regenerate when the HTML changes)
- `app/Http/Controllers/FaceSwapProxyController.php`: proxy that injects the API key server-side

```php
// routes/web.php
Route::view('/tools/faceswap', 'tools.faceswap', ['apiBase' => '/tools/faceswap-api']);
Route::any('/tools/faceswap-api/api/v1/{path}', [FaceSwapProxyController::class, 'forward'])->where('path', '.*');

// config/services.php
'faceswap' => ['url' => env('FACESWAP_URL'), 'key' => env('FACESWAP_API_KEY')],
```
Raise PHP/nginx upload limits (`upload_max_filesize`, `post_max_size`, `client_max_body_size`) to fit videos.

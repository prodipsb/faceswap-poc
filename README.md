# FaceSwap Studio

Face swap API + web UI for images and videos (InsightFace `inswapper_128` + optional GFPGAN enhancer, CPU).

## Run
```bash
pip install -r requirements.txt          # ffmpeg must be on PATH
# put inswapper_128.onnx (and optionally GFPGANv1.4.onnx) in ./models
cp .env.example .env && export $(grep -v '^#' .env | xargs)
uvicorn app:app --host 0.0.0.0 --port 8000
```
UI: `/` · Swagger docs: `/docs`

## API (`/api/v1`, header `X-API-Key` when `FACESWAP_API_KEY` is set)
| Method | Path | Purpose |
|---|---|---|
| POST | `/swap` | multipart: `source_file`, `target_file`, `color_blend`, `jaw_taper`, `use_restorer`, `swap_all_faces`, `max_fps` → 202 + job |
| GET | `/jobs/{id}` | status, progress, queue position |
| GET | `/jobs/{id}/result` | download output (jpg / mp4) |
| POST | `/jobs/{id}/cancel` | cancel queued/running job |
| DELETE | `/jobs/{id}` | delete files |
| GET | `/jobs`, `/capabilities`, `/health` | listing, limits, liveness |

```bash
curl -H "X-API-Key: $KEY" -F source_file=@face.jpg -F target_file=@clip.mp4 http://localhost:8000/api/v1/swap
```
Jobs run one at a time; finished jobs are purged after `FACESWAP_JOB_TTL_MIN`.

## Laravel
Files in `laravel/` (copy into your app):
- `resources/views/tools/faceswap.blade.php` — Blade copy of `static/index.html` (regenerate it when the HTML changes).
- `app/Http/Controllers/FaceSwapProxyController.php` — proxy that keeps the API key server-side.

```php
// routes/web.php
Route::view('/tools/faceswap', 'tools.faceswap', ['apiBase' => '/tools/faceswap-api']);
Route::any('/tools/faceswap-api/api/v1/{path}', [FaceSwapProxyController::class, 'forward'])->where('path', '.*');
// config/services.php
'faceswap' => ['url' => env('FACESWAP_URL'), 'key' => env('FACESWAP_API_KEY')],
```
Raise PHP/nginx upload limits (`upload_max_filesize`, `post_max_size`, `client_max_body_size`) to fit videos.
Use responsibly: only swap faces with the subject's consent.

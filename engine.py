import os
import subprocess
import tempfile
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np
import insightface
from insightface.app import FaceAnalysis
from insightface.utils import face_align

# Match thread pools to the real core count (oversubscribing a 2-core box makes it slower).
N_THREADS = int(os.environ.get("FACESWAP_THREADS", os.cpu_count() or 2))
DET_SIZE = int(os.environ.get("FACESWAP_DET_SIZE", 320))  # per-frame detector size; 640 is ~4x slower
os.environ.setdefault("OMP_NUM_THREADS", str(N_THREADS))
os.environ.setdefault("OPENBLAS_NUM_THREADS", str(N_THREADS))


class FaceSwapEngine:
    def __init__(
        self,
        swapper_path: str = os.environ.get("FACESWAP_SWAPPER_PATH", "models/inswapper_128.onnx"),
        restorer_path: str = os.environ.get("FACESWAP_RESTORER_PATH", "models/GFPGANv1.4.onnx"),
    ):
        if not os.path.exists(swapper_path):
            raise FileNotFoundError(f"Swapper model not found: {swapper_path}")
        # Full pack (detection+recognition) only for the one-time source image.
        self.app = FaceAnalysis(name="buffalo_l", providers=["CPUExecutionProvider"])
        self.app.prepare(ctx_id=-1, det_size=(640, 640))
        # Per-frame target detection only needs boxes + 5 keypoints; skipping the
        # landmark/genderage/recognition models saves most of the analysis time.
        self.det_app = FaceAnalysis(
            name="buffalo_l",
            allowed_modules=["detection"],
            providers=["CPUExecutionProvider"],
        )
        self.det_app.prepare(ctx_id=-1, det_size=(DET_SIZE, DET_SIZE))

        self.swapper = insightface.model_zoo.get_model(
            swapper_path,
            providers=["CPUExecutionProvider"],
            download=False,
            download_zip=False,
        )

        self.restorer = None
        if os.path.exists(restorer_path):
            import onnxruntime as ort
            sess_opts = ort.SessionOptions()
            sess_opts.intra_op_num_threads = N_THREADS
            sess_opts.inter_op_num_threads = 1
            self.restorer = ort.InferenceSession(
                restorer_path,
                sess_options=sess_opts,
                providers=["CPUExecutionProvider"],
            )

    @staticmethod
    def _match_lab_region(swapped_crop: np.ndarray, target_crop: np.ndarray, mask: np.ndarray, strength: float) -> np.ndarray:
        if strength <= 0.0:
            return swapped_crop
        valid = mask > 0.25
        if np.count_nonzero(valid) < 50:
            return swapped_crop

        s_lab = cv2.cvtColor(swapped_crop, cv2.COLOR_BGR2LAB).astype(np.float32)
        t_lab = cv2.cvtColor(target_crop, cv2.COLOR_BGR2LAB).astype(np.float32)

        for c in range(3):
            s_vals = s_lab[:, :, c][valid]
            t_vals = t_lab[:, :, c][valid]
            s_mean, s_std = s_vals.mean(), s_vals.std()
            t_mean, t_std = t_vals.mean(), t_vals.std()
            if s_std > 1e-5:
                adjusted = (s_lab[:, :, c] - s_mean) * (t_std / s_std) + t_mean
                adjusted = np.clip(adjusted, 0, 255)
                blend_w = strength * np.clip(mask, 0.0, 1.0)
                s_lab[:, :, c] = (1.0 - blend_w) * s_lab[:, :, c] + blend_w * adjusted

        return cv2.cvtColor(np.clip(s_lab, 0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR)

    @staticmethod
    def _build_soft_mask(h: int, w: int, jaw_taper: float = 0.65) -> np.ndarray:
        mask = np.zeros((h, w), dtype=np.float32)
        cv2.ellipse(mask, (int(w * 0.5), int(h * 0.52)), (int(w * 0.36), int(h * 0.40)), 0, 0, 360, 1.0, -1)

        y_grid = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
        bottom_fade = np.ones((h, 1), dtype=np.float32)
        lower = y_grid > 0.55
        bottom_fade[lower] = np.clip(1.0 - jaw_taper * ((y_grid[lower] - 0.55) / 0.45), 0.15, 1.0)
        mask = mask * bottom_fade

        ksize = max(15, (min(h, w) // 6) | 1)
        mask = cv2.GaussianBlur(mask, (ksize, ksize), sigmaX=ksize / 3.0)
        return np.clip(mask, 0.0, 1.0)

    def _restore_crop(self, crop_128: np.ndarray) -> np.ndarray:
        if self.restorer is None:
            return crop_128
        in_shape = self.restorer.get_inputs()[0].shape
        in_h = in_shape[2] if isinstance(in_shape[2], int) else 512
        in_w = in_shape[3] if isinstance(in_shape[3], int) else 512

        inp = cv2.resize(crop_128, (in_w, in_h), interpolation=cv2.INTER_CUBIC)
        inp = cv2.cvtColor(inp, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        inp = (inp - 0.5) / 0.5
        inp = np.transpose(inp, (2, 0, 1))[None, ...].astype(np.float32)

        out = self.restorer.run(None, {self.restorer.get_inputs()[0].name: inp})[0][0]
        out = np.transpose(out, (1, 2, 0))
        out = np.clip((out * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
        return cv2.resize(cv2.cvtColor(out, cv2.COLOR_RGB2BGR), (128, 128), interpolation=cv2.INTER_LANCZOS4)

    def extract_source_face(self, source_path: str):
        img = cv2.imread(source_path)
        if img is None:
            raise ValueError("Invalid or unreadable source image.")
        faces = sorted(self.app.get(img), key=lambda x: x.bbox[2] - x.bbox[0], reverse=True)
        if not faces:
            raise ValueError("No face detected in source image.")
        return faces[0]

    def swap_frame(
        self,
        frame: np.ndarray,
        source_face,
        color_blend: float = 0.55,
        jaw_taper: float = 0.65,
        use_restorer: bool = True,
        swap_all_faces: bool = False,
    ) -> np.ndarray:
        target_faces = self.det_app.get(frame)
        if not target_faces:
            return frame

        if not swap_all_faces:
            target_faces = [sorted(target_faces, key=lambda x: x.bbox[2] - x.bbox[0], reverse=True)[0]]

        h, w = frame.shape[:2]
        out_img = frame.copy()
        raw_mask = self._build_soft_mask(128, 128, jaw_taper)

        for t_face in target_faces:
            M = face_align.estimate_norm(t_face.kps, 128, mode="arcface")
            swapped_128 = self.swapper.get(out_img, t_face, source_face, paste_back=False)
            if isinstance(swapped_128, tuple):
                swapped_128 = swapped_128[0]

            if use_restorer and self.restorer is not None:
                swapped_128 = self._restore_crop(swapped_128)

            IM = cv2.invertAffineTransform(M)
            # Work only on the face ROI instead of the whole frame.
            corners = np.array([[0, 0, 1], [128, 0, 1], [0, 128, 1], [128, 128, 1]], dtype=np.float32) @ IM.T
            x0 = max(0, int(np.floor(corners[:, 0].min())) - 2)
            y0 = max(0, int(np.floor(corners[:, 1].min())) - 2)
            x1 = min(w, int(np.ceil(corners[:, 0].max())) + 2)
            y1 = min(h, int(np.ceil(corners[:, 1].max())) + 2)
            if x1 <= x0 or y1 <= y0:
                continue
            rw, rh = x1 - x0, y1 - y0
            IM_roi = IM.copy()
            IM_roi[0, 2] -= x0
            IM_roi[1, 2] -= y0

            roi = out_img[y0:y1, x0:x1]
            warped_swap = cv2.warpAffine(swapped_128, IM_roi, (rw, rh), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            warped_mask = cv2.warpAffine(raw_mask, IM_roi, (rw, rh), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0.0)
            warped_mask = np.clip(warped_mask, 0.0, 1.0)

            colored_swap = self._match_lab_region(warped_swap, roi, warped_mask, color_blend)
            alpha = warped_mask[..., None]
            out_img[y0:y1, x0:x1] = np.clip(alpha * colored_swap.astype(np.float32) + (1.0 - alpha) * roi.astype(np.float32), 0, 255).astype(np.uint8)

        return out_img

    def process_image(self, source_path: str, target_path: str, output_path: str, **kwargs) -> None:
        source_face = self.extract_source_face(source_path)
        target_img = cv2.imread(target_path)
        if target_img is None:
            raise ValueError("Invalid or unreadable target image.")
        result = self.swap_frame(target_img, source_face, **kwargs)
        cv2.imwrite(output_path, result)

    def process_video(
        self,
        source_path: str,
        target_video_path: str,
        output_video_path: str,
        progress_cb: Optional[Callable[[int, str], None]] = None,
        max_fps: int = 24,
        should_cancel: Optional[Callable[[], bool]] = None,
        max_seconds: int = 0,
        max_height: int = 720,
        start_sec: float = 0.0,
        duration_sec: float = 0.0,
        **kwargs,
    ) -> None:
        source_face = self.extract_source_face(source_path)

        cap = cv2.VideoCapture(target_video_path)
        if not cap.isOpened():
            raise ValueError("Could not open target video.")

        orig_fps = cap.get(cv2.CAP_PROP_FPS)
        if not orig_fps or orig_fps <= 1.0 or orig_fps > 120.0:
            orig_fps = 24.0

        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

        # Optional clip range: only [start_sec, start_sec + duration_sec] is processed.
        start_sec = max(0.0, float(start_sec or 0.0))
        full_sec = total_frames / orig_fps if total_frames else 0.0
        if full_sec and start_sec >= full_sec:
            cap.release()
            raise ValueError("Clip start is beyond the end of the video.")
        clip_sec = float(duration_sec or 0.0)
        if full_sec:
            clip_sec = min(clip_sec, full_sec - start_sec) if clip_sec > 0 else full_sec - start_sec
        if max_seconds and (clip_sec > max_seconds or (clip_sec == 0 and not full_sec)):
            cap.release()
            raise ValueError(f"Selected clip is too long (limit {max_seconds}s). Choose a shorter range.")
        clipped = start_sec > 0 or clip_sec > 0
        clip_frames = int(clip_sec * orig_fps) if clip_sec > 0 else total_frames
        if start_sec > 0:
            cap.set(cv2.CAP_PROP_POS_MSEC, start_sec * 1000.0)

        # Downscale large videos: less data to decode, detect, blend and encode.
        scale = 1.0
        if max_height and height > max_height:
            scale = max_height / height
            width = int(round(width * scale / 2)) * 2   # even dims for yuv420p
            height = int(round(max_height / 2)) * 2

        step = max(1, int(round(orig_fps / max_fps))) if orig_fps > max_fps else 1
        out_fps = orig_fps / step

        cmd = [
            "ffmpeg", "-y",
            "-f", "rawvideo",
            "-vcodec", "rawvideo",
            "-s", f"{width}x{height}",
            "-pix_fmt", "bgr24",
            "-r", f"{out_fps:.6f}",
            "-i", "pipe:0",
            *(["-ss", f"{start_sec:.3f}", "-t", f"{clip_sec:.3f}"] if clipped and clip_sec > 0 else
              (["-ss", f"{start_sec:.3f}"] if start_sec > 0 else [])),
            "-i", target_video_path,
            "-map", "0:v:0",
            "-map", "1:a?",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-shortest",
            "-threads", str(N_THREADS),
            output_video_path,
        ]

        err_log = tempfile.TemporaryFile()
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=err_log,  # file, not PIPE: avoids deadlock when ffmpeg is chatty
        )

        frame_idx = 0
        cancelled = False
        try:
            while True:
                if should_cancel and should_cancel():
                    cancelled = True
                    break
                if clip_frames and frame_idx >= clip_frames:
                    break
                ret, frame = cap.read()
                if not ret:
                    break

                if frame_idx % step == 0:
                    if scale != 1.0:
                        frame = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
                    swapped = self.swap_frame(frame, source_face, **kwargs)
                    if swapped.shape[1] != width or swapped.shape[0] != height:
                        swapped = cv2.resize(swapped, (width, height))
                    proc.stdin.write(swapped.tobytes())

                    if progress_cb and clip_frames > 0:
                        pct = min(98, int(((frame_idx + 1) / clip_frames) * 98))
                        progress_cb(pct, f"Processing frame {frame_idx + 1}/{clip_frames}...")

                frame_idx += 1
        except BrokenPipeError:
            pass  # ffmpeg died; its log is reported below
        finally:
            cap.release()
            try:
                if proc.stdin:
                    proc.stdin.close()
            except BrokenPipeError:
                pass
            proc.wait()

        if cancelled:
            err_log.close()
            if os.path.exists(output_video_path):
                os.remove(output_video_path)
            raise InterruptedError("Cancelled by user.")

        if proc.returncode != 0:
            err_log.seek(0)
            tail = err_log.read().decode("utf-8", errors="ignore")[-400:]
            err_log.close()
            raise RuntimeError(f"FFmpeg failed: {tail}")
        err_log.close()

        if progress_cb:
            progress_cb(100, "Completed")

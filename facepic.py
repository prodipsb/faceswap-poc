import os
import time
import cv2
import numpy as np
import insightface
from insightface.app import FaceAnalysis
from insightface.utils import face_align

os.environ["OMP_NUM_THREADS"] = "4"
os.environ["OPENBLAS_NUM_THREADS"] = "4"

SOURCE_PATH = "source.jpg"
TARGET_PATH = "target.jpg"
OUTPUT_PATH = "swapped_test.jpg"
SWAPPER_MODEL_PATH = "models/inswapper_128.onnx"
RESTORER_MODEL_PATH = "models/GFPGANv1.4.onnx"  # Optional local ONNX restorer

DET_SIZE = (640, 640)
COLOR_BLEND = 0.55       # Lower (0.3-0.5) preserves more source identity; higher matches target tone
JAW_TAPER = 0.65         # Softens lower jaw/chin edge blending (0.0 to 1.0)


def match_lab_region(swapped_crop: np.ndarray, target_crop: np.ndarray, mask: np.ndarray, strength: float) -> np.ndarray:
    """Match LAB color mean/std inside the masked face region to reduce color cast."""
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


def build_soft_face_mask(h: int, w: int, jaw_taper: float) -> np.ndarray:
    """Create a smooth elliptical mask that feathers cleanly around cheeks, forehead, and chin."""
    mask = np.zeros((h, w), dtype=np.float32)
    cx, cy = w * 0.5, h * 0.52
    rx, ry = w * 0.36, h * 0.40
    cv2.ellipse(mask, (int(cx), int(cy)), (int(rx), int(ry)), 0, 0, 360, 1.0, -1)

    # Gently taper bottom half so the chin/jawline blends naturally into the neck
    y_grid = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    bottom_fade = np.ones((h, 1), dtype=np.float32)
    lower_half = y_grid > 0.55
    bottom_fade[lower_half] = np.clip(
        1.0 - jaw_taper * ((y_grid[lower_half] - 0.55) / 0.45),
        0.15,
        1.0,
    )
    mask = mask * bottom_fade

    ksize = max(15, (min(h, w) // 6) | 1)
    mask = cv2.GaussianBlur(mask, (ksize, ksize), sigmaX=ksize / 3.0)
    return np.clip(mask, 0.0, 1.0)


def swap_single_face_clean(
    target_img: np.ndarray,
    target_face,
    source_face,
    swapper,
    restorer=None,
) -> np.ndarray:
    """Swap one face using affine alignment and a single feathered paste-back."""
    h, w = target_img.shape[:2]

    # Align target face to 128x128 template used by inswapper_128
    aimg, M = face_align.norm_crop2(target_img, target_face.kps, 128, mode="arcface")

    # Run swapper on aligned 128x128 patch (paste_back=False so we control blending once)
    swapped_128 = swapper.get(target_img, target_face, source_face, paste_back=False)
    if isinstance(swapped_128, tuple):
        swapped_128 = swapped_128[0]

    # Optional ONNX face restorer (e.g., GFPGAN) on the swapped crop
    if restorer is not None and hasattr(restorer, "input_shape"):
        in_h, in_w = restorer.input_shape[2], restorer.input_shape[3]
        inp = cv2.resize(swapped_128, (in_w, in_h), interpolation=cv2.INTER_CUBIC)
        inp = cv2.cvtColor(inp, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        inp = (inp - 0.5) / 0.5
        inp = np.transpose(inp, (2, 0, 1))[None, ...].astype(np.float32)
        out = restorer.run(None, {restorer.get_inputs()[0].name: inp})[0][0]
        out = np.transpose(out, (1, 2, 0))
        out = np.clip((out * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
        swapped_128 = cv2.resize(cv2.cvtColor(out, cv2.COLOR_RGB2BGR), (128, 128), interpolation=cv2.INTER_LANCZOS4)

    # Invert affine matrix M (which maps target_img -> 128x128) to warp back to target_img
    IM = cv2.invertAffineTransform(M)
    warped_swap = cv2.warpAffine(swapped_128, IM, (w, h), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE)

    raw_mask_128 = build_soft_face_mask(128, 128, JAW_TAPER)
    warped_mask = cv2.warpAffine(raw_mask_128, IM, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0.0)
    warped_mask = np.clip(warped_mask, 0.0, 1.0)

    colored_swap = match_lab_region(warped_swap, target_img, warped_mask, COLOR_BLEND)

    alpha = warped_mask[..., None]
    result = alpha * colored_swap.astype(np.float32) + (1.0 - alpha) * target_img.astype(np.float32)
    return np.clip(result, 0, 255).astype(np.uint8)


def main() -> None:
    source_img = cv2.imread(SOURCE_PATH)
    target_img = cv2.imread(TARGET_PATH)
    if source_img is None or target_img is None:
        raise FileNotFoundError("Could not read source.jpg or target.jpg")

    app = FaceAnalysis(name="buffalo_l", providers=["CPUExecutionProvider"])
    app.prepare(ctx_id=-1, det_size=DET_SIZE)

    swapper = insightface.model_zoo.get_model(
        SWAPPER_MODEL_PATH,
        providers=["CPUExecutionProvider"],
        download=False,
        download_zip=False,
    )

    restorer = None
    if os.path.exists(RESTORER_MODEL_PATH):
        import onnxruntime as ort
        restorer = ort.InferenceSession(RESTORER_MODEL_PATH, providers=["CPUExecutionProvider"])

    source_faces = sorted(app.get(source_img), key=lambda x: x.bbox[2] - x.bbox[0], reverse=True)
    target_faces = app.get(target_img)
    if not source_faces or not target_faces:
        raise RuntimeError("No face detected in source or target image")

    t0 = time.perf_counter()
    out_img = target_img.copy()
    for t_face in target_faces:
        out_img = swap_single_face_clean(out_img, t_face, source_faces[0], swapper, restorer)
    elapsed = time.perf_counter() - t0

    cv2.imwrite(OUTPUT_PATH, out_img)
    print(f"Done in {elapsed:.2f}s (restorer={'enabled' if restorer else 'none'}) -> {OUTPUT_PATH}")


if __name__ == "__main__":
    main()

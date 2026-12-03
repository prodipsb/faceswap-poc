import os
import time
import cv2
import onnxruntime as ort
import insightface
from insightface.app import FaceAnalysis

# Cap thread pools to leave headroom for UAT services
os.environ["OMP_NUM_THREADS"] = "4"
os.environ["OPENBLAS_NUM_THREADS"] = "4"

sess_opts = ort.SessionOptions()
sess_opts.intra_op_num_threads = 4
sess_opts.inter_op_num_threads = 1

# ctx_id=-1 forces CPU execution in InsightFace
app = FaceAnalysis(name="buffalo_l", providers=["CPUExecutionProvider"])
app.prepare(ctx_id=-1, det_size=(320, 320))  # 320x320 is faster on CPU than 640x640

# Place inswapper_128.onnx in ~/.insightface/models/ or pass its local path
swapper = insightface.model_zoo.get_model(
    "models/inswapper_128.onnx",
    providers=["CPUExecutionProvider"],
    download=False,
    download_zip=False,
)

source_img = cv2.imread("source.jpg")
target_img = cv2.imread("target.jpg")

source_faces = sorted(app.get(source_img), key=lambda x: x.bbox[2] - x.bbox[0], reverse=True)
target_faces = app.get(target_img)

if not source_faces or not target_faces:
    raise RuntimeError("Could not detect a face in source.jpg or target.jpg")

t0 = time.perf_counter()
out_img = swapper.get(target_img, target_faces[0], source_faces[0], paste_back=True)
elapsed = time.perf_counter() - t0

cv2.imwrite("swapped_test.jpg", out_img)
print(f"Single-frame swap completed in {elapsed:.2f}s")

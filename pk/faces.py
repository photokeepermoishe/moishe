"""Face detection (YuNet) and matching (SFace) through OpenCV. Runs fully offline on this computer."""
import threading
from dataclasses import dataclass
import numpy as np
import cv2
from .paths import resource

DET_FILE = "models/face_detection_yunet_2023mar.onnx"
REC_FILE = "models/face_recognition_sface_2021dec.onnx"
MIN_MODEL_BYTES = 100_000  # guards against an empty or error-page download


@dataclass
class Face:
    x: float
    y: float
    w: float
    h: float
    score: float
    raw: np.ndarray | None = None  # detector row used for alignment


# Cosine-similarity thresholds differ per model family. match = same person, sure = no review needed, join = joining an unnamed group.
PROFILES = {
    "insightface": dict(match=0.40, sure=0.52, join=0.50),
    "opencv": dict(match=0.363, sure=0.50, join=0.45),
}
INSIGHT_DIR = "models/insightface/buffalo_l"
INSIGHT_FILES = ("det_10g.onnx", "w600k_r50.onnx")


def insight_present():
    d = resource(INSIGHT_DIR)
    return all((d / f).exists() and (d / f).stat().st_size > MIN_MODEL_BYTES for f in INSIGHT_FILES)


def models_present():
    return all(resource(f).exists() and resource(f).stat().st_size > MIN_MODEL_BYTES for f in (DET_FILE, REC_FILE))


class FaceEngine:
    """OpenCV fallback: YuNet detection and SFace matching. Detection and embedding calls are serialised."""
    name = "opencv"

    def __init__(self, det_path=None, rec_path=None, score_threshold=0.7):
        det_path = det_path or str(resource(DET_FILE))
        rec_path = rec_path or str(resource(REC_FILE))
        self.det = cv2.FaceDetectorYN.create(det_path, "", (320, 320), score_threshold, 0.3, 5000)
        self.rec = cv2.FaceRecognizerSF.create(rec_path, "")
        self.lock = threading.Lock()

    def detect(self, bgr):
        h, w = bgr.shape[:2]
        with self.lock:
            self.det.setInputSize((w, h))
            _, rows = self.det.detect(bgr)
        out = []
        for r in (rows if rows is not None else []):
            out.append(Face(float(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[14]), r))
        return out

    def embed(self, bgr, face):
        with self.lock:
            aligned = self.rec.alignCrop(bgr, face.raw)
            f = self.rec.feature(aligned).flatten().astype(np.float32)
        n = np.linalg.norm(f)
        return f / n if n else f


class InsightEngine:
    """InsightFace: SCRFD detection plus ArcFace (buffalo_l) matching through ONNX Runtime. Fully offline once the models are in place.
    NOTE: the pretrained InsightFace models are licensed for non-commercial research use."""
    name = "insightface"

    def __init__(self, model_dir=None, det_size=(960, 960), det_thresh=0.5):
        import onnxruntime as ort
        from insightface.app import FaceAnalysis
        model_dir = str(model_dir or resource(INSIGHT_DIR))
        avail = ort.get_available_providers()
        prov = [p for p in ("CUDAExecutionProvider", "DmlExecutionProvider") if p in avail] + ["CPUExecutionProvider"]
        self.app = FaceAnalysis(name=model_dir, allowed_modules=["detection", "recognition"], providers=prov)
        self.app.prepare(ctx_id=0 if len(prov) > 1 else -1, det_thresh=det_thresh, det_size=det_size)
        self.providers = prov
        self.det_size, self.det_thresh = det_size, det_thresh
        self.lock = threading.Lock()

    QUALITY = {"fast": ((640, 640), 1280), "balanced": ((960, 960), 1600), "best": ((1280, 1280), 2400)}
    load_side = 1600

    def set_quality(self, level):
        """Scan detail: bigger detection size finds smaller faces but is slower. Returns True if the setting changed."""
        det, side = self.QUALITY.get(level, self.QUALITY["balanced"])
        if det == self.det_size:
            return False
        with self.lock:
            self.app.prepare(ctx_id=0 if len(self.providers) > 1 else -1, det_thresh=self.det_thresh, det_size=det)
        self.det_size, self.load_side = det, side
        return True

    def detect(self, bgr):
        with self.lock:
            found = self.app.get(bgr)
        out = []
        for f in found:
            x1, y1, x2, y2 = [float(v) for v in f.bbox]
            out.append(Face(x1, y1, x2 - x1, y2 - y1, float(f.det_score), f))
        return out

    def embed(self, bgr, face):
        e = np.asarray(face.raw.normed_embedding, dtype=np.float32)
        n = np.linalg.norm(e)
        return e / n if n else e


def load_engine():
    """Best available engine and a plain-language note for the UI. Returns (engine or None, note)."""
    problems = []
    if insight_present():
        try:
            return InsightEngine(), "InsightFace (ArcFace) is ready."
        except Exception as e:
            problems.append(f"InsightFace could not start ({type(e).__name__}: {e}).")
    if models_present():
        try:
            e = FaceEngine()
            e.name = "opencv"
            return e, "Using the OpenCV fallback face models. " + " ".join(problems)
        except Exception as e:
            problems.append(f"OpenCV face models could not start ({e}).")
    return None, " ".join(problems) or "No face models found. Run tools/fetch_models.py before building the app."


def face_quality(bgr, face):
    """0..1 guess of how identifiable a face is: size, detector confidence and local sharpness."""
    x, y, w, h = [int(max(0, v)) for v in (face.x, face.y, face.w, face.h)]
    crop = bgr[y:y + int(face.h), x:x + int(face.w)]
    if crop.size == 0:
        return 0.0
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, (96, 96))
    sharp = min(1.0, cv2.Laplacian(g, cv2.CV_64F).var() / 150.0)
    size = min(1.0, face.w / 110.0)
    return float(max(0.0, min(1.0, 0.35 * face.score + 0.4 * size + 0.25 * sharp)))


def emb_to_blob(e):
    return np.asarray(e, dtype=np.float32).tobytes()


def blob_to_emb(b):
    return np.frombuffer(b, dtype=np.float32)

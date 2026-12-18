"""The InsightFace wrapper, checked against a stand-in for the library (the real models are not in this test environment)."""
import sys, types
import numpy as np


def install_fake(monkeypatch, raises=False):
    class F:  # shape of insightface's Face object
        def __init__(self, b, s, e):
            self.bbox, self.det_score, self.normed_embedding = np.array(b, dtype=np.float32), s, e

    class FA:
        def __init__(self, name=None, allowed_modules=None, providers=None, **k):
            if raises:
                raise RuntimeError("boom")
            self.args = (name, allowed_modules, providers)

        def prepare(self, ctx_id=0, det_thresh=0.5, det_size=None):
            self.ctx = ctx_id

        def get(self, img):
            e = np.ones(512, dtype=np.float32) * 3
            return [F([10, 20, 110, 140], 0.93, e)]
    app = types.ModuleType("insightface.app"); app.FaceAnalysis = FA
    pkg = types.ModuleType("insightface"); pkg.app = app
    monkeypatch.setitem(sys.modules, "insightface", pkg); monkeypatch.setitem(sys.modules, "insightface.app", app)


def test_insight_engine_maps_faces(monkeypatch, tmp_path):
    install_fake(monkeypatch)
    from pk import faces
    e = faces.InsightEngine(model_dir=str(tmp_path))
    out = e.detect(np.zeros((300, 300, 3), np.uint8))
    assert len(out) == 1 and (out[0].x, out[0].y, out[0].w, out[0].h) == (10, 20, 100, 120) and abs(out[0].score - 0.93) < 1e-6
    v = e.embed(None, out[0])
    assert v.shape == (512,) and abs(np.linalg.norm(v) - 1) < 1e-5
    assert e.name == "insightface" and e.app.args[1] == ["detection", "recognition"]


def test_load_engine_falls_back_and_explains(monkeypatch, tmp_path):
    from pk import faces
    monkeypatch.setattr(faces, "insight_present", lambda: True)
    monkeypatch.setattr(faces, "models_present", lambda: False)
    install_fake(monkeypatch, raises=True)
    eng, note = faces.load_engine()
    assert eng is None and "InsightFace could not start" in note
    monkeypatch.setattr(faces, "insight_present", lambda: False)
    eng, note = faces.load_engine()
    assert eng is None and "fetch_models" in note


def test_thresholds_follow_engine(db):
    from pk import people
    assert people.thresholds(db)["match"] == 0.363
    db.set("engine", "insightface")
    assert people.thresholds(db)["match"] == 0.40

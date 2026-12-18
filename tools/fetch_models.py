"""Download the face models once, on a computer with internet, BEFORE building the exe.
The finished app never needs the internet.

    python tools/fetch_models.py            # InsightFace buffalo_l (recommended)
    python tools/fetch_models.py --opencv   # also the small OpenCV fallback models

LICENSE NOTE: InsightFace's pretrained models are offered for non-commercial research use only.
Fine for your own personal library. Do not sell or distribute an app that includes them without
checking the current terms at https://github.com/deepinsight/insightface and getting permission.
"""
import argparse, os, sys, tempfile, urllib.request, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSIGHT_URL = "https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip"
WANT = ("det_10g.onnx", "w600k_r50.onnx")  # detector and recogniser; the other files in the pack are not used
OPENCV = {
    "face_detection_yunet_2023mar.onnx": "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
    "face_recognition_sface_2021dec.onnx": "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx",
}


def get(url, dest):
    print("Downloading", url)
    req = urllib.request.Request(url, headers={"User-Agent": "PhotoKeeper-setup"})
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
            got += len(b)
            if total:
                print(f"\r  {got / 1e6:.0f}/{total / 1e6:.0f} MB", end="")
    print()


def check(path):
    import onnxruntime as ort
    s = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    print("  OK:", path.name, [i.shape for i in s.get_inputs()])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--opencv", action="store_true")
    a = ap.parse_args()
    out = ROOT / "models" / "insightface" / "buffalo_l"
    out.mkdir(parents=True, exist_ok=True)
    if not all((out / w).exists() and (out / w).stat().st_size > 100_000 for w in WANT):
        with tempfile.TemporaryDirectory() as t:
            z = Path(t) / "buffalo_l.zip"
            get(INSIGHT_URL, z)
            with zipfile.ZipFile(z) as zf:
                names = {Path(n).name: n for n in zf.namelist()}
                for w in WANT:
                    if w not in names:
                        sys.exit(f"{w} not found in the downloaded pack")
                    with zf.open(names[w]) as src, open(out / w, "wb") as dst:  # fixed names only: no path from the zip is used
                        dst.write(src.read())
    for w in WANT:
        check(out / w)
    if a.opencv:
        d = ROOT / "models"
        for name, url in OPENCV.items():
            if not (d / name).exists() or (d / name).stat().st_size < 100_000:
                get(url, d / name)
    print("Models ready in", ROOT / "models")


if __name__ == "__main__":
    main()

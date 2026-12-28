"""Measure scan speed and screen loading on N copies of generated phone-size photos.
Usage:  python tools/benchmark.py [--photos 500] [--engine real|fake]
Uses a temporary data folder (never your real catalog) and generated pictures (never your photos)."""
import argparse, os, sys, tempfile, time, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np, cv2


def make_photos(folder, n, w=3000, h=4000, fake=False):
    rng = np.random.default_rng(1)
    base = []
    for k in range(6):  # a few different scenes; copies are re-saved with tiny noise so files differ
        im = cv2.GaussianBlur((rng.random((h // 8, w // 8, 3)) * 255).astype(np.uint8), (0, 0), 3)
        im = cv2.resize(im, (w, h), interpolation=cv2.INTER_CUBIC)
        for j in range(2 + k % 3):  # face-like skin-tone ovals
            cx, cy = int(rng.integers(500, w - 500)), int(rng.integers(600, h - 600))
            if fake:  # the test stand-in engine recognises red-orange squares; the green value is 'who'
                cv2.rectangle(im, (cx - 100, cy - 100), (cx + 100, cy + 100), (30, 20 + 30 * int(rng.integers(0, 8)), 230), -1); continue
            cv2.ellipse(im, (cx, cy), (180, 240), 0, 0, 360, (150, 170, 220), -1)
            cv2.circle(im, (cx - 60, cy - 40), 18, (40, 40, 40), -1); cv2.circle(im, (cx + 60, cy - 40), 18, (40, 40, 40), -1)
            cv2.ellipse(im, (cx, cy + 70), (60, 25), 0, 0, 180, (60, 60, 160), 6)
        base.append(im)
    os.makedirs(folder, exist_ok=True)
    for i in range(n):
        im = base[i % len(base)].copy()
        im = cv2.add(im, rng.integers(0, 6, im.shape, dtype=np.uint8))
        cv2.imwrite(os.path.join(folder, f"IMG_{i:04d}.jpg"), im, [cv2.IMWRITE_JPEG_QUALITY, 90])


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--photos", type=int, default=500); ap.add_argument("--engine", default="real")
    ap.add_argument("--profile", action="store_true"); ap.add_argument("--workers", type=int, default=4); a = ap.parse_args()
    home = tempfile.mkdtemp(); os.environ["PHOTOKEEPER_HOME"] = home; os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from pk import db as dbm, scan, review, people, faces
    from pk.paths import data_dir
    lib = os.path.join(home, "photos")
    t = time.time(); make_photos(lib, a.photos, fake=(a.engine == 'fake')); print(f"made {a.photos} photos in {time.time()-t:.1f}s")
    if a.engine == "fake":
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tests"))
        from conftest import FakeEngine; engine = FakeEngine()
    else:
        engine, note = faces.load_engine(); print("engine:", getattr(engine, "name", None), note)
    db = dbm.DB(data_dir() / "catalog.db")
    res = {"photos": a.photos, "engine": a.engine}
    sc = scan.Scanner(db, engine, workers=a.workers); res['workers'] = a.workers
    if a.profile:
        import cProfile, pstats
        ids = sc.register(lib)[:40]; pr = cProfile.Profile(); pr.enable()
        for i in ids: sc.analyze_one(i)
        pr.disable(); pstats.Stats(pr).sort_stats("cumulative").print_stats(14); return
    t = time.time(); sc.run([lib]); res["scan_s"] = round(time.time() - t, 1); res["scan_photos_per_s"] = round(a.photos / res["scan_s"], 2)
    t = time.time(); review.recompute(db); res["recompute_s"] = round(time.time() - t, 2)
    t = time.time(); review.auto_sort(db); res["auto_sort_s"] = round(time.time() - t, 2)
    t = time.time(); people.assign_pending(db); res["assign_pending_s"] = round(time.time() - t, 2)
    res["faces"] = db.one("SELECT COUNT(*) c FROM faces")["c"]; res["people"] = db.one("SELECT COUNT(*) c FROM people")["c"]
    t = time.time(); people.reevaluate(db); res["reevaluate_s"] = round(time.time() - t, 2)
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from pk.ui.main_window import MainWindow
    w = MainWindow(db, engine); w.show(); app.processEvents()
    for name in ("People", "Library", "Review", "Home"):
        t = time.time(); w.pages[name].refresh(); app.processEvents(); res[f"screen_{name}_s"] = round(time.time() - t, 2)
    pp = w.pages["People"]
    if pp.lst.count():
        it = pp.lst.item(0); t = time.time(); pp.opened(it); app.processEvents(); res["open_person_s"] = round(time.time() - t, 2)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()

"""Photo Keeper entry point."""
import os, sys


def selfcheck(out_path):
    """Build check: load the face engine inside the packaged program and run it on a test picture. Result goes to a file."""
    import traceback
    lines, ok = [], False
    try:
        import numpy as np
        from pk import faces
        engine, note = faces.load_engine()
        lines.append(f"engine: {getattr(engine, 'name', None)}")
        lines.append(f"note: {note}")
        if engine is None:
            raise RuntimeError("no face engine could start")
        img = np.random.default_rng(1).integers(0, 255, (480, 640, 3), dtype=np.uint8)
        found = engine.detect(img)
        lines.append(f"detect on test picture ran, faces found: {len(found)}")
        ok = True
    except Exception:
        lines.append(traceback.format_exc())
    lines.append("SELFCHECK " + ("OK" if ok else "FAILED"))
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return 0 if ok else 1


def main():
    if "--selfcheck" in sys.argv:
        return selfcheck(sys.argv[sys.argv.index("--selfcheck") + 1])
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt
    from pk.paths import data_dir
    from pk.db import DB
    from pk import faces
    from pk.ui.main_window import MainWindow, apply_theme
    from PySide6.QtGui import QIcon
    from pk.paths import resource
    app = QApplication(sys.argv)
    app.setApplicationName("Photo Keeper")
    app.setStyle("Fusion")
    apply_theme(app)
    app.setWindowIcon(QIcon(str(resource("assets/icon.png"))))
    if os.name == "nt":  # lets Windows show our icon on the taskbar instead of Python's
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PhotoKeeper.App")
        except Exception:
            pass
    db = DB(data_dir() / "catalog.db")
    from pk import gentle
    gentle.limit_threads(gentle.profile(db)["threads"])  # before the face model loads; keeps an older computer smooth
    engine, note = faces.load_engine()
    w = MainWindow(db, engine, note)
    w.show()
    if os.environ.get("PHOTOKEEPER_SMOKE"):  # used by build checks: open, then close by itself
        from PySide6.QtCore import QTimer
        QTimer.singleShot(3000, app.quit)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

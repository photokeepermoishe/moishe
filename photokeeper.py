"""Photo Keeper entry point."""
import os, sys


def main():
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt
    from pk.paths import data_dir
    from pk.db import DB
    from pk import faces
    from pk.ui.main_window import MainWindow, stylesheet
    app = QApplication(sys.argv)
    app.setApplicationName("Photo Keeper")
    app.setStyle("Fusion")
    app.setStyleSheet(stylesheet(app))
    db = DB(data_dir() / "catalog.db")
    engine, note = faces.load_engine()
    w = MainWindow(db, engine, note)
    w.show()
    if os.environ.get("PHOTOKEEPER_SMOKE"):  # used by build checks: open, then close by itself
        from PySide6.QtCore import QTimer
        QTimer.singleShot(3000, app.quit)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

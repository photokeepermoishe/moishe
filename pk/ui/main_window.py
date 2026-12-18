"""Main window: sidebar, pages, startup recovery."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette, QColor
from PySide6.QtWidgets import QMainWindow, QWidget, QHBoxLayout, QListWidget, QListWidgetItem, QStackedWidget, QLabel, QVBoxLayout, QApplication
from .. import export, review
from .common import confirm, info
from .pages_a import ImportPage, ReviewPage, PeoplePage, LibraryPage, VISIBLE
from .pages_b import ExportPage, PrivacyPage
from .board_editor import BoardsPage

NAMES = ["Import", "Review", "People", "Library", "Export", "Vision boards", "Privacy"]


def stylesheet(app):
    pal = app.palette()
    txt, base, win = pal.color(QPalette.WindowText), pal.color(QPalette.Base), pal.color(QPalette.Window)
    mix = lambda a, b, t: QColor(int(a.red() * t + b.red() * (1 - t)), int(a.green() * t + b.green() * (1 - t)), int(a.blue() * t + b.blue() * (1 - t))).name()
    muted = mix(txt, win, 0.68)
    dark = win.lightness() < 128
    acc = "#5ccfbf" if dark else "#0b6b60"
    acc_text = "#05201c" if dark else "#ffffff"
    return f"""
    #h1 {{ font-size: 22px; font-weight: 700; }}
    #muted {{ color: {muted}; }}
    #warn {{ color: {'#ffcf7a' if dark else '#8a4b00'}; }}
    #note {{ background: {'#3a2a0b' if dark else '#ffecc7'}; border-radius: 6px; }}
    #sidebar {{ background: {mix(txt, win, 0.06)}; border: none; font-size: 15px; padding: 6px; }}
    #sidebar::item {{ padding: 10px 14px; border-radius: 6px; }}
    #sidebar::item:selected {{ background: {acc}; color: {acc_text}; }}
    QPushButton {{ padding: 6px 12px; min-height: 22px; }}
    QPushButton#primary {{ background: {acc}; color: {acc_text}; border: 1px solid {acc}; border-radius: 5px; font-weight: 600; }}
    QPushButton#primary:disabled {{ background: {mix(txt, win, 0.15)}; color: {muted}; border-color: transparent; }}
    QPushButton:focus, QLineEdit:focus, QComboBox:focus, QListView:focus {{ border: 2px solid {acc}; }}
    QProgressBar {{ text-align: center; border: 1px solid {mix(txt, win, 0.3)}; border-radius: 4px; min-height: 18px; }}
    QProgressBar::chunk {{ background: {acc}; }}
    """


class MainWindow(QMainWindow):
    def __init__(self, db, engine, engine_note=""):
        super().__init__()
        self.db, self.engine, self.engine_note = db, engine, engine_note
        self.setWindowTitle("Photo Keeper")
        self.resize(1280, 820)
        self.check_engine()
        root = QWidget(); h = QHBoxLayout(root); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(0)
        self.side = QListWidget(); self.side.setObjectName("sidebar"); self.side.setFixedWidth(190); self.side.setAccessibleName("Sections")
        self.stack = QStackedWidget()
        self.pages = {"Import": ImportPage(self), "Review": ReviewPage(self), "People": PeoplePage(self), "Library": LibraryPage(self),
                      "Export": ExportPage(self), "Vision boards": BoardsPage(self), "Privacy": PrivacyPage(self)}
        for n in NAMES:
            self.side.addItem(QListWidgetItem(n)); w = QWidget(); l = QVBoxLayout(w); l.addWidget(self.pages[n]); self.stack.addWidget(w)
        self.dirty = set(NAMES)
        self.side.currentRowChanged.connect(self.on_page)
        h.addWidget(self.side); h.addWidget(self.stack, 1)
        self.setCentralWidget(root)
        self.statusBar().showMessage("Ready. Everything stays on this computer.")
        last = self.db.get("last_page", "Import")
        self.side.setCurrentRow(NAMES.index(last) if last in NAMES else 0)
        self.update_badges()
        ids = export.recover_interrupted(self.db)
        if ids:
            QApplication.instance().processEvents()
            info(self, "An export was interrupted", "The app closed in the middle of an export. Open Export to resume it or restore your files.")
            self.go("Export")

    def check_engine(self):
        """Embeddings from different face models cannot be mixed, so switching models means rebuilding face data."""
        if not self.engine:
            return
        name = getattr(self.engine, "name", "opencv")
        old = self.db.get("engine")
        if old and old != name and self.db.one("SELECT 1 FROM faces LIMIT 1"):
            if confirm(self, "Face model changed", f"Face data was made with a different model ({old}). It must be rebuilt for {name}. Names you gave people will need re-entering; review decisions and collections are kept. Rebuild on the next scan?", "Rebuild"):
                for t in ("faces", "people", "rejected"):
                    self.db.q(f"DELETE FROM {t}")
                self.db.q("UPDATE photos SET stage=0"); self.db.commit()
        self.db.set("engine", name)

    def go(self, name):
        self.side.setCurrentRow(NAMES.index(name))

    def on_page(self, row):
        name = NAMES[row]
        self.stack.setCurrentIndex(row)
        self.db.set("last_page", name)
        if name in self.dirty:
            self.dirty.discard(name); self.pages[name].refresh()

    def refresh_all(self, skip=None):
        cur = NAMES[self.side.currentRow()]
        self.dirty = set(NAMES) - {n for n in NAMES if self.pages[n] is skip}
        if cur in self.dirty:
            self.dirty.discard(cur); self.pages[cur].refresh()
        self.update_badges()

    def update_badges(self):
        n = self.db.one(f"SELECT COUNT(*) c FROM photos p WHERE {VISIBLE} AND p.decision IS NULL AND p.id IN (SELECT photo_id FROM flags)")["c"]
        u = self.db.one(f"SELECT COUNT(*) c FROM faces f JOIN photos p ON p.id=f.photo_id WHERE f.state='uncertain' AND p.decision='include' AND {VISIBLE}")["c"]
        self.side.item(NAMES.index("Review")).setText("Review" + (f"  ({n})" if n else ""))
        self.side.item(NAMES.index("People")).setText("People" + (f"  ({u} to check)" if u else ""))

    def make_board(self, ids):
        self.go("Vision boards")
        self.pages["Vision boards"].create(ids)

    def closeEvent(self, e):
        imp = self.pages["Import"]
        if imp.job and imp.scanner:
            imp.scanner.cancel(); imp.job.wait(8000)
        ex = self.pages["Export"]
        if ex.job:
            ex.stop = True; ex.job.wait(8000)
        self.pages["Vision boards"].editor.save_t.stop()
        if self.pages["Vision boards"].stack.currentIndex() == 1:
            self.pages["Vision boards"].editor.save()
        super().closeEvent(e)

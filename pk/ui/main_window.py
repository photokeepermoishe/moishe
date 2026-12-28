"""Main window: sidebar, pages, startup recovery."""
import os, sys, time
from PySide6.QtCore import Qt, QTimer
from PySide6.QtCore import QSize
from PySide6.QtGui import QPalette, QColor, QPixmap, QPainter, QIcon, QFont
from PySide6.QtWidgets import QMainWindow, QWidget, QHBoxLayout, QListWidget, QListWidgetItem, QStackedWidget, QLabel, QVBoxLayout, QApplication, QPushButton, QProgressBar
from .. import export, review, people
from .common import confirm, info, log_error
from ..paths import resource
from .pages_a import ImportPage, ReviewPage, PeoplePage, LibraryPage, VISIBLE
from .pages_b import ExportPage, PrivacyPage, SettingsPage, HelpPage, HomePage
from .board_editor import BoardsPage

NAMES = ["Home", "Import", "Review", "People", "Library", "Export", "Vision boards", "Settings", "Privacy", "Help"]
LABELS = {"Home": "Start", "Import": "Add photos", "Review": "Other pictures", "People": "People", "Library": "Photos", "Export": "Save photos",
          "Vision boards": "Boards", "Settings": "Settings", "Privacy": "Privacy", "Help": "Help"}
# The menu has four entries. Every other screen opens from one of them and has a "Back" link.
MAIN = ["Library", "People", "Vision boards", "Settings"]
PARENT = {"Home": "Library", "Import": "Library", "Review": "Library", "Export": "Library", "Privacy": "Settings", "Help": "Settings"}


ICON_CHAR = {"Library": "1", "People": "2", "Vision boards": "3", "Settings": "4"}
PAGE_COLORS = {"Home": "#0fa392", "Import": "#16b2a0", "Review": "#ff9f1c", "People": "#7c5cff", "Library": "#2d9cdb", "Export": "#27ae60", "Vision boards": "#ff5d8f", "Settings": "#f0883e", "Privacy": "#5b6b7a", "Help": "#2fb67c"}
TEAL, DEEP, CORAL, AMBER = "#0fa392", "#0a3f5c", "#ff7060", "#ffc440"


def apply_theme(app):
    """One fixed, colourful light theme, so it looks the same whatever the Windows light/dark setting is."""
    pal = QPalette()
    for role, col in ((QPalette.Window, "#eef5f5"), (QPalette.WindowText, "#12303a"), (QPalette.Base, "#ffffff"), (QPalette.AlternateBase, "#e4f0f0"),
                      (QPalette.Text, "#12303a"), (QPalette.Button, "#ffffff"), (QPalette.ButtonText, "#12303a"), (QPalette.Highlight, TEAL),
                      (QPalette.HighlightedText, "#ffffff"), (QPalette.ToolTipBase, "#fffbe6"), (QPalette.ToolTipText, "#12303a"),
                      (QPalette.PlaceholderText, "#6b8791"), (QPalette.Link, "#0a6aa1")):
        pal.setColor(role, QColor(col))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor("#8aa0a8"))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#8aa0a8"))
    app.setPalette(pal)
    app.setStyleSheet(stylesheet(app))


def stylesheet(app=None):
    return f"""
    QMainWindow, QStackedWidget > QWidget {{ background: #eef5f5; }}
    QLabel {{ color: #12303a; }}
    #h1 {{ font-size: 24px; font-weight: 800; color: {DEEP}; }}
    #muted {{ color: #52707a; }}
    #warn {{ color: #8a4b00; background: #fff1cf; border-radius: 6px; padding: 8px; }}
    #note {{ background: #fff1cf; border: 1px solid #f2d48a; border-radius: 8px; padding: 4px; }}
    #brand {{ background: transparent; }}
    #brandname {{ color: white; font-size: 18px; font-weight: 800; }}
    #brandsub {{ color: #9fe3da; font-size: 11px; }}
    #sidewrap {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #0fa392, stop:1 #0a3f5c); }}
    #sidebar {{ background: transparent; border: none; font-size: 15px; font-weight: 600; color: white; outline: none; padding: 4px; }}
    #sidebar::item {{ padding: 9px 10px; margin: 2px 4px; border-radius: 9px; color: #e8fbf8; }}
    #sidebar::item:hover {{ background: rgba(255,255,255,0.14); }}
    #sidebar::item:selected {{ background: white; color: {DEEP}; }}
    QPushButton {{ background: white; color: #12303a; border: 1px solid #b9d3d6; border-radius: 8px; padding: 7px 14px; min-height: 22px; }}
    QPushButton:hover {{ background: #e3f6f3; border-color: {TEAL}; }}
    QPushButton:pressed {{ background: #cdeee9; }}
    QPushButton:disabled {{ background: #e6eeee; color: #8aa0a8; border-color: #d5e2e3; }}
    QPushButton#primary {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #17b8a6, stop:1 #0c8f81); color: white; border: 1px solid #0a7d71; font-weight: 700; }}
    QPushButton#primary:hover {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #22cbb8, stop:1 #0fa392); }}
    QPushButton#primary:disabled {{ background: #bcd6d3; color: #f1f7f7; border-color: #bcd6d3; }}
    QPushButton:focus, QLineEdit:focus, QComboBox:focus, QListView:focus, QListWidget:focus, QTreeWidget:focus {{ border: 2px solid {CORAL}; }}
    QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {{ background: white; border: 1px solid #b9d3d6; border-radius: 8px; padding: 6px 8px; min-height: 22px; selection-background-color: {TEAL}; }}
    QComboBox::drop-down {{ border: none; width: 26px; }}
    QComboBox::down-arrow {{ image: url({resource('assets/chevron.svg').as_posix()}); width: 12px; height: 12px; }}
    QComboBox QAbstractItemView {{ background: white; selection-background-color: {TEAL}; selection-color: white; }}
    QListView, QListWidget, QTreeWidget, QTableWidget {{ background: white; border: 1px solid #c8dcde; border-radius: 10px; alternate-background-color: #f1f8f8; }}
    QListView::item:selected, QListWidget::item:selected, QTreeWidget::item:selected {{ background: {TEAL}; color: white; border-radius: 6px; }}
    QListView::item:hover:!selected {{ background: #e3f6f3; border-radius: 6px; }}
    QHeaderView::section {{ background: #dff0ef; color: {DEEP}; border: none; padding: 6px; font-weight: 700; }}
    QProgressBar {{ background: white; text-align: center; border: 1px solid #b9d3d6; border-radius: 9px; min-height: 18px; color: {DEEP}; font-weight: 600; }}
    QProgressBar::chunk {{ border-radius: 8px; background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #17b8a6, stop:1 {AMBER}); }}
    QSlider::groove:horizontal {{ height: 6px; background: #cfe3e4; border-radius: 3px; }}
    QSlider::handle:horizontal {{ background: {CORAL}; width: 18px; margin: -7px 0; border-radius: 9px; }}
    QSlider::sub-page:horizontal {{ background: {TEAL}; border-radius: 3px; }}
    QRadioButton, QCheckBox {{ spacing: 8px; color: #12303a; }}
    QScrollBar:vertical {{ background: transparent; width: 12px; }}
    QScrollBar::handle:vertical {{ background: #b3cfd2; border-radius: 6px; min-height: 30px; }}
    QScrollBar:horizontal {{ background: transparent; height: 12px; }}
    QScrollBar::handle:horizontal {{ background: #b3cfd2; border-radius: 6px; min-width: 30px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QStatusBar {{ background: #dff0ef; color: {DEEP}; }}
        #statuscard {{ background: white; border: 1px solid #c8dcde; border-radius: 14px; }}
    #tile {{ background: #f4faf9; border: 1px solid #dcebea; border-radius: 10px; padding: 6px 10px; }}
    #tilenum {{ font-size: 24px; font-weight: 800; }}
    #bigpct {{ font-size: 26px; font-weight: 800; color: {DEEP}; }}
    #chip {{ border-radius: 12px; padding: 4px 14px; font-weight: 700; font-size: 13px; }}
    #chip[kind="idle"] {{ background: #e3edee; color: #45626b; }}
    #chip[kind="work"] {{ background: #d9f3ef; color: #0a7d71; }}
    #chip[kind="pause"] {{ background: #fff0c9; color: #8a5a00; }}
    #chip[kind="ok"] {{ background: #dff5e6; color: #15703a; }}
    #chip[kind="stop"] {{ background: #ffe1dc; color: #a3321f; }}
    #nextcard {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #0fa392, stop:1 #0a3f5c); border-radius: 16px; padding: 10px; }}
    #nexttitle {{ color: white; font-size: 24px; font-weight: 800; }}
    #nextsub {{ color: #d4f4ef; font-size: 14px; }}
    QPushButton#bigbtn {{ background: #ffc440; color: #3b2a00; border: none; border-radius: 12px; padding: 12px 28px; font-size: 16px; font-weight: 800; }}
    QPushButton#bigbtn:hover {{ background: #ffd46b; }}
    QPushButton#link {{ background: transparent; border: none; color: #0a6aa1; text-decoration: underline; padding: 4px; }}
    #settingtitle {{ font-size: 16px; font-weight: 700; color: #0a3f5c; }}
    QPushButton#backlink {{ border: none; background: transparent; color: #0a6fb0; font-weight: 600; padding: 4px 8px; }}
    QPushButton#backlink:hover {{ text-decoration: underline; background: rgba(15,163,146,0.10); }}
    #footer {{ color: #7a979f; font-size: 12px; padding: 18px 0 8px 0; }}
    QScrollArea {{ background: transparent; border: none; }}
    #empty {{ color: #52707a; font-size: 14px; padding: 14px; background: rgba(255,255,255,0.7); border: 1px dashed #b3d2d4; border-radius: 12px; }}
    #previewcard {{ background: white; border: 1px solid #c8dcde; border-radius: 12px; color: #6b8791; font-size: 14px; padding: 8px; }}
    QPushButton#danger {{ color: #a3321f; border-color: #f0b9b0; }}
    QPushButton#danger:hover {{ background: #ffe9e5; border-color: #ff7060; }}
    #peoplelist {{ padding: 6px; }}
    #peoplelist::item {{ padding: 8px; border-radius: 10px; color: #12303a; }}
    #peoplelist::item:selected {{ background: #d9f3ef; color: #0a3f5c; border: 1px solid #0fa392; }}
    #peoplelist::item:hover:!selected {{ background: #eef7f6; }}
    QSplitter::handle {{ background: transparent; width: 10px; }}
    QToolTip {{ background: #fffbe6; color: #12303a; border: 1px solid #e0c870; padding: 4px; }}
    QMessageBox {{ background: white; }}
    """


def page_icon(name, label=None):
    """A small coloured rounded square with the section's letter, used in the sidebar."""
    pm = QPixmap(40, 40); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(PAGE_COLORS[name])); p.setPen(Qt.NoPen); p.drawRoundedRect(2, 2, 36, 36, 10, 10)
    f = QFont("Segoe UI"); f.setBold(True); f.setPixelSize(22); p.setFont(f); p.setPen(QColor("white"))
    p.drawText(pm.rect(), Qt.AlignCenter, ICON_CHAR.get(name, (label or name)[0])); p.end()
    ic = QIcon(pm)
    for mode in (QIcon.Selected, QIcon.Active):
        ic.addPixmap(pm, mode)
    return ic


class MainWindow(QMainWindow):
    def __init__(self, db, engine, engine_note=""):
        super().__init__()
        self.db, self.engine, self.engine_note = db, engine, engine_note
        self.setWindowTitle("Photo Keeper")
        self.setWindowIcon(QIcon(str(resource("assets/icon.png"))))
        self.resize(1280, 820)
        self.check_engine()
        root = QWidget(); h = QHBoxLayout(root); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(0)
        self.side = QListWidget(); self.side.setObjectName("sidebar"); self.side.setAccessibleName("Sections"); self.side.setIconSize(QSize(26, 26)); self.side.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        wrap = QWidget(); wrap.setObjectName("sidewrap"); wrap.setFixedWidth(220); wl = QVBoxLayout(wrap); wl.setContentsMargins(8, 14, 8, 10)
        brand = QWidget(); brand.setObjectName("brand"); bl = QHBoxLayout(brand); bl.setContentsMargins(8, 0, 8, 8)
        logo = QLabel(); logo.setPixmap(QPixmap(str(resource("assets/icon.png"))).scaled(44, 44, Qt.KeepAspectRatio, Qt.SmoothTransformation)); logo.setAccessibleName("Photo Keeper logo")
        names = QVBoxLayout(); names.setSpacing(0)
        n1 = QLabel("Photo Keeper"); n1.setObjectName("brandname"); n2 = QLabel("Private. On your PC."); n2.setObjectName("brandsub")
        names.addWidget(n1); names.addWidget(n2); bl.addWidget(logo); bl.addLayout(names); bl.addStretch()
        wl.addWidget(brand); wl.addWidget(self.side, 1)
        self.stack = QStackedWidget()
        self.pages = {"Home": HomePage(self), "Import": ImportPage(self), "Review": ReviewPage(self), "People": PeoplePage(self), "Library": LibraryPage(self),
                      "Export": ExportPage(self), "Vision boards": BoardsPage(self), "Settings": SettingsPage(self), "Privacy": PrivacyPage(self), "Help": HelpPage(self)}
        for n in MAIN:
            self.side.addItem(QListWidgetItem(page_icon(n, LABELS[n]), LABELS[n]))
        for n in NAMES:
            self.stack.addWidget(self.wrap_page(n, self.pages[n]))
        self.dirty = set(NAMES)
        self.progress = self.make_progress_strip()
        self.side.currentRowChanged.connect(self.on_page)
        h.addWidget(wrap); h.addWidget(self.stack, 1)
        self.setCentralWidget(root)
        self.statusBar().showMessage("Ready. Everything stays on this computer.")
        self.side.setCurrentRow(0)
        self.go("Library" if self.db.one("SELECT 1 FROM photos LIMIT 1") else "Home")  # first run: the guided Start screen
        self.update_badges()
        if self.db.get("auto_update", "1") == "1" and not os.environ.get("PHOTOKEEPER_SMOKE") and getattr(sys, "frozen", False):
            QTimer.singleShot(4000, self.check_updates)
        try:
            from .. import backup
            backup.make_daily(self.db)
        except Exception as e:
            log_error(f"daily backup: {e}")
        QTimer.singleShot(1500, self.prepare_faces)
        review.auto_sort(self.db)  # older catalogs: sort anything still undecided
        ids = export.recover_interrupted(self.db)
        if ids:
            QApplication.instance().processEvents()
            info(self, "An export was interrupted", "The app closed in the middle of an export. Open Export to resume it or restore your files.")
            self.go("Export")

    def wrap_page(self, name, page):
        """Every page scrolls, ends with a footer, and gets its own accent colour."""
        from PySide6.QtWidgets import QScrollArea, QFrame
        col = PAGE_COLORS[name]
        for bar in page.findChildren(QFrame):
            if bar.height() == 4 or bar.maximumHeight() == 4:
                bar.setStyleSheet(f"background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {col}, stop:0.65 {AMBER}, stop:1 {CORAL}); border-radius: 2px;")
        page.setMinimumHeight(600)
        box = QWidget(); bl = QVBoxLayout(box); bl.setContentsMargins(0, 0, 0, 0); bl.setSpacing(0)
        if name in PARENT:
            back = QPushButton("<  Back to " + LABELS[PARENT[name]]); back.setObjectName("backlink"); back.setCursor(Qt.PointingHandCursor)
            back.clicked.connect(lambda _=False, n=PARENT[name]: self.go(n))
            row = QHBoxLayout(); row.setContentsMargins(24, 12, 24, 0); row.addWidget(back); row.addStretch(); bl.addLayout(row)
        bl.addWidget(page, 1)
        foot = QLabel("Photo Keeper  ·  Everything stays on this computer"); foot.setObjectName("footer"); foot.setAlignment(Qt.AlignCenter); bl.addWidget(foot)
        sa = QScrollArea(); sa.setWidgetResizable(True); sa.setWidget(box); sa.setFrameShape(QFrame.NoFrame)
        sa.viewport().setAutoFillBackground(False); box.setAutoFillBackground(False)
        return sa

    def check_updates(self, manual=False):
        """Look for a newer build in the background; ask before installing."""
        from PySide6.QtCore import QThread, Signal
        from .. import updater
        win = self

        class T(QThread):
            done = Signal(object, str)

            def run(self):
                try:
                    self.done.emit(updater.check(), "")
                except Exception as ex:
                    self.done.emit(None, str(ex))
        t = T(self); self._upd = t

        def finished(found, err):
            from ..version import BUILD, VERSION
            from ..paths import data_dir
            try:
                with open(data_dir() / "update.log", "a", encoding="utf-8") as lg:
                    lg.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} installed build {BUILD}; found {found}; error {err or '-'}\n")
            except Exception:
                pass
            if err:
                if manual:
                    info(win, "Could not check", f"Could not reach GitHub.\n\nThis copy is version {VERSION}.\nDetails: {err}")
            elif not found:
                if manual:
                    info(win, "Up to date", f"You have the newest version ({VERSION}).")
            elif confirm(win, "Update available", f"A newer version (build {found[0]}) is ready ({found[2] / 1e6:.0f} MB). Install it now? Photo Keeper will close and reopen. Your photos and data are not touched.", "Update now"):
                win.download_and_install(found)
        t.done.connect(finished); t.start()

    def download_and_install(self, found):
        """Download the installer with a visible progress window, then start it."""
        from PySide6.QtCore import QThread, Signal
        from PySide6.QtWidgets import QProgressDialog
        from .. import updater
        win = self
        try:
            from .. import backup
            backup.make(self.db, "before-update")
        except Exception as e:
            log_error(f"backup before-update: {e}")
        busy = [n for n in ("Import", "Export") if getattr(self.pages.get(n), "job", None)]
        if busy:
            from PySide6.QtWidgets import QMessageBox
            if QMessageBox.question(self, "Work in progress", "Photos are still being " + ("scanned" if busy[0] == "Import" else "saved") +
                                    ". Installing now stops it. Progress is kept and you can continue afterwards.\n\nInstall the update anyway?") != QMessageBox.Yes:
                return
        dlg = QProgressDialog("Downloading the update...", "Cancel", 0, 100, win)
        dlg.setWindowTitle("Updating Photo Keeper"); dlg.setMinimumDuration(0); dlg.setAutoClose(False); dlg.setAutoReset(False); dlg.setMinimumWidth(420)
        dlg.setWindowModality(Qt.WindowModal); dlg.setValue(0); dlg.show()

        class D(QThread):
            prog = Signal(int, int)
            fin = Signal(str, str)
            cancelled = False

            def run(self):
                try:
                    def cb(d, n):
                        if self.cancelled:
                            raise InterruptedError("cancelled")
                        self.prog.emit(d, n)
                    self.fin.emit(updater.download(found[1], cb, expected=found[2] or 0, digest=found[3] if len(found) > 3 else ""), "")
                except Exception as ex:
                    self.fin.emit("", str(ex))
        t = D(self); self._dl = t
        dlg.canceled.connect(lambda: setattr(t, "cancelled", True))
        t.prog.connect(lambda d, n: (dlg.setValue(d * 100 // n if n else 0), dlg.setLabelText(f"Downloading the update... {d / 1e6:.0f} of {n / 1e6:.0f} MB" if n else f"Downloading the update... {d / 1e6:.0f} MB")))

        def fin(path, err):
            dlg.close()
            if err:
                if "cancelled" not in err:
                    info(win, "Update failed", f"The download did not finish.\n\n{err}\n\nCheck your internet connection and try again from Settings.")
                return
            updater.log(f"download finished: {path}")
            try:
                proc = updater.run_installer(path)
                import time as _t
                _t.sleep(1.0)
                if proc.poll() not in (None, 0):
                    raise OSError(f"the launcher stopped with code {proc.poll()}")
            except Exception as ex:
                updater.log(f"installer could not start: {ex}")
                import webbrowser
                webbrowser.open(os.path.dirname(path))
                info(win, "Windows would not start the installer", f"The update was downloaded, but Windows did not allow it to start ({ex}).\n\nA folder with PhotoKeeper-Setup.exe just opened. Double-click it yourself. If Windows says it is protected, that is Smart App Control or SmartScreen.")
                return
            win.statusBar().showMessage("Installing the update... Photo Keeper will reopen.")
            info(win, "Installing the update", "The installer is starting. Photo Keeper will close now and open again by itself in about a minute. Please wait.")
            def leave():
                """Exit completely so the installer can replace our files (quit() alone can wait on background threads)."""
                try:
                    win.db.commit()
                except Exception:
                    pass
                os._exit(0)
            QTimer.singleShot(2500, leave)
        t.fin.connect(fin); t.start()

    def check_engine(self):
        """Embeddings from different face models cannot be mixed, so switching models means rebuilding face data."""
        if not self.engine:
            return
        name = getattr(self.engine, "name", "opencv")
        old = self.db.get("engine")
        if old and old != name and self.db.one("SELECT 1 FROM faces LIMIT 1"):
            try:
                from .. import backup
                backup.make(self.db, "before-model-change")
            except Exception:
                pass
            if confirm(self, "Face model changed", f"Face data was made with a different model ({old}). It must be rebuilt for {name}. Names you gave people will need re-entering; review decisions and collections are kept. Rebuild on the next scan?", "Rebuild"):
                people.reset_faces(self.db)
        self.db.set("engine", name)

    def prepare_faces(self):
        """Older catalogs lack some small face pictures. Make them quietly in the background so no screen has to wait."""
        from .common import Job
        from .. import facecrops
        db = self.db
        self._crop_job = Job(lambda prog: len(facecrops.make_for(db, facecrops.missing(db))), self)
        self._crop_job.done.connect(lambda n: n and self.refresh_all())
        self._crop_job.failed.connect(lambda m: log_error("face pictures: " + m))
        self._crop_job.start()

    def go(self, name):
        """Open any screen. The menu highlights the entry it belongs to."""
        parent = PARENT.get(name, name)
        self.side.blockSignals(True); self.side.setCurrentRow(MAIN.index(parent)); self.side.blockSignals(False)
        self.show_page(name)

    def on_page(self, row):
        self.show_page(MAIN[row])

    def show_page(self, name):
        self.current = name
        self.stack.setCurrentIndex(NAMES.index(name))
        self.db.set("last_page", name)
        if name in self.dirty:
            self.dirty.discard(name); self.pages[name].refresh()

    def make_progress_strip(self):
        """Scan progress that stays visible at the bottom of every screen."""
        box = QWidget(); l = QHBoxLayout(box); l.setContentsMargins(8, 0, 8, 0)
        self.prog_label = QLabel(""); self.prog_bar = QProgressBar(); self.prog_bar.setFixedWidth(220); self.prog_bar.setTextVisible(True)
        more = QPushButton("Details"); more.clicked.connect(lambda: self.go("Import"))
        for w in (self.prog_label, self.prog_bar, more):
            l.addWidget(w)
        self.statusBar().addPermanentWidget(box); box.hide()
        return box

    def show_progress(self, text, done, total):
        if total <= 0 and not text:
            self.progress.hide(); return
        self.progress.show(); self.prog_label.setText(text)
        self.prog_bar.setRange(0, max(total, 1)); self.prog_bar.setValue(min(done, max(total, 1)))

    def refresh_all(self, skip=None):
        cur = getattr(self, "current", "Library")
        self.dirty = set(NAMES) - {n for n in NAMES if self.pages[n] is skip}
        if cur in self.dirty:
            self.dirty.discard(cur); self.pages[cur].refresh()
        self.update_badges()

    def update_badges(self):
        n = 0
        u = self.db.one(f"SELECT COUNT(*) c FROM faces f JOIN photos p ON p.id=f.photo_id WHERE f.state='uncertain' AND p.decision='include' AND {VISIBLE}")["c"]
        self.side.item(MAIN.index("People")).setText(LABELS["People"] + (f"  ({u} to check)" if u else ""))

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

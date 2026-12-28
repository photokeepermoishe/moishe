"""Import, Review, People and Library pages."""
import os, time
from PySide6.QtCore import Qt, Signal, QSize, QTimer
from PySide6.QtGui import QPixmap, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QListWidget, QListWidgetItem, QFileDialog, QProgressBar,
                               QComboBox, QSplitter, QLineEdit, QInputDialog, QPlainTextEdit, QStackedLayout, QGroupBox, QFrame, QStackedWidget, QListView, QMenu)
from .. import review, people, scan, faces as F
from .common import *


class Page(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.db = win, win.db

    def refresh(self):
        pass


def btn(text, slot=None, primary=False, tip="", parent=None):
    b = QPushButton(text, parent)
    if slot:
        b.clicked.connect(lambda *_: slot())
    if primary:
        b.setObjectName("primary")
    if tip:
        b.setToolTip(tip)
    b.setAccessibleName(text)
    return b


VISIBLE = "p.missing=0 AND p.hidden=0 AND p.stage>=2 AND p.error IS NULL"


class ImportPage(Page):
    def __init__(self, win):
        super().__init__(win)
        l = QVBoxLayout(self)
        l.addWidget(heading("Add your photos", "Pick a folder and press Scan. Your photos are only read. Nothing is uploaded and nothing is moved."))
        self.roots = QListWidget()
        self.roots.setAccessibleName("Photo folders")
        self.excl = QListWidget()
        self.excl.setAccessibleName("Excluded folders")
        row = QHBoxLayout()
        a = QVBoxLayout(); a.addWidget(QLabel("Folders to scan")); a.addWidget(self.roots)
        ab = QHBoxLayout(); ab.addWidget(btn("Add folder...", self.add_root, True)); ab.addWidget(btn("Remove", self.rm_root)); a.addLayout(ab)
        b = QVBoxLayout(); b.addWidget(QLabel("Subfolders to skip")); b.addWidget(self.excl)
        bb = QHBoxLayout(); bb.addWidget(btn("Skip a subfolder...", self.add_excl)); bb.addWidget(btn("Stop skipping", self.rm_excl)); b.addLayout(bb)
        self.adv = QWidget(); self.adv.setLayout(b); self.adv.hide()
        self.adv_b = QPushButton("Skip some subfolders (advanced)"); self.adv_b.setObjectName("link"); self.adv_b.setCheckable(True)
        self.adv_b.toggled.connect(lambda v: (self.adv.setVisible(v), self.adv_b.setText("Hide advanced options" if v else "Skip some subfolders (advanced)")))
        row.addLayout(a); row.addWidget(self.adv)
        l.addLayout(row, 1)
        l.addWidget(self.adv_b, 0, Qt.AlignLeft)
        self.models_note = QLabel()
        self.models_note.setWordWrap(True)
        self.models_note.setObjectName("warn")
        l.addWidget(self.models_note)
        ctl = QHBoxLayout()
        self.start_b = btn("Scan", self.start, True)
        self.pause_b = btn("Pause", self.toggle_pause)
        self.stop_b = btn("Stop", self.stop, tip="Progress is saved. Scan again to continue where you left off.")
        for x in (self.start_b, self.pause_b, self.stop_b):
            ctl.addWidget(x)
        ctl.addStretch()
        l.addLayout(ctl)
        card = QFrame(); card.setObjectName("statuscard"); cl = QVBoxLayout(card)
        top = QHBoxLayout()
        self.chip = QLabel("Ready"); self.chip.setObjectName("chip"); self.chip.setProperty("kind", "idle")
        self.pct = QLabel(""); self.pct.setObjectName("bigpct")
        top.addWidget(self.chip); top.addStretch(); top.addWidget(self.pct); cl.addLayout(top)
        self.bar = QProgressBar(); self.bar.setAccessibleName("Scan progress"); self.bar.setTextVisible(False); self.bar.setFixedHeight(16); cl.addWidget(self.bar)
        self.tile = {}
        for row_keys in ((("found", "Pictures in the folder", "#16b2a0"), ("copies", "Copies (same picture twice)", "#f5a623"), ("unique", "Different pictures", "#27ae60")),
                         (("left", "Still to scan", "#2d9cdb"), ("done", "Scanned", "#1f78b4"), ("faces", "Faces found", "#7c5cff"), ("bad", "Could not read", "#ff7060"))):
            tiles = QHBoxLayout()
            for key, label, color in row_keys:
                t = QFrame(); t.setObjectName("tile"); t.setStyleSheet(f"#tile {{ border-top: 4px solid {color}; }}")
                tl = QVBoxLayout(t); tl.setSpacing(0)
                v = QLabel("0"); v.setObjectName("tilenum"); v.setStyleSheet(f"color: {color};"); c = QLabel(label); c.setObjectName("muted"); c.setWordWrap(True)
                tl.addWidget(v); tl.addWidget(c); tiles.addWidget(t); self.tile[key] = v
            cl.addLayout(tiles)
        self._copy_t = 0.0; self._copies = 0; self._live_done = 0; self._live_next = 0.0
        self.msg = QLabel("Add a folder, then press Scan. Progress appears here."); self.msg.setWordWrap(True); cl.addWidget(self.msg)
        self.cur = QLabel(""); self.cur.setObjectName("muted"); cl.addWidget(self.cur)
        l.addWidget(card)
        self.timer = QTimer(self); self.timer.setInterval(400); self.timer.timeout.connect(self.tick)
        self.errs = QPushButton("Show files that could not be read"); self.errs.clicked.connect(self.show_errors); self.errs.hide()
        l.addWidget(self.errs)
        self.scanner = None
        self.job = None
        self.refresh()

    def refresh(self):
        self.roots.clear()
        for r in self.db.all("SELECT path FROM roots ORDER BY path"):
            self.roots.addItem(r["path"])
        self.excl.clear()
        for r in self.db.all("SELECT path FROM excluded_dirs ORDER BY path"):
            self.excl.addItem(r["path"])
        self.models_note.setText("" if self.win.engine else "Face models were not found, so faces will not be found or grouped. Run tools\\fetch_models.py once (see README), then restart. Duplicates, blur checks, export and boards still work.")
        self.models_note.setVisible(not self.win.engine)
        n = self.db.one("SELECT COUNT(*) c FROM photos WHERE error IS NOT NULL AND missing=0")["c"]
        self.errs.setVisible(n > 0)
        self.errs.setText(f"{n} file(s) could not be read. Show details")
        pend = self.db.one("SELECT COUNT(*) c FROM photos WHERE stage<2 AND missing=0")["c"]
        tot = self.db.one("SELECT COUNT(*) c FROM photos WHERE missing=0")["c"]
        if tot and pend and not self.job:
            self.msg.setText(f"{tot - pend} of {tot} photos analysed earlier. Press Scan to continue.")
        self.update_buttons()

    def update_buttons(self):
        run = self.job is not None
        self.start_b.setEnabled(not run); self.pause_b.setEnabled(run); self.stop_b.setEnabled(run)

    def add_root(self):
        d = QFileDialog.getExistingDirectory(self, "Choose a photo folder")
        if d:
            d = os.path.normpath(d)
            self.db.q("INSERT OR IGNORE INTO roots(path) VALUES(?)", (d,)); self.db.commit(); self.refresh()

    def rm_root(self):
        it = self.roots.currentItem()
        if it and confirm(self, "Remove folder", "Hide this folder's photos from the app? Your files are not touched.", "Remove"):
            r = self.db.one("SELECT id FROM roots WHERE path=?", (it.text(),))
            self.db.q("UPDATE photos SET hidden=1 WHERE root_id=?", (r["id"],))
            self.db.q("DELETE FROM roots WHERE id=?", (r["id"],)); self.db.commit(); self.refresh()

    def add_excl(self):
        d = QFileDialog.getExistingDirectory(self, "Choose a subfolder to skip")
        if d:
            self.db.q("INSERT OR IGNORE INTO excluded_dirs VALUES(?)", (os.path.normpath(d),)); self.db.commit(); self.refresh()

    def rm_excl(self):
        it = self.excl.currentItem()
        if it:
            self.db.q("DELETE FROM excluded_dirs WHERE path=?", (it.text(),)); self.db.commit(); self.refresh()

    def start(self):
        roots = [r["path"] for r in self.db.all("SELECT path FROM roots")]
        if not roots:
            info(self, "Choose a folder", "Add a photo folder first.")
            return
        bad = [r for r in roots if not os.path.isdir(r)]
        if bad:
            error(self, "Folder not found", f"Cannot open:\n{bad[0]}\n\nCheck that the drive is connected, then try again. Your saved work is unchanged.")
            return
        self.db.q("UPDATE photos SET hidden=0 WHERE root_id IN (SELECT id FROM roots)")
        self.db.commit()  # never leave a write open: the scan thread needs the database
        if hasattr(self.win.engine, "set_quality"):
            self.win.engine.set_quality(self.db.get("scan_quality", "balanced"))
        self.scanner = scan.Scanner(self.db, self.win.engine)
        from .. import gentle
        if self.db.get("scan_speed", gentle.DEFAULT) != "fast":
            gentle.lower_priority(True)  # the scan runs below normal priority; the window stays responsive

        def work(progress):
            self.scanner.on_progress = lambda d, t, c="": progress(d, t)
            n = self.scanner.run(roots)
            review.recompute(self.db)
            return n
        self.job = Job(work, self)
        self.job.progress.connect(self.on_progress)
        self.job.done.connect(self.on_done)
        self.job.failed.connect(self.on_failed)
        self.pause_b.setText("Pause")
        self.msg.setText("Looking for photos in your folders...")
        self.bar.setRange(0, 0)
        self.timer.start(); self.set_chip("Looking for photos", "work")
        self.job.start()
        self.update_buttons()

    def set_chip(self, text, kind):
        self.chip.setText(text); self.chip.setProperty("kind", kind)
        self.chip.style().unpolish(self.chip); self.chip.style().polish(self.chip)

    def tick(self):
        """Refresh the live numbers from the scanner (plain counters, safe to read from here)."""
        sc = self.scanner
        if not sc:
            return
        total = getattr(sc, "total", 0) if sc.phase != "finding" else 0
        if time.time() - self._copy_t > 2:  # exact copies = same file content; counted from what is already read
            self._copy_t = time.time()
            r = self.db.one("SELECT COALESCE(SUM(n-1),0) c FROM (SELECT COUNT(*) n FROM photos WHERE sha256 IS NOT NULL AND missing=0 GROUP BY sha256 HAVING n>1)")
            self._copies = int(r["c"] or 0)
        self.win.show_progress(f"Scanning: {sc.done:,} of {max(total, sc.found):,}" if total else f"Counting pictures: {sc.found:,}", sc.done, total)
        self.tile["found"].setText(f"{sc.found:,}"); self.tile["done"].setText(f"{sc.done:,}"); self.tile["faces"].setText(f"{sc.faces:,}"); self.tile["bad"].setText(f"{sc.errors:,}")
        self.tile["copies"].setText(f"{self._copies:,}"); self.tile["unique"].setText(f"{max(sc.found - self._copies, 0):,}")
        self.tile["left"].setText(f"{max(total - sc.done, 0):,}" if total else "...")
        self.live_sort(sc)
        if sc.phase == "finding":
            self.msg.setText(f"Step 1: counting the pictures in the folder... {sc.found:,} found so far."); self.cur.setText("")
        elif sc.phase == "analysing" and sc.total:
            el = max(time.time() - sc.started, 0.1); rate = sc.done / el
            left = (sc.total - sc.done) / rate if rate > 0 and sc.done else None
            eta = "" if left is None else (f" About {int(left // 60)} min {int(left % 60)} s left." if left >= 60 else f" About {int(left)} s left.")
            self.msg.setText(f"Step 2: {sc.found:,} pictures in the folder, {self._copies:,} are copies. Scanned {sc.done:,}, still to scan {sc.total - sc.done:,}. Speed: {rate:.1f} photos per second.{eta} Already sorted pictures appear in People while you wait.")
            self.cur.setText(f"Now: {sc.current}" if sc.current else "")

    def live_sort(self, sc):
        """While scanning: every so often sort what is already scanned, so People and Other pictures fill up straight away."""
        now = time.time()
        if sc.phase != "analysing" or sc.done < self._live_done + 10 or now < self._live_next:
            return
        if getattr(self, "_livej", None) is not None:
            return
        db = self.db

        def work(prog):
            review.recompute(db); review.auto_sort(db); people.assign_pending(db)
            return time.time() - now
        self._livej = Job(work, self)
        self._livej.done.connect(self._live_done_cb)
        self._livej.failed.connect(lambda m: self._live_done_cb(None))
        self._live_done = sc.done
        from .. import gentle
        self._every = gentle.profile(self.db)["live_every"]
        self._live_next = now + self._every
        self._livej.start()

    def _live_done_cb(self, took):
        self._livej = None
        if took:
            self._live_next = time.time() + max(getattr(self, "_every", 15.0), 3 * took)
        from .main_window import NAMES
        w = self.win
        cur = getattr(w, "current", "Library")
        pp = w.pages["People"]
        w.dirty = set(NAMES) - {"Import"}
        # redraw only the page being looked at, and never under someone who is merging or looking at one person
        if cur != "Import" and not (cur == "People" and (pp.merging or pp.stack.currentIndex() == 1)):
            w.dirty.discard(cur); w.pages[cur].refresh()
        w.update_badges()

    def on_progress(self, d, t):
        self.bar.setRange(0, max(t, 1)); self.bar.setValue(d)
        self.pct.setText(f"{d * 100 // t}%   ({d:,} of {t:,} scanned)" if t else "")
        if not self.pause_b.text() == "Resume":
            self.set_chip("Scanning", "work")
        self.win.statusBar().showMessage(f"Scanning {d}/{t}")

    def on_done(self, n):
        self.job = None
        self._copy_t = 0.0; self._live_done = 0; self._live_next = 0.0; self.timer.stop(); self.tick()
        stopped = self.scanner._cancel.is_set()
        self.set_chip("Stopped" if stopped else "Finished", "stop" if stopped else "ok")
        self.bar.setRange(0, 1); self.bar.setValue(0 if stopped else 1); self.pct.setText("" if stopped else "100%"); self.cur.setText("")
        self.msg.setText(("Stopped. Progress is saved. Press Scan to continue." if stopped else f"Scan finished: {n} new or changed photos analysed.") if n or stopped else "Scan finished. Nothing new to analyse.")
        self.win.statusBar().showMessage("Scan finished" if not stopped else "Scan stopped", 5000)
        if not stopped:
            r = review.auto_sort(self.db)  # faces-only: photos with faces go to People, the rest are set aside
            people.assign_pending(self.db)
            self.msg.setText(self.msg.text() + f" Result: {r['included']} pictures with faces went to People, {r['other']} without faces went to Other pictures, {r['copies']} copies were left out (the original stays).")
        self.refresh(); self.win.refresh_all()
        from .. import gentle
        gentle.lower_priority(False)
        self.win.show_progress("", 0, 0)
        if not stopped and n:
            self.win.go("Library")

    def on_failed(self, m):
        self.job = None
        from .. import gentle
        gentle.lower_priority(False)
        self.win.show_progress("", 0, 0)
        self.timer.stop(); self.set_chip("Problem", "stop"); self.bar.setRange(0, 1); self.bar.setValue(0)
        error(self, "Scan stopped", m + "\n\nYour saved work is unchanged. You can scan again.")
        self.refresh()

    def toggle_pause(self):
        if not self.scanner:
            return
        if self.pause_b.text() == "Pause":
            self.scanner.pause(); self.pause_b.setText("Resume"); self.set_chip("Paused", "pause"); self.msg.setText("Paused. Press Resume to continue.")
        else:
            self.scanner.resume(); self.pause_b.setText("Pause"); self.set_chip("Scanning", "work")

    def stop(self):
        if self.scanner:
            self.scanner.cancel()

    def show_errors(self):
        rows = self.db.all("SELECT path,error FROM photos WHERE error IS NOT NULL AND missing=0 LIMIT 200")
        info(self, "Files that could not be read", "\n".join(f"{r['path']}\n   {r['error']}" for r in rows) or "None")


class ReviewPage(Page):
    VIEWS = ["Set aside (no faces)", "Copies and similar shots", "Included", "Excluded", "All photos"]

    def __init__(self, win):
        super().__init__(win)
        self.model = PhotoModel(self.db)
        l = QVBoxLayout(self)
        l.addWidget(heading("Other pictures", "Pictures without faces are set aside here, ready for the next stage (objects and places). You do not need to do anything here. If a face was missed, select the photo and press Include."))
        top = QHBoxLayout()
        self.view = QComboBox(); self.view.addItems(self.VIEWS); self.view.setAccessibleName("Which photos to show")
        self.view.currentIndexChanged.connect(self.load)
        self.flag = QComboBox(); self.flag.setAccessibleName("Filter by flag")
        self.flag.addItem("Any flag", "")
        for c, t in [("blurry", "Blurry"), ("lowres", "Low resolution"), ("ai", "Possible AI image"), ("illustration", "Illustration"), ("collage", "Collage or contact sheet"),
                     ("noface", "No face"), ("manyfaces", "More than four faces"), ("smallface", "Faces too small"), ("unclearface", "Faces unclear"), ("duplicate", "Exact duplicate"), ("similar", "Similar shot")]:
            self.flag.addItem(t, c)
        self.flag.currentIndexChanged.connect(self.load)
        self.count = QLabel()
        top.addWidget(self.view); top.addWidget(self.flag); top.addStretch(); top.addWidget(self.count)
        l.addLayout(top)
        sp = QSplitter()
        self.grid = make_grid(self.model)
        self.grid.selectionModel().selectionChanged.connect(self.on_select)
        sp.addWidget(self.grid)
        side = QWidget(); sl = QVBoxLayout(side)
        self.preview = QLabel(); self.preview.setMinimumSize(300, 240); self.preview.setAlignment(Qt.AlignCenter); self.preview.setAccessibleName("Photo preview"); self.preview.setObjectName("previewcard")
        self.detail = QLabel(); self.detail.setWordWrap(True); self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        sl.addWidget(self.preview, 1); sl.addWidget(self.detail)
        r = QHBoxLayout()
        self.inc = btn("Include (I)", lambda: self.decide("include"), True); self.exc = btn("Exclude (X)", lambda: self.decide("exclude")); self.exc.setObjectName("danger")
        r.addWidget(self.inc); r.addWidget(self.exc); sl.addLayout(r)
        self.keep = btn("Keep this one, exclude the others in its group", self.keep_one)
        self.trash = btn("Send excluded duplicates to the Recycle Bin...", self.trash_dups)
        self.all_ok = btn("Include all photos with no flags", self.approve_all)
        for w in (self.keep, self.trash, self.all_ok):
            sl.addWidget(w)
        sp.addWidget(side); sp.setStretchFactor(0, 3); sp.setStretchFactor(1, 2)
        l.addWidget(sp, 1)
        QShortcut(QKeySequence("I"), self.grid, activated=lambda: self.decide("include"))
        QShortcut(QKeySequence("X"), self.grid, activated=lambda: self.decide("exclude"))
        self.empty = empty_state("")
        l.addWidget(self.empty)

    def refresh(self):
        self.load()

    def query(self):
        v = self.view.currentText()
        base = f"SELECT p.id FROM photos p WHERE {VISIBLE}"
        order = " ORDER BY p.path"; args = []
        if v.startswith("Set aside"):
            base += " AND p.decision='other'"
        elif v.startswith("Copies"):
            base = f"SELECT p.id FROM photos p JOIN dupgroups d ON d.photo_id=p.id WHERE {VISIBLE}"; order = " ORDER BY d.grp, d.keeper DESC"
        elif v == "Ready to approve":
            base += " AND p.decision IS NULL AND p.id NOT IN (SELECT photo_id FROM flags)"
        elif v == "Included":
            base += " AND p.decision='include'"
        elif v == "Excluded":
            base += " AND p.decision='exclude'"
        code = self.flag.currentData()
        if code:
            base += " AND p.id IN (SELECT photo_id FROM flags WHERE code=?)"; args.append(code)
        return [r["id"] for r in self.db.all(base + order, args)]

    def load(self):
        ids = self.query()
        self.model.set_ids(ids)
        self.count.setText(f"{len(ids)} photos")
        total = self.db.one(f"SELECT COUNT(*) c FROM photos p WHERE {VISIBLE}")["c"]
        self.empty.setText("" if ids else ("No photos yet. Press Add photos at the top." if not total else "Nothing here. Try another view."))
        self.empty.setVisible(not ids)
        n = self.db.one(f"SELECT COUNT(*) c FROM photos p WHERE {VISIBLE} AND p.decision IS NULL AND p.id NOT IN (SELECT photo_id FROM flags)")["c"]
        self.all_ok.setText(f"Include all {n} photos with no flags"); self.all_ok.setEnabled(n > 0)
        self.on_select()

    def sel(self):
        return selected_ids(self.grid)

    def on_select(self, *_):
        ids = self.sel()
        for w in (self.inc, self.exc):
            w.setEnabled(bool(ids))
        g = self.db.one("SELECT grp FROM dupgroups WHERE photo_id=?", (ids[-1],)) if ids else None
        self.keep.setEnabled(bool(g) and len(ids) == 1)
        self.trash.setEnabled(self.db.one("SELECT 1 FROM photos p JOIN dupgroups d ON d.photo_id=p.id WHERE p.decision='exclude' AND d.keeper=0 AND p.missing=0") is not None)
        if not ids:
            self.preview.clear(); self.preview.setText("Pick a photo on the left\nto see it here"); self.detail.setText("Flags explain why a photo needs your attention."); return
        pid = ids[-1]
        try:
            pm = QPixmap(preview_path(self.db, pid))
            self.preview.setPixmap(pm.scaled(self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        except Exception as e:
            self.preview.setText("Could not open this photo.")
        p = self.db.one("SELECT * FROM photos WHERE id=?", (pid,))
        fl = review.flags_of(self.db, pid)
        txt = f"<b>{os.path.basename(p['path'])}</b><br>{p['width']}x{p['height']}, {p['size'] / 1e6:.1f} MB, {p['taken'] or 'no date'}<br>{p['path']}<br>"
        txt += "<br>".join(f"&bull; {f['reason']}" for f in fl) if fl else "No flags."
        if len(ids) > 1:
            txt = f"{len(ids)} photos selected.<br><br>" + txt
        self.detail.setText(txt)

    def decide(self, what):
        ids = self.sel()
        if not ids:
            return
        row = self.grid.currentIndex().row()
        review.set_decision(self.db, ids, what)
        people.assign_pending(self.db) if what == "include" else None
        self.win.refresh_all(skip=self)
        self.load()
        if self.model.rowCount():
            self.grid.setCurrentIndex(self.model.index(min(row, self.model.rowCount() - 1)))

    def approve_all(self):
        n = review.approve_unflagged(self.db)
        people.assign_pending(self.db)
        self.win.statusBar().showMessage(f"Included {n} photos", 5000)
        self.win.refresh_all()

    def keep_one(self):
        ids = self.sel()
        if ids:
            others = review.choose_keeper(self.db, ids[0])
            self.win.statusBar().showMessage(f"Kept this photo. {len(others)} others excluded (files untouched).", 6000)
            self.win.refresh_all()

    def trash_dups(self):
        rows = self.db.all("SELECT p.id,p.path FROM photos p JOIN dupgroups d ON d.photo_id=p.id WHERE p.decision='exclude' AND d.keeper=0 AND p.missing=0")
        if not rows:
            return
        sample = "\n".join(os.path.basename(r["path"]) for r in rows[:8]) + ("\n..." if len(rows) > 8 else "")
        if confirm(self, "Send to Recycle Bin", f"Send these {len(rows)} excluded duplicate files to the Recycle Bin? You can restore them from there.\n\n{sample}", "Send to Recycle Bin"):
            try:
                review.trash(self.db, [r["id"] for r in rows])
            except Exception as e:
                error(self, "Could not use the Recycle Bin", str(e))
            self.win.refresh_all()


class PeoplePage(Page):
    """Gallery of people (like a photo app). Click a person to open them.
    To merge: press 'Merge people', tick the people who are the same, press the green button."""
    UNCLEAR = -1
    GALLERY_CSS = """QListWidget#gallery{background:transparent;border:none;outline:0}
        QListWidget#gallery::item{border-radius:16px;padding:8px;color:#0b3a53}
        QListWidget#gallery::item:hover{background:rgba(15,157,138,0.10)}
        QListWidget#gallery::item:selected{background:rgba(15,157,138,0.25);color:#0b3a53}"""

    def __init__(self, win):
        super().__init__(win)
        self.model = FaceModel(self.db)
        self.cur = None
        self._sug = None
        self.merging = False
        root = QVBoxLayout(self)
        self.stack = QStackedWidget(); root.addWidget(self.stack, 1)

        # ---- page 0: gallery of people ----
        g = QWidget(); gl = QVBoxLayout(g); gl.setContentsMargins(0, 0, 0, 0)
        gl.addWidget(heading("People", "Click a person to see their photos. Same person twice? Press Merge people."))
        row = QHBoxLayout()
        row.addWidget(btn("Quick naming: answer simple questions", self.quick, True))
        self.merge_toggle = btn("Merge people", self.toggle_merge)
        self.merge_toggle.setCheckable(True)
        row.addWidget(self.merge_toggle)
        self.merge_go = btn("Merge selected into one person", self.merge_selected, True)
        self.merge_go.setObjectName("bigbtn"); self.merge_go.hide()
        row.addWidget(self.merge_go); row.addStretch(1)
        gl.addLayout(row)
        self.hint = QLabel(""); self.hint.setObjectName("muted"); self.hint.setWordWrap(True); self.hint.hide()
        gl.addWidget(self.hint)
        self.lst = QListWidget(); self.lst.setObjectName("gallery"); self.lst.setAccessibleName("People")
        self.lst.setViewMode(QListView.IconMode); self.lst.setItemDelegate(PersonDelegate(self.lst)); self.lst.setGridSize(PersonDelegate.CELL)
        self.lst.setResizeMode(QListView.Adjust); self.lst.setMovement(QListView.Static); self.lst.setMouseTracking(True)
        self.lst.setSpacing(0); self.lst.setUniformItemSizes(True); self.lst.setStyleSheet("QListWidget#gallery{background:transparent;border:none;outline:0}")
        self.lst.currentItemChanged.connect(self.pick)
        self.lst.itemClicked.connect(self.opened)
        self.lst.itemSelectionChanged.connect(self.merge_state)
        gl.addWidget(self.lst, 1)
        self.empty = empty_state(""); gl.addWidget(self.empty)
        self.stack.addWidget(g)

        # ---- page 1: one person ----
        d = QWidget(); dl = QVBoxLayout(d); dl.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.back = btn("< All people", self.show_gallery); top.addWidget(self.back)
        self.avatar = QLabel(); self.avatar.setFixedSize(72, 72); top.addWidget(self.avatar)
        self.name = QLineEdit(); self.name.setPlaceholderText("Type a name"); self.name.setAccessibleName("Person name")
        self.name.setMinimumHeight(40); self.name.editingFinished.connect(self.rename)
        top.addWidget(self.name, 1)
        self.more_b = QPushButton("More  v"); self.more_menu = QMenu(self.more_b); self.more_b.setMenu(self.more_menu)
        top.addWidget(self.more_b)
        dl.addLayout(top)
        self.banner = QFrame(); bl = QHBoxLayout(self.banner); self.banner_t = QLabel("A clearer portrait is available."); bl.addWidget(self.banner_t, 1)
        self.banner_b = btn("Use it", self.use_suggested); bl.addWidget(self.banner_b); self.banner.setObjectName("note"); dl.addWidget(self.banner)
        self.q = QLabel(""); self.q.setObjectName("muted"); self.q.setWordWrap(True); dl.addWidget(self.q)
        self.grid = make_grid(self.model, 150, names=False)
        self.grid.selectionModel().selectionChanged.connect(self.update_buttons)
        dl.addWidget(self.grid, 1)
        act = QHBoxLayout()
        self.b_conf = btn("Yes, this is them", self.confirm_sel, True)
        self.b_rej = btn("Not this person", self.reject_sel)
        act.addWidget(self.b_conf); act.addWidget(self.b_rej); act.addStretch(1)
        dl.addLayout(act)
        self.note = QLabel(); self.note.setWordWrap(True); self.note.setObjectName("muted"); dl.addWidget(self.note)
        self.stack.addWidget(d)

    # ----- gallery -----
    def quick(self):
        from .quick import NamePeopleDialog
        NamePeopleDialog(self.win).exec()

    def label(self, r):
        return r["name"] or f"Unnamed person {r['id']}"

    def face_ids(self, pid):
        if pid == self.UNCLEAR:
            q = f"SELECT f.id FROM faces f JOIN photos p ON p.id=f.photo_id WHERE f.state='unclear' AND p.decision='include' AND {VISIBLE}"
            return [r["id"] for r in self.db.all(q)]
        q = f"""SELECT f.id FROM faces f JOIN photos p ON p.id=f.photo_id WHERE f.person_id=? AND f.state!='unclear' AND p.decision='include' AND {VISIBLE}
                ORDER BY CASE f.state WHEN 'uncertain' THEN 0 ELSE 1 END, f.quality DESC"""
        return [r["id"] for r in self.db.all(q, (pid,))]

    def refresh(self):
        keep = self.cur
        self.lst.blockSignals(True)
        self.lst.clear()
        n_unc = len(self.face_ids(self.UNCLEAR))
        nfaces, nunc, firstface, nphotos = {}, {}, {}, {}
        for r in self.db.all(f"""SELECT f.person_id pid, f.id fid, f.state st FROM faces f JOIN photos p ON p.id=f.photo_id
                                 WHERE f.person_id IS NOT NULL AND f.state!='unclear' AND p.decision='include' AND {VISIBLE}
                                 ORDER BY f.quality DESC"""):
            nfaces[r["pid"]] = nfaces.get(r["pid"], 0) + 1
            nunc[r["pid"]] = nunc.get(r["pid"], 0) + (r["st"] == "uncertain")
            firstface.setdefault(r["pid"], r["fid"])
        for r in self.db.all(f"""SELECT f.person_id pid, COUNT(DISTINCT p.id) n FROM photos p JOIN faces f ON f.photo_id=p.id
                                 WHERE f.state IN ('auto','confirmed') AND f.person_id IS NOT NULL AND {people.ELIGIBLE} GROUP BY f.person_id"""):
            nphotos[r["pid"]] = r["n"]
        self._faces = nfaces
        need = []
        if not hasattr(self, "_avfail"):
            self._avfail = set()
        rows = []
        for p in self.db.all("SELECT id,name,profile_face FROM people ORDER BY name='' , name, id"):
            if not nfaces.get(p["id"]) and not p["name"]:
                continue
            rows.append((p, nfaces.get(p["id"], 0), nunc.get(p["id"], 0)))
        for p, n, unc in rows:
            it = QListWidgetItem(f"{self.label(p)}\n{nphotos.get(p['id'], 0)} photo(s)" + (f" - {unc} to check" if unc else ""))
            it.setData(Qt.UserRole, p["id"])
            fid = p["profile_face"] or firstface.get(p["id"])
            if fid:
                it.setData(Qt.UserRole + 6, fid)
                cp = self.cartoon_file(p["id"], fid)
                if os.path.exists(cp):
                    it.setData(AVATAR_ROLE, round_pixmap(pixmap(cp, f"p{p['id']}_{fid}"), 120))
                else:
                    need.append((p["id"], fid))
            self.lst.addItem(it)
        if n_unc:
            it = QListWidgetItem(f"Marked unclear\n{n_unc} faces"); it.setData(Qt.UserRole, self.UNCLEAR); self.lst.addItem(it)
        self.lst.blockSignals(False)
        self.empty.setVisible(self.lst.count() == 0)
        has_model = bool(self.win.engine)
        self.empty.setText("" if self.lst.count() else ("Add photos and faces will be grouped here automatically." if has_model else "Face models are missing, so faces cannot be grouped. See the README (tools\\fetch_models.py)."))
        found = False
        for i in range(self.lst.count()):
            if self.lst.item(i).data(Qt.UserRole) == keep:
                self.lst.setCurrentRow(i); found = True; break
        if not found:
            self.stack.setCurrentIndex(0)
            if self.lst.count():
                self.lst.setCurrentRow(0)
        self.pick(self.lst.currentItem())
        self.merge_state()
        self.make_avatars(need)

    @staticmethod
    def cartoon_file(pid, fid):
        from ..paths import sub
        return str(sub("faces") / f"face_{pid}_{fid}.jpg")

    def make_avatars(self, need):
        """Draw the cartoon profile pictures in the background so the screen never freezes."""
        if not need or getattr(self, "_avj", None) is not None:
            return
        db = self.db

        def work(prog):
            try:
                from .. import avatar
            except Exception as e:
                log_error(f"avatar module: {e}")
                raise
            for k, (pid, fid) in enumerate(need):
                try:
                    avatar.make_portrait(db, pid, fid, self.cartoon_file(pid, fid))
                except Exception as e:
                    self._avfail.add(fid)
                    log_error(f"portrait for person {pid}: {type(e).__name__}: {e}")
                prog(k + 1, len(need))
            return len(need)
        self._avj = Job(work, self)
        self._avj.done.connect(self._avatars_ready)
        self._avj.failed.connect(lambda m: (setattr(self, "_avj", None), log_error("avatars: " + m)))
        self._avj.start()

    def _avatars_ready(self, *_):
        self._avj = None
        for i in range(self.lst.count()):
            it = self.lst.item(i); fid = it.data(Qt.UserRole + 6); pid = it.data(Qt.UserRole)
            if fid and pid > 0:
                if os.path.exists(self.cartoon_file(pid, fid)):
                    it.setData(AVATAR_ROLE, round_pixmap(pixmap(self.cartoon_file(pid, fid), f"p{pid}_{fid}"), 120))
                elif fid in self._avfail:  # drawing failed: show the face itself rather than nothing
                    try:
                        it.setData(AVATAR_ROLE, round_pixmap(pixmap(face_crop_path(self.db, fid), f"f{fid}"), 120))
                    except Exception:
                        pass
        self.lst.viewport().update()
        self.pick(self.lst.currentItem())

    def opened(self, it):
        if not self.merging and it is not None:
            self.pick(it)
            self.stack.setCurrentIndex(1)

    def show_gallery(self):
        self.stack.setCurrentIndex(0)

    def toggle_merge(self):
        self.merging = self.merge_toggle.isChecked()
        self.lst.setSelectionMode(QListWidget.MultiSelection if self.merging else QListWidget.SingleSelection)
        self.lst.clearSelection()
        self.merge_toggle.setText("Cancel merging" if self.merging else "Merge people")
        self.hint.setVisible(self.merging)
        self.hint.setText("Click every picture that shows the same person (they get a highlight). Then press the yellow button.")
        self.merge_state()

    def merge_ids(self):
        return [i.data(Qt.UserRole) for i in self.lst.selectedItems() if i.data(Qt.UserRole) > 0] if self.merging else []

    def merge_state(self, *_):
        ids = self.merge_ids()
        self.merge_go.setVisible(self.merging and len(ids) >= 2)
        self.merge_go.setText(f"Merge these {len(ids)} into one person")

    def merge_selected(self):
        ids = self.merge_ids()
        if len(ids) < 2:
            return
        info = {p["id"]: p["name"] for p in self.db.all("SELECT id,name FROM people")}
        # keep the one that has a name, then the one with the most faces
        keep = sorted(ids, key=lambda i: (not info.get(i), -self._faces.get(i, 0)))[0]
        names = [info[i] for i in ids if info.get(i)]
        what = f'They will become "{info[keep]}".' if info.get(keep) else "You can name them afterwards."
        if len(set(names)) > 1:
            what = f'They have different names ({", ".join(sorted(set(names)))}). They will all become "{info[keep]}".'
        if not confirm(self, "Merge people", f"Make these {len(ids)} people one person? {what}", "Merge"):
            return
        for i in ids:
            if i != keep:
                people.merge(self.db, i, keep)
        self.merge_toggle.setChecked(False); self.toggle_merge()
        self.cur = keep
        self.changed("Merged into one person.")

    # ----- one person -----
    def pick(self, it, *_):
        self.cur = it.data(Qt.UserRole) if it else None
        self.model.set_ids(self.face_ids(self.cur) if self.cur is not None else [])
        p = self.db.one("SELECT * FROM people WHERE id=?", (self.cur,)) if self.cur and self.cur > 0 else None
        self.name.setEnabled(bool(p)); self.name.setText(p["name"] if p else ("Marked unclear" if self.cur == self.UNCLEAR else ""))
        pm = it.data(AVATAR_ROLE) if it is not None else None
        if isinstance(pm, QPixmap) and not pm.isNull():
            self.avatar.setPixmap(pm.scaled(72, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            self.avatar.clear()
        sug = people.suggest_profile(self.db, p["id"]) if p else None
        self.banner.setVisible(bool(sug)); self._sug = sug
        self.q.setText("Look at the pictures. Tick the ones that are NOT this person and press 'Not this person'." if p else "")
        self.build_menu()
        self.update_buttons()

    def build_menu(self):
        m = self.more_menu; m.clear()
        real = self.cur is not None and self.cur > 0
        others = [(p["id"], self.label(p)) for p in self.db.all("SELECT id,name FROM people ORDER BY name='',name,id") if p["id"] != self.cur]
        if real:
            m.addAction("Use selected picture as profile picture", self.profile_sel)
            m.addAction("Not sure who this is (leave out)", self.unclear_sel)
            m.addAction("Split selected pictures into a new person", self.split_sel)
            sm = m.addMenu("This is the same person as...")
            for i, n in others:
                sm.addAction(n, lambda i=i: self.merge(i))
            sm.setEnabled(bool(others))
        mv = m.addMenu("Move selected pictures to...")
        mv.addAction("A new person", lambda: self.move_sel(0))
        for i, n in others:
            mv.addAction(n, lambda i=i: self.move_sel(i))

    def sel(self):
        return selected_ids(self.grid)

    def update_buttons(self, *_):
        s = bool(self.sel())
        real = self.cur is not None and self.cur > 0
        self.b_conf.setEnabled(s and real); self.b_rej.setEnabled(s and real)

    def changed(self, msg=""):
        self.note.setText(msg)
        self.win.refresh_all(skip=self)
        self.refresh()

    def rename(self):
        if self.cur and self.cur > 0:
            p = self.db.one("SELECT name FROM people WHERE id=?", (self.cur,))
            if p and p["name"] != self.name.text().strip():
                people.rename(self.db, self.cur, self.name.text()); self.changed("Saved.")

    def merge(self, t):
        if t and confirm(self, "Same person", f"Move all pictures of this person into \"{self.db.one('SELECT name FROM people WHERE id=?', (t,))['name'] or 'the other person'}\"?", "Merge"):
            people.merge(self.db, self.cur, t); self.cur = t; self.changed("Merged.")

    def confirm_sel(self):
        for f in self.sel():
            self.db.q("UPDATE faces SET state='confirmed' WHERE id=?", (f,)); self.db.log("confirm", f)
        self.db.commit(); people.reevaluate(self.db)
        p = self.db.one("SELECT profile_face FROM people WHERE id=?", (self.cur,))
        if p and not p["profile_face"] and self.sel():
            people.set_profile(self.db, self.cur, self.sel()[0])
        self.changed("Thanks. Look-alikes waiting for review were checked again using this.")

    def reject_sel(self):
        dest = None
        for f in self.sel():
            dest = people.reject(self.db, f)
        d = self.db.one("SELECT name FROM people WHERE id=?", (dest,)) if dest else None
        where = f'"{d["name"]}"' if d and d["name"] else "another group"
        self.changed(f"Moved out. It now sits in {where}; please check it there.")

    def unclear_sel(self):
        for f in self.sel():
            people.mark_unclear(self.db, f)
        self.changed("Marked unclear and left out of albums.")

    def profile_sel(self):
        s = self.sel()
        if s:
            people.set_profile(self.db, self.cur, s[0]); self.changed("Profile picture set.")

    def split_sel(self):
        s = self.sel()
        if s:
            self.cur = people.split(self.db, s); self.changed("Split into a new person.")

    def move_sel(self, t):
        ids = self.sel()
        if not ids:
            self.note.setText("Click the pictures you want to move first."); return
        if not t:
            t = people.split(self.db, ids); self.cur = t
        else:
            people.move(self.db, ids, t)
        self.changed("Moved. Pictures you move are treated as confirmed.")

    def use_suggested(self):
        people.set_profile(self.db, self.cur, self._sug); self.changed("Profile picture updated.")


class LibraryPage(Page):
    def __init__(self, win):
        super().__init__(win)
        self._building = True  # filters fire signals while being built
        self.model = PhotoModel(self.db)
        l = QVBoxLayout(self)
        l.addWidget(heading("Photos", "All your pictures. Pick a month on the left, or search by a person's name, file name or folder."))
        top = QHBoxLayout()
        self.add_b = btn("Add photos", lambda: self.win.pages["Home"].choose_and_scan(), True); self.add_b.setObjectName("bigbtn"); top.addWidget(self.add_b)
        top.addWidget(btn("Save photos", lambda: self.win.go("Export")))
        top.addWidget(btn("Other pictures (no faces)", lambda: self.win.go("Review")))
        top.addStretch(1); l.addLayout(top)
        self.next = QFrame(); self.next.setObjectName("nextcard"); nl = QHBoxLayout(self.next)
        self.next_t = QLabel(""); self.next_t.setWordWrap(True); nl.addWidget(self.next_t, 1)
        self.next_b = btn("", lambda: self._next_action()); nl.addWidget(self.next_b); l.addWidget(self.next)
        self._next_action = lambda: None
        f = QHBoxLayout()
        self.q = QLineEdit(); self.q.setPlaceholderText("Search"); self.q.setClearButtonEnabled(True); self.q.setAccessibleName("Search")
        self.q.returnPressed.connect(self.load)
        self.person = QComboBox(); self.date = QComboBox(); self.folder = QComboBox(); self.status = QComboBox()
        for c, n in ((self.person, "Person"), (self.date, "Month"), (self.folder, "Folder or collection"), (self.status, "Status")):
            c.setAccessibleName(n); c.currentIndexChanged.connect(self.load)
        self.status.addItems(["Any status", "With faces", "Set aside (no faces)", "Excluded", "In duplicate groups"])
        for w in (self.q, self.person, self.date, self.folder, self.status):
            f.addWidget(w, 2 if w is self.q else 1)
        l.addLayout(f)
        cr = QHBoxLayout()
        self.count = QLabel()
        cr.addWidget(self.count); cr.addStretch()
        self.col_c = QComboBox(); self.col_c.setAccessibleName("Collection")
        for t, s in (("New collection...", self.new_col), ("Rename", self.rename_col), ("Delete collection", self.del_col)):
            pass
        cr.addWidget(btn("New collection...", self.new_col)); cr.addWidget(btn("Rename collection", self.rename_col)); cr.addWidget(btn("Delete collection", self.del_col))
        l.addLayout(cr)
        sp = QSplitter()
        self.months = QListWidget(); self.months.setObjectName("peoplelist"); self.months.setAccessibleName("Months"); self.months.setMaximumWidth(210)
        self.months.currentRowChanged.connect(self.pick_month)
        sp.addWidget(self.months)
        self.grid = make_grid(self.model)
        self.grid.selectionModel().selectionChanged.connect(self.on_select)
        sp.addWidget(self.grid)
        side = QWidget(); sl = QVBoxLayout(side)
        self.preview = QLabel(); self.preview.setMinimumSize(280, 220); self.preview.setAlignment(Qt.AlignCenter); self.preview.setObjectName("previewcard")
        self.detail = QLabel(); self.detail.setWordWrap(True); self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        sl.addWidget(self.preview, 1); sl.addWidget(self.detail)
        r = QHBoxLayout()
        self.add_c = QComboBox(); self.add_c.setAccessibleName("Add selected photos to")
        r.addWidget(self.add_c); r.addWidget(btn("Add selected", self.add_to_col)); sl.addLayout(r)
        self.rm_b = btn("Remove selected from this collection", self.rm_from_col); sl.addWidget(self.rm_b)
        sl.addWidget(btn("Hide selected from the app", self.hide, tip="Nothing is deleted. Restore them under Privacy."))
        self.board_sel = btn("Make a vision board from selected", lambda: self.board(True), True)
        self.board_all = btn("Make a vision board from all shown", lambda: self.board(False))
        sl.addWidget(self.board_sel); sl.addWidget(self.board_all)
        sp.addWidget(side); sp.setStretchFactor(0, 0); sp.setStretchFactor(1, 4); sp.setStretchFactor(2, 2)
        l.addWidget(sp, 1)
        self.empty = empty_state("")
        l.addWidget(self.empty)
        self._building = False

    def refresh(self):
        self._building = True
        keep = [c.currentData() for c in (self.person, self.date, self.folder)]
        for c in (self.person, self.date, self.folder, self.add_c):
            c.blockSignals(True); c.clear()
        self.person.addItem("Anyone", None)
        for p in self.db.all("SELECT id,name FROM people WHERE name!='' ORDER BY name"):
            self.person.addItem(p["name"], p["id"])
        self.date.addItem("Any date", None)
        for r in self.db.all(f"SELECT DISTINCT substr(taken,1,7) m FROM photos p WHERE {VISIBLE} AND taken IS NOT NULL ORDER BY m DESC"):
            self.date.addItem(r["m"], r["m"])
        self.folder.addItem("All folders", None)
        dirs = sorted({os.path.dirname(r["path"]) for r in self.db.all(f"SELECT path FROM photos p WHERE {VISIBLE}")})[:300]
        for d in dirs:
            self.folder.addItem(d, ("dir", d))
        for c in self.db.all("SELECT id,name FROM collections ORDER BY name"):
            self.folder.addItem("Collection: " + c["name"], ("col", c["id"])); self.add_c.addItem(c["name"], c["id"])
        for c, k in zip((self.person, self.date, self.folder), keep):
            i = c.findData(k)
            c.setCurrentIndex(max(0, i))
        for c in (self.person, self.date, self.folder, self.add_c):
            c.blockSignals(False)
        self._building = False
        self.fill_months()
        self.fill_next()
        self.load()

    MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]

    def fill_months(self):
        want = self.date.currentData()
        self.months.blockSignals(True); self.months.clear()
        total = self.db.one(f"SELECT COUNT(*) c FROM photos p WHERE {VISIBLE}")["c"]
        it = QListWidgetItem(f"All photos  ({total:,})"); it.setData(Qt.UserRole, None); self.months.addItem(it)
        for r in self.db.all(f"SELECT substr(taken,1,7) m, COUNT(*) n FROM photos p WHERE {VISIBLE} AND taken IS NOT NULL GROUP BY m ORDER BY m DESC"):
            try:
                y, m = r["m"].split("-"); label = f"{self.MONTHS[int(m) - 1]} {y}"
            except Exception:
                label = r["m"]
            it = QListWidgetItem(f"{label}  ({r['n']:,})"); it.setData(Qt.UserRole, r["m"]); self.months.addItem(it)
        nd = self.db.one(f"SELECT COUNT(*) c FROM photos p WHERE {VISIBLE} AND taken IS NULL")["c"]
        if nd:
            it = QListWidgetItem(f"No date  ({nd:,})"); it.setData(Qt.UserRole, "none"); self.months.addItem(it)
        row = 0
        for i in range(self.months.count()):
            if self.months.item(i).data(Qt.UserRole) == want:
                row = i; break
        self.months.setCurrentRow(row)
        self.months.blockSignals(False)

    def pick_month(self, row):
        if self._building or row < 0:
            return
        key = self.months.item(row).data(Qt.UserRole)
        i = self.date.findData(key)
        if key == "none" and i < 0:
            self.date.addItem("No date", "none"); i = self.date.findData("none")
        self.date.setCurrentIndex(max(0, i))  # fires load()

    def fill_next(self):
        total = self.db.one(f"SELECT COUNT(*) c FROM photos p WHERE {VISIBLE}")["c"]
        unnamed = self.db.one("SELECT COUNT(DISTINCT pe.id) c FROM people pe JOIN faces f ON f.person_id=pe.id JOIN photos p ON p.id=f.photo_id "
                              f"WHERE pe.name='' AND f.state IN ('auto','confirmed') AND p.decision='include' AND {VISIBLE}")["c"]
        unsure = self.db.one(f"SELECT COUNT(*) c FROM faces f JOIN photos p ON p.id=f.photo_id WHERE f.state='uncertain' AND p.decision='include' AND {VISIBLE}")["c"]
        if not total:
            self.next_t.setText("<b>Start here.</b> Add the folder with your pictures. The app finds the faces and sorts them for you."); self.next_b.setText("Add photos")
            self._next_action = lambda: self.win.pages["Home"].choose_and_scan()
        elif unsure:
            self.next_t.setText(f"<b>{unsure:,} faces need a quick Yes or No.</b> The app is not sure it got them right."); self.next_b.setText("Answer now")
            self._next_action = lambda: self.win.pages["People"].quick()
        elif unnamed:
            self.next_t.setText(f"<b>{unnamed:,} people are waiting for a name.</b> It takes a few seconds each."); self.next_b.setText("Name people")
            self._next_action = lambda: self.win.pages["People"].quick()
        self.next.setVisible(not total or bool(unsure) or bool(unnamed))

    def where(self):
        w, a, join = [VISIBLE], [], ""
        t = self.q.text().strip()
        if t:
            w.append("(p.path LIKE ? OR p.id IN (SELECT f.photo_id FROM faces f JOIN people pe ON pe.id=f.person_id WHERE pe.name LIKE ? AND f.state IN ('auto','confirmed')))")
            a += [f"%{t}%", f"%{t}%"]
        if self.person.currentData():
            w.append("p.id IN (SELECT f.photo_id FROM faces f WHERE f.person_id=? AND f.state IN ('auto','confirmed'))"); a.append(self.person.currentData())
        if self.date.currentData() == "none":
            w.append("p.taken IS NULL")
        elif self.date.currentData():
            w.append("p.taken LIKE ?"); a.append(self.date.currentData() + "%")
        fd = self.folder.currentData()
        if fd and fd[0] == "dir":
            w.append("p.path LIKE ?"); a.append(fd[1] + os.sep + "%")
        elif fd and fd[0] == "col":
            w.append("p.id IN (SELECT photo_id FROM collection_photos WHERE collection_id=?)"); a.append(fd[1])
        s = self.status.currentText()
        if s == "With faces": w.append("p.decision='include'")
        elif s.startswith("Set aside"): w.append("p.decision='other'")
        elif s == "Excluded": w.append("p.decision='exclude'")
        elif s == "In duplicate groups": w.append("p.id IN (SELECT photo_id FROM dupgroups)")
        return " AND ".join(w), a

    def load(self, *_):
        if self._building:
            return
        w, a = self.where()
        ids = [r["id"] for r in self.db.all(f"SELECT p.id FROM photos p WHERE {w} ORDER BY p.taken IS NULL, p.taken DESC, p.path", a)]
        self.model.set_ids(ids)
        self.count.setText(f"{len(ids)} photos")
        total = self.db.one(f"SELECT COUNT(*) c FROM photos p WHERE {VISIBLE}")["c"]
        self.empty.setVisible(not ids)
        self.empty.setText("No photos yet. Choose a folder and scan it first." if not total else "No photos match. Clear a filter to see more.")
        self.rm_b.setVisible(bool(self.folder.currentData() and self.folder.currentData()[0] == "col"))
        self.on_select()

    def sel(self):
        return selected_ids(self.grid)

    def on_select(self, *_):
        ids = self.sel()
        self.board_sel.setEnabled(bool(ids)); self.board_all.setEnabled(self.model.rowCount() > 0)
        if not ids:
            self.preview.clear(); self.preview.setText("Pick a photo on the left\nto see it here"); self.detail.setText(""); return
        pid = ids[-1]
        try:
            self.preview.setPixmap(QPixmap(preview_path(self.db, pid)).scaled(self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        except Exception:
            self.preview.setText("Could not open this photo.")
        p = self.db.one("SELECT * FROM photos WHERE id=?", (pid,))
        ppl = ", ".join(r["name"] or "Unnamed" for r in self.db.all("SELECT DISTINCT pe.name FROM people pe JOIN faces f ON f.person_id=pe.id WHERE f.photo_id=? AND f.state IN ('auto','confirmed')", (pid,)))
        self.detail.setText(f"<b>{os.path.basename(p['path'])}</b><br>{p['width']}x{p['height']}, {p['size'] / 1e6:.1f} MB<br>Date: {p['taken'] or 'unknown'}<br>People: {ppl or 'none'}<br>{p['path']}")

    def new_col(self):
        n, ok = QInputDialog.getText(self, "New collection", "Name:")
        if ok and n.strip():
            try:
                cid = self.db.q("INSERT INTO collections(name) VALUES(?)", (n.strip(),)).lastrowid
            except Exception:
                error(self, "Name in use", "A collection with that name already exists."); return
            for pid in self.sel():
                self.db.q("INSERT OR IGNORE INTO collection_photos VALUES(?,?)", (cid, pid))
            self.db.commit(); self.win.refresh_all()

    def cur_col(self):
        fd = self.folder.currentData()
        return fd[1] if fd and fd[0] == "col" else None

    def rename_col(self):
        c = self.cur_col()
        if not c:
            info(self, "Collections", "Choose a collection in the folder list first."); return
        n, ok = QInputDialog.getText(self, "Rename collection", "New name:")
        if ok and n.strip():
            self.db.q("UPDATE collections SET name=? WHERE id=?", (n.strip(), c)); self.db.commit(); self.win.refresh_all()

    def del_col(self):
        c = self.cur_col()
        if c and confirm(self, "Delete collection", "Delete this collection? The photos stay where they are.", "Delete"):
            self.db.q("DELETE FROM collections WHERE id=?", (c,)); self.db.q("DELETE FROM collection_photos WHERE collection_id=?", (c,)); self.db.commit(); self.win.refresh_all()

    def add_to_col(self):
        c = self.add_c.currentData()
        if not c:
            info(self, "Collections", "Create a collection first."); return
        for pid in self.sel():
            self.db.q("INSERT OR IGNORE INTO collection_photos VALUES(?,?)", (c, pid))
        self.db.commit(); self.win.statusBar().showMessage("Added.", 4000)

    def rm_from_col(self):
        c = self.cur_col()
        for pid in self.sel():
            self.db.q("DELETE FROM collection_photos WHERE collection_id=? AND photo_id=?", (c, pid))
        self.db.commit(); self.load()

    def hide(self):
        ids = self.sel()
        if ids and confirm(self, "Hide photos", f"Hide {len(ids)} photos from the app? Files are not touched. You can restore them under Privacy.", "Hide"):
            self.db.con.executemany("UPDATE photos SET hidden=1 WHERE id=?", [(i,) for i in ids]); self.db.commit(); review.recompute(self.db); self.win.refresh_all()

    def board(self, selected):
        ids = self.sel() if selected else self.model.ids
        if ids:
            self.win.make_board(list(ids))

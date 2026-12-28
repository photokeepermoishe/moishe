"""Export and Privacy pages."""
import csv, os, shutil, webbrowser
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QLabel, QRadioButton, QCheckBox, QLineEdit, QFileDialog, QTreeWidget, QTreeWidgetItem,
                               QTableWidget, QTableWidgetItem, QComboBox, QProgressBar, QListWidget, QListWidgetItem, QButtonGroup, QWidget, QPlainTextEdit, QFrame)
from .. import export, review, people, backup
from ..paths import data_dir, sub
from .common import *
from .pages_a import Page, btn
from .. import updater
from ..version import VERSION


class ExportPage(Page):
    def __init__(self, win):
        super().__init__(win)
        self.plan = None
        self.job = None
        self.stop = False
        l = QVBoxLayout(self)
        l.addWidget(heading("Export", "Named people become folders under People, collections under Collections. You see every folder before anything is written."))
        self.copy_r = QRadioButton("Export an organized copy. My original folders stay exactly as they are."); self.copy_r.setChecked(True)
        self.move_r = QRadioButton("Organize my originals. Move the original files into these folders.")
        g = QButtonGroup(self); g.addButton(self.copy_r); g.addButton(self.move_r)
        self.copy_r.toggled.connect(self.invalidate)
        self.inc_p = QCheckBox("People albums"); self.inc_p.setChecked(True)
        self.inc_c = QCheckBox("Collections"); self.inc_c.setChecked(True)
        self.inc_o = QCheckBox("Other pictures (no faces)"); self.inc_o.setChecked(True)
        for c in (self.inc_p, self.inc_c, self.inc_o):
            c.toggled.connect(self.invalidate)
        for w in (self.copy_r, self.move_r):
            l.addWidget(w)
        r = QHBoxLayout(); r.addWidget(self.inc_p); r.addWidget(self.inc_c); r.addWidget(self.inc_o); r.addStretch(); l.addLayout(r)
        d = QHBoxLayout()
        self.dest = QLineEdit(); self.dest.setPlaceholderText("Where to save"); self.dest.setAccessibleName("Destination folder"); self.dest.textChanged.connect(self.invalidate)
        d.addWidget(self.dest, 1); d.addWidget(btn("Choose...", self.choose)); d.addWidget(btn("Preview folders", self.preview, True)); l.addLayout(d)
        self.summary = QLabel(); self.summary.setWordWrap(True); l.addWidget(self.summary)
        self.tree = QTreeWidget(); self.tree.setHeaderLabels(["Folder", "Photos", "Renamed to avoid a clash"]); self.tree.setAccessibleName("Folder preview")
        l.addWidget(self.tree, 1)
        self.shared = QTableWidget(0, 2); self.shared.setHorizontalHeaderLabels(["Photo in several folders", "Move the original to"]); self.shared.horizontalHeader().setStretchLastSection(True)
        self.shared.setMaximumHeight(130); self.shared.hide(); l.addWidget(self.shared)
        a = QHBoxLayout()
        self.go_b = btn("Start export", self.start, True); self.go_b.setEnabled(False)
        self.stop_b = btn("Pause", self.do_stop); self.stop_b.setEnabled(False)
        self.resume_b = btn("Resume", self.resume); self.undo_b = btn("Undo / restore", self.undo)
        self.cat_b = btn("Save portable catalog...", self.catalog)
        for w in (self.go_b, self.stop_b, self.resume_b, self.undo_b, self.cat_b):
            a.addWidget(w)
        a.addStretch(); l.addLayout(a)
        self.bar = QProgressBar(); l.addWidget(self.bar)
        l.addWidget(QLabel("Earlier exports"))
        self.jobs = QListWidget(); self.jobs.setMaximumHeight(110); self.jobs.currentItemChanged.connect(self.upd); l.addWidget(self.jobs)

    def refresh(self):
        ids = export.recover_interrupted(self.db) if not self.job else []
        self.jobs.clear()
        for j in self.db.all("SELECT * FROM jobs ORDER BY id DESC LIMIT 30"):
            n = self.db.one("SELECT COUNT(*) c, SUM(state='done') d FROM ops WHERE job_id=?", (j["id"],))
            it = QListWidgetItem(f"#{j['id']}  {j['created']}  {'copy' if j['mode'] == 'copy' else 'move'} to {j['dest']}  [{j['state']}, {n['d'] or 0}/{n['c']} files]")
            it.setData(Qt.UserRole, j["id"]); self.jobs.addItem(it)
        if self.jobs.count():
            self.jobs.setCurrentRow(0)
        self.upd()

    def mode(self):
        return "copy" if self.copy_r.isChecked() else "move"

    def choose(self):
        d = QFileDialog.getExistingDirectory(self, "Choose where to save")
        if d:
            self.dest.setText(os.path.normpath(d))

    def invalidate(self, *_):
        self.plan = None; self.go_b.setEnabled(False)

    def preview(self):
        dest = self.dest.text().strip()
        if not dest:
            info(self, "Destination", "Choose where to save first."); return
        roots = [r["path"] for r in self.db.all("SELECT path FROM roots")]
        nd = os.path.normcase(os.path.abspath(dest))
        if self.mode() == "copy" and any(nd.startswith(os.path.normcase(os.path.abspath(r))) for r in roots):
            error(self, "Choose another place", "The copy would land inside your photo folders and be scanned as duplicates. Pick a folder outside them."); return
        self.plan = export.build_plan(self.db, dest, self.mode(), self.primary(), self.inc_p.isChecked(), self.inc_c.isChecked(), self.inc_o.isChecked())
        p = self.plan
        self.tree.clear()
        for d, n in sorted(p["folders"].items()):
            ren = ", ".join(o["rel"].split(os.sep)[-1] for o in p["ops"] if os.path.dirname(o["rel"]) == d and o["renamed"])
            QTreeWidgetItem(self.tree, [d, str(n), ren or "none"])
        for i in range(3):
            self.tree.resizeColumnToContents(i)
        self.fill_shared()
        if not p["ops"]:
            self.summary.setText("Nothing to export yet. Name a person in People, or put photos in a collection."); self.go_b.setEnabled(False); return
        free = export.free_space(dest)
        mb = p["bytes"] / 1e6
        if self.mode() == "copy":
            ok = p["bytes"] * 1.02 < free
            self.summary.setText(f"{len(p['ops'])} files into {len(p['folders'])} folders. Extra storage needed: about {mb:,.0f} MB (a photo in two folders is copied twice). Free space there: {free / 1e6:,.0f} MB." + ("" if ok else " Not enough free space."))
            self.go_b.setEnabled(ok)
        else:
            self.summary.setText(f"{len(p['ops'])} originals will be moved into {len(p['folders'])} folders. Almost no extra space is used on the same drive. Existing files are never overwritten, and every move is recorded so it can be undone.")
            self.go_b.setEnabled(True)

    def primary(self):
        return {self.shared.item(r, 0).data(Qt.UserRole): self.shared.cellWidget(r, 1).currentText() for r in range(self.shared.rowCount())}

    def fill_shared(self):
        self.shared.setRowCount(0)
        if self.mode() != "move" or not self.plan["shared"]:
            self.shared.hide(); return
        full = export.build_plan(self.db, self.dest.text().strip(), "copy", None, self.inc_p.isChecked(), self.inc_c.isChecked(), self.inc_o.isChecked())
        self.shared.show()
        for pid in self.plan["shared"]:
            opts = [os.path.dirname(o["rel"]) for o in full["ops"] if o["photo_id"] == pid]
            r = self.shared.rowCount(); self.shared.insertRow(r)
            it = QTableWidgetItem(os.path.basename(self.db.one("SELECT path FROM photos WHERE id=?", (pid,))["path"])); it.setData(Qt.UserRole, pid)
            self.shared.setItem(r, 0, it)
            c = QComboBox(); c.addItems(opts)
            cur = [os.path.dirname(o["rel"]) for o in self.plan["ops"] if o["photo_id"] == pid]
            c.setCurrentText(cur[0] if cur else opts[0]); c.currentIndexChanged.connect(self.invalidate)
            self.shared.setCellWidget(r, 1, c)

    def start(self):
        if not self.plan or not self.plan["ops"]:
            return
        if self.mode() == "move" and not confirm(self, "Move original files", f"This will MOVE {len(self.plan['ops'])} of your original photos into new folders under:\n{self.dest.text()}\n\nNothing is overwritten, a record is kept, and you can undo it afterwards. Continue?", "Move originals"):
            return
        jid = export.start_job(self.db, self.plan, self.mode(), self.dest.text().strip())
        self.run(jid)

    def run(self, jid):
        self.stop = False
        self.job_id = jid
        self.go_b.setEnabled(False); self.stop_b.setEnabled(True)
        self.job = Job(lambda prog: export.run_job(self.db, jid, prog, lambda: self.stop), self)
        self.job.progress.connect(lambda d, t: (self.bar.setMaximum(t), self.bar.setValue(d)))
        self.job.done.connect(self.finished)
        self.job.failed.connect(lambda m: (setattr(self, "job", None), error(self, "Export stopped", m + "\n\nProgress is saved. You can resume or undo.")))
        self.job.start()

    def finished(self, state):
        self.job = None
        self.stop_b.setEnabled(False)
        self.write_record(self.job_id)
        self.win.statusBar().showMessage(f"Export {state}", 6000)
        self.refresh(); self.win.refresh_all(skip=self)
        if state == "needs attention":
            info(self, "Some files were skipped", "A few files could not be copied or moved. Press Resume to retry them. Details are in the change record.")

    def write_record(self, jid):
        j = self.db.one("SELECT * FROM jobs WHERE id=?", (jid,))
        try:
            os.makedirs(j["dest"], exist_ok=True)
            with open(os.path.join(j["dest"], f"PhotoKeeper-change-record-{jid}.csv"), "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f); w.writerow(["from", "to", "state"])
                for o in self.db.all("SELECT src,dst,state FROM ops WHERE job_id=?", (jid,)):
                    w.writerow([("'" + o["src"]) if o["src"][:1] in "=+-@" else o["src"], o["dst"], o["state"]])
        except OSError:
            pass

    def do_stop(self):
        self.stop = True

    def sel_job(self):
        it = self.jobs.currentItem()
        return self.db.one("SELECT * FROM jobs WHERE id=?", (it.data(Qt.UserRole),)) if it else None

    def upd(self, *_):
        j = self.sel_job()
        busy = self.job is not None
        self.resume_b.setEnabled(bool(j) and j["state"] in ("interrupted", "needs attention") and not busy)
        self.undo_b.setEnabled(bool(j) and j["state"] in ("finished", "interrupted", "needs attention", "restore incomplete") and not busy)
        self.undo_b.setText("Undo and restore my originals" if j and j["mode"] == "move" else "Undo and remove the copies")

    def resume(self):
        j = self.sel_job()
        if j:
            self.run(j["id"])

    def undo(self):
        j = self.sel_job()
        if not j:
            return
        what = "move the original files back to where they were" if j["mode"] == "move" else "delete the copies this export made (only files it created, and only if unchanged)"
        if confirm(self, "Undo export", f"This will {what}. Continue?", "Undo"):
            self.job = Job(lambda prog: export.undo_job(self.db, j["id"], prog), self)
            self.job.progress.connect(lambda d, t: (self.bar.setMaximum(max(t, 1)), self.bar.setValue(d)))
            self.job.done.connect(lambda probs: (setattr(self, "job", None), self.refresh(), self.win.refresh_all(skip=self),
                                                 info(self, "Undo finished", "Everything was restored." if not probs else "Some files could not be restored:\n" + "\n".join(probs[:10]))))
            self.job.failed.connect(lambda m: (setattr(self, "job", None), error(self, "Undo stopped", m)))
            self.job.start()

    def catalog(self):
        d = QFileDialog.getExistingDirectory(self, "Save the catalog into a folder")
        if d:
            export.write_catalog(self.db, os.path.join(d, "PhotoKeeper-catalog"))
            info(self, "Catalog saved", "Saved catalog.json and photos.csv. They hold names and labels only, not face measurements.")


class PrivacyPage(Page):
    def __init__(self, win):
        super().__init__(win)
        l = QVBoxLayout(self)
        l.addWidget(heading("Privacy and your data"))
        t = QLabel(
            "<b>Everything runs on this computer.</b> Photos are read from your folders and analysed here. Nothing is uploaded, there is no account, "
            "and your photos and face data are never used to train AI models.<br><br>"
            "<b>What the app stores</b> (separately from your photos): names, review decisions, groups and settings in a catalog database; small preview "
            "pictures; and numbers that describe each face (they cannot be turned back into a picture, but treat them as private).<br><br>"
            "<b>Your photos</b> are changed only when you choose Organize my originals in Export, which keeps a record and can be undone.")
        t.setWordWrap(True); t.setTextFormat(Qt.RichText); l.addWidget(t)
        self.where = QLabel(); self.where.setTextInteractionFlags(Qt.TextSelectableByMouse); l.addWidget(self.where)
        self.model_l = QLabel(); self.model_l.setWordWrap(True); l.addWidget(self.model_l)
        r = QHBoxLayout()
        r.addWidget(btn("Open data folder", lambda: webbrowser.open(str(data_dir()))))
        r.addWidget(btn("Bring back hidden photos", self.unhide))
        r.addWidget(btn("Clear preview cache", self.clear_cache))
        r.addStretch(); l.addLayout(r)
        r2 = QHBoxLayout()
        r2.addWidget(btn("Delete face data...", self.del_faces)); r2.addWidget(btn("Delete all app data...", self.del_all)); r2.addStretch()
        l.addLayout(r2)
        l.addWidget(QLabel("Deleting app data never touches your photos."))
        l.addStretch()

    def refresh(self):
        self.where.setText(f"App data folder: {data_dir()}")
        self.model_l.setText("Face models: installed." if self.win.engine else "Face models: not installed. Run tools\\fetch_models.py before building, or place the two .onnx files in the models folder.")

    def unhide(self):
        self.db.q("UPDATE photos SET hidden=0 WHERE hidden=1 AND root_id IN (SELECT id FROM roots)"); self.db.commit(); review.recompute(self.db); self.win.refresh_all()

    def clear_cache(self):
        for n in ("previews", "faces"):
            shutil.rmtree(sub(n), ignore_errors=True)
        info(self, "Done", "Previews will be made again when needed.")

    def safe_backup(self, why):
        try:
            backup.make(self.db, why)
        except Exception as e:
            log_error(f"backup {why}: {e}")

    def del_faces(self):
        if confirm(self, "Delete face data", "Delete all face groups, names and corrections? Review decisions and collections stay. A new scan will find faces again.", "Delete face data"):
            self.safe_backup("before-delete-faces")
            for t in ("faces", "people", "rejected", "seeds", "not_same"):
                self.db.q(f"DELETE FROM {t}")
            self.db.q("UPDATE photos SET stage=0"); self.db.commit()
            shutil.rmtree(sub("faces"), ignore_errors=True)
            self.win.refresh_all()

    def del_all(self):
        if confirm(self, "Delete all app data", "Delete everything the app has saved: folders list, decisions, people, collections, boards and previews? Your photos are not touched.", "Delete everything"):
            self.safe_backup("before-delete-all")
            for t in ("seeds", "not_same", "roots", "excluded_dirs", "photos", "flags", "dupgroups", "people", "faces", "rejected", "corrections", "collections", "collection_photos", "boards", "jobs", "ops"):
                self.db.q(f"DELETE FROM {t}")
            self.db.commit()
            for n in ("previews", "faces", "thumbs"):
                shutil.rmtree(sub(n), ignore_errors=True)
            self.win.refresh_all()


class SettingsPage(Page):
    """Everyday options in plain words. Changing a choice applies at once."""
    DETAIL = [("Fast: quickest, may miss tiny faces", "fast"), ("Balanced (recommended)", "balanced"), ("Best: slower, finds small and distant faces", "best")]
    SMALL = [("Strict (4%): flag most distant faces", "4"), ("Normal (1.5%)", "1.5"), ("Relaxed (0.8%): accept small faces in group photos", "0.8")]
    BLUR = [("Flag fewer photos", "0.6"), ("Normal", "1.0"), ("Flag more photos", "1.5")]
    MATCH = [("Careful: ask me more often", "0.05"), ("Balanced", "0"), ("Loose: group more faces automatically", "-0.04")]

    def __init__(self, win):
        super().__init__(win)
        l = QVBoxLayout(self)
        l.addWidget(heading("Settings", "You normally do not need to change anything here. Your photos are never changed."))
        links = QHBoxLayout()
        links.addWidget(btn("Privacy and your data", lambda: self.win.go("Privacy")))
        links.addWidget(btn("Help: how to use the app", lambda: self.win.go("Help")))
        links.addStretch(1); l.addLayout(links)
        self.combos = {}
        self.adv = QWidget(); al = QVBoxLayout(self.adv); al.setContentsMargins(0, 0, 0, 0)
        for key, title, hint, opts, default in (
                ("scan_quality", "Scan detail", "Used the next time you scan. Best looks harder for faces in big group photos. Photos already scanned keep their result; to redo them, press Re-scan below.", self.DETAIL, "balanced"),
                ("small_face_pct", "Smallest face to count", "A face narrower than this share of the photo is flagged \"Small face\". Group photos with people far away need Relaxed.", self.SMALL, "1.5"),
                ("blur_factor", "Blur check", "How easily a photo is called blurry.", self.BLUR, "1.0"),
                ("match_offset", "Face matching", "How sure the app must be before it puts a face in a person's group. Uncertain faces always wait for you.", self.MATCH, "0")):
            box = QFrame(); box.setObjectName("statuscard"); bl = QVBoxLayout(box)
            t = QLabel(title); t.setObjectName("settingtitle"); h = QLabel(hint); h.setObjectName("muted"); h.setWordWrap(True)
            c = QComboBox(); c.setAccessibleName(title)
            for label, val in opts:
                c.addItem(label, val)
            cur = self.db.get(key, default)
            c.setCurrentIndex(max(0, [v for _, v in opts].index(cur) if cur in [v for _, v in opts] else 1))
            c.currentIndexChanged.connect(lambda _i, k=key, cb=c: self.changed(k, cb.currentData()))
            bl.addWidget(t); bl.addWidget(h); bl.addWidget(c); al.addWidget(box); self.combos[key] = c
        self.adv.hide()
        tog = QPushButton("Show advanced options (most people never need these)"); tog.setObjectName("link"); tog.setCheckable(True)
        tog.toggled.connect(lambda v: (self.adv.setVisible(v), tog.setText("Hide advanced options" if v else "Show advanced options (most people never need these)")))
        box = QFrame(); box.setObjectName("statuscard"); bl = QVBoxLayout(box)
        t = QLabel("Updates"); t.setObjectName("settingtitle"); bl.addWidget(t)
        self.auto = QCheckBox("Check for a new version when the app starts (contacts github.com only; sends nothing about you or your photos)")
        self.auto.setChecked(self.db.get("auto_update", "1") == "1")
        self.auto.toggled.connect(lambda v: self.db.set("auto_update", "1" if v else "0"))
        r = QHBoxLayout(); r.addWidget(btn("Check for updates now", lambda: self.win.check_updates(True))); r.addWidget(QLabel(f"You have version {VERSION}")); r.addStretch()
        bl.addWidget(self.auto); bl.addLayout(r); l.addWidget(box)
        sp = QFrame(); sp.setObjectName("statuscard"); spl = QVBoxLayout(sp)
        st = QLabel("Scan speed"); st.setObjectName("settingtitle"); spl.addWidget(st)
        sh = QLabel("Gentle keeps an older computer smooth while photos are scanned: the scan uses little power, runs in the background and rests between photos. It takes longer. Fast uses the whole computer.")
        sh.setObjectName("muted"); sh.setWordWrap(True); spl.addWidget(sh)
        self.speed = QComboBox(); self.speed.setAccessibleName("Scan speed")
        for label, key in (("Gentle (recommended): slow and smooth", "gentle"), ("Normal", "normal"), ("Fast: uses the whole computer", "fast")):
            self.speed.addItem(label, key)
        self.speed.setCurrentIndex(max(0, self.speed.findData(self.db.get("scan_speed", "gentle"))))
        self.speed.currentIndexChanged.connect(lambda _=0: (self.db.set("scan_speed", self.speed.currentData()), self.note.setText("Saved. Close and open the app again for the new speed.")))
        spl.addWidget(self.speed); l.addWidget(sp)
        bk = QFrame(); bk.setObjectName("statuscard"); kl = QVBoxLayout(bk)
        bt = QLabel("Backups of your names and choices"); bt.setObjectName("settingtitle"); kl.addWidget(bt)
        bh = QLabel("The app saves a backup automatically once a day and before every update, re-scan or delete. Your photos are never copied or changed. If something goes wrong, pick a backup and restore it.")
        bh.setObjectName("muted"); bh.setWordWrap(True); kl.addWidget(bh)
        self.bk_list = QComboBox(); self.bk_list.setAccessibleName("Backups"); kl.addWidget(self.bk_list)
        br = QHBoxLayout(); br.addWidget(btn("Back up now", self.backup_now)); br.addWidget(btn("Restore the selected backup...", self.restore_backup)); br.addStretch(); kl.addLayout(br)
        l.addWidget(bk)
        self.fill_backups()
        self.note = QLabel(""); self.note.setObjectName("muted"); l.addWidget(self.note)
        l.addWidget(tog, 0, Qt.AlignLeft); l.addWidget(self.adv)
        l.addWidget(btn("Re-scan all photos with the current detail", self.rescan), 0, Qt.AlignLeft)
        l.addStretch()

    def fill_backups(self):
        self.bk_list.clear()
        for path, when, reason, ppl, photos in backup.listing():
            why = {"daily": "automatic", "before-update": "before an update", "before-rescan": "before a re-scan", "manual": "made by you",
                   "before-restore": "before a restore", "before-delete-faces": "before deleting faces", "before-delete-all": "before deleting everything"}.get(reason, reason)
            self.bk_list.addItem(f"{when}  ({why}): {ppl} named people, {photos} photos", str(path))
        if not self.bk_list.count():
            self.bk_list.addItem("No backups yet")

    def backup_now(self):
        backup.make(self.db, "manual"); self.fill_backups(); self.note.setText("Backup saved.")

    def restore_backup(self):
        path = self.bk_list.currentData()
        if not path:
            return
        if confirm(self, "Restore backup", "Go back to the names, people and choices saved in this backup? What you have now is saved as a backup first, so you can undo this. Your photos are not touched.", "Restore"):
            try:
                backup.restore(self.db, path)
            except Exception as e:
                self.note.setText(f"Could not restore: {e}"); return
            self.fill_backups(); self.win.refresh_all(); self.note.setText("Restored. Everything is back as it was in that backup.")

    def rescan(self):
        if confirm(self, "Re-scan everything", "Analyse every photo again with the current scan detail? Names you gave to people and your include/exclude choices are kept where possible, but face groups are rebuilt. It can take a while.", "Re-scan"):
            try:
                backup.make(self.db, "before-rescan")
            except Exception as e:
                log_error(f"backup before-rescan: {e}")
            people.keep_seeds(self.db)
            self.db.q("UPDATE photos SET stage=0"); self.db.q("DELETE FROM faces WHERE state='auto'"); self.db.commit()
            self.win.go("Import"); self.win.pages["Import"].start()

    def changed(self, key, val):
        self.db.set(key, val)
        review.recompute(self.db)
        if key == "scan_quality":
            self.note.setText("Saved. It applies to the next scan.")
            return
        if key == "match_offset":
            people.reevaluate(self.db)
        self.win.refresh_all()
        self.note.setText("Saved. Review and People were refreshed with the new setting.")


class HelpPage(Page):
    STEPS = [("1", "#16b2a0", "Add your photos", "Open Add photos, press Add folder and pick a folder of photos. Start with a small one, about 50 to 100 photos."),
             ("2", "#2d9cdb", "Scan", "Press Scan. Watch the numbers and the progress bar. You can pause, stop, or use other screens meanwhile."),
             ("3", "#7c5cff", "Say who is who", "Open People and press Quick naming. The app already grouped the faces. Type a name for each person and answer only the yes/no questions about faces it is not sure of. Pictures without faces are set aside in Other pictures."),
             ("4", "#27ae60", "Save", "Open Save photos. Pick a folder, press Preview folders, then Start export. By default your originals stay untouched and copies are made."),
             ("5", "#ff5d8f", "Make a vision board", "Open All photos, select photos, press Make a vision board. Drag, resize and add text, then export as an image or PDF.")]

    def __init__(self, win):
        super().__init__(win)
        l = QVBoxLayout(self)
        l.addWidget(heading("Start here", "Easy steps. Everything stays on this computer."))
        for n, col, title, text in self.STEPS:
            row = QFrame(); row.setObjectName("statuscard"); rl = QHBoxLayout(row)
            badge = QLabel(n); badge.setFixedSize(44, 44); badge.setAlignment(Qt.AlignCenter)
            badge.setStyleSheet(f"background: {col}; color: white; font-size: 22px; font-weight: 800; border-radius: 22px;")
            tl = QVBoxLayout(); a = QLabel(title); a.setObjectName("settingtitle"); b = QLabel(text); b.setWordWrap(True); b.setObjectName("muted")
            tl.addWidget(a); tl.addWidget(b); rl.addWidget(badge); rl.addLayout(tl, 1); l.addWidget(row)
        tips = QLabel("<b>Good to know:</b> photos marked \"Small face\" or \"Blurry\" are only suggestions. Change how strict the app is in <b>Settings</b>. "
                      "Nothing is deleted or moved unless you choose it. Delete app data in <b>Privacy</b> at any time.")
        tips.setWordWrap(True); tips.setObjectName("note"); l.addWidget(tips)
        l.addStretch()


class HomePage(Page):
    """One screen that says what to do next. Each step shows its status and a single button."""
    def __init__(self, win):
        super().__init__(win)
        l = QVBoxLayout(self)
        l.addWidget(heading("Welcome", "Three easy steps. Everything stays on this computer."))
        self.next = QFrame(); self.next.setObjectName("nextcard"); nl = QVBoxLayout(self.next)
        self.next_t = QLabel(); self.next_t.setObjectName("nexttitle"); self.next_t.setWordWrap(True)
        self.next_s = QLabel(); self.next_s.setWordWrap(True); self.next_s.setObjectName("nextsub")
        self.next_b = QPushButton(); self.next_b.setObjectName("bigbtn"); self.next_b.setCursor(Qt.PointingHandCursor)
        nl.addWidget(self.next_t); nl.addWidget(self.next_s); nl.addWidget(self.next_b, 0, Qt.AlignLeft)
        l.addWidget(self.next)
        self.rows = []; self.go_page = {}; self.action = lambda: None
        self.next_b.clicked.connect(lambda: self.action())
        for i, (num, col, title) in enumerate((("1", "#16b2a0", "Add your photos"), ("2", "#7c5cff", "Say who is who"), ("3", "#27ae60", "Save and organize"))):
            row = QFrame(); row.setObjectName("statuscard"); rl = QHBoxLayout(row)
            badge = QLabel(num); badge.setFixedSize(40, 40); badge.setAlignment(Qt.AlignCenter)
            tl = QVBoxLayout(); t = QLabel(title); t.setObjectName("settingtitle"); st = QLabel(); st.setObjectName("muted"); st.setWordWrap(True)
            tl.addWidget(t); tl.addWidget(st)
            go = QPushButton("Open"); go.setMinimumWidth(110)
            go.clicked.connect(lambda _=False, k=i: self.win.go(self.go_page[k]))
            rl.addWidget(badge); rl.addLayout(tl, 1); rl.addWidget(go)
            l.addWidget(row); self.rows.append((badge, st, go, col))
        more = QLabel("Pictures without faces wait in <b>Other pictures</b> for the next stage (objects and places). Also: <b>All photos</b>, <b>Vision boards</b>, <b>Help</b>.")
        more.setObjectName("muted"); more.setWordWrap(True); l.addWidget(more)
        l.addStretch()

    def refresh(self):
        db, win = self.db, self.win
        total = db.one("SELECT COUNT(*) c FROM photos WHERE missing=0 AND hidden=0")["c"]
        done = db.one("SELECT COUNT(*) c FROM photos WHERE missing=0 AND hidden=0 AND stage>=2")["c"]
        with_faces = db.one("SELECT COUNT(*) c FROM photos WHERE decision='include' AND missing=0 AND hidden=0")["c"]
        other = db.one("SELECT COUNT(*) c FROM photos WHERE decision='other' AND missing=0 AND hidden=0")["c"]
        groups = db.one("SELECT COUNT(*) c FROM people")["c"]
        unnamed = db.one("SELECT COUNT(*) c FROM people WHERE name IS NULL OR name=''")["c"]
        unsure = db.one("SELECT COUNT(*) c FROM faces f JOIN people pe ON pe.id=f.person_id JOIN photos p ON p.id=f.photo_id WHERE f.state='uncertain' AND pe.name!='' AND p.decision='include'")["c"]
        busy = bool(win.pages["Import"].job)
        steps = [
            ((f"{done:,} photos added. {with_faces:,} have faces. {other:,} without faces were set aside in Other pictures." if done else "No photos yet."), done > 0 and done >= total and not busy, "Add photos", "Import"),
            ((f"{groups} people found, {unnamed} without a name yet." + (f" {unsure} quick yes/no questions are waiting." if unsure else "") if groups else "No people found yet.") if done else "Waiting for step 1.", groups > 0 and unnamed == 0 and unsure == 0, "Say who is who", "People"),
            (f"{with_faces:,} photos ready to save." if with_faces else "Waiting for the steps before.", False, "Save", "Export")]
        nxt = next((i for i, st in enumerate(steps) if not st[1]), None)
        for i, ((text, ok, label, page), (badge, st, go, col)) in enumerate(zip(steps, self.rows)):
            st.setText(text)
            badge.setText("✓" if ok else str(i + 1))
            badge.setStyleSheet(f"background: {'#27ae60' if ok else col}; color: white; font-size: 20px; font-weight: 800; border-radius: 20px;")
            go.setText(label if not ok else "Open"); go.setObjectName("primary" if i == nxt else ""); go.style().unpolish(go); go.style().polish(go)
            self.go_page[i] = page
        imp = win.pages["Import"]
        if busy:
            self.next_t.setText("Scanning your photos..."); self.next_s.setText("You can watch the progress on the Add photos screen. It saves as it goes."); self.next_b.setText("See progress")
            self.action = lambda: win.go("Import")
        elif not total:
            self.next_t.setText("Let's start: choose a folder of photos"); self.next_s.setText("Pick a small folder first, about 50 to 100 photos. The app reads them and finds the people. Nothing is changed or uploaded.")
            self.next_b.setText("Choose a folder and start"); self.action = self.choose_and_scan
        elif done < total:
            self.next_t.setText("Finish scanning"); self.next_s.setText(f"{total - done:,} photos are still waiting to be analysed."); self.next_b.setText("Continue scanning")
            self.action = self.scan_now
        elif unnamed or unsure:
            self.next_t.setText("Say who is who")
            self.next_s.setText("The app already grouped the faces by itself. It only needs you for the ones it is not sure about: " + (f"{unnamed} people need a name" if unnamed else "") + (" and " if unnamed and unsure else "") + (f"{unsure} yes/no questions" if unsure else "") + ".")
            self.next_b.setText("Start")
            self.action = self.name_people
        else:
            self.next_t.setText("Ready to save"); self.next_s.setText("Make folders for every person. By default your original photos are not touched and copies are made."); self.next_b.setText("Save and organize")
            self.action = lambda: win.go("Export")

    def name_people(self):
        from .quick import NamePeopleDialog
        NamePeopleDialog(self.win).exec()

    def choose_and_scan(self):
        imp = self.win.pages["Import"]; before = self.db.one("SELECT COUNT(*) c FROM roots")["c"]
        imp.add_root()
        if self.db.one("SELECT COUNT(*) c FROM roots")["c"] > before:
            self.scan_now()

    def scan_now(self):
        self.win.go("Import"); self.win.pages["Import"].start()

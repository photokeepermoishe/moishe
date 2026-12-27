"""Vision boards: list page and the drag/resize/rotate/crop editor. Boards only reference photos; originals are never changed."""
import copy, json, os
from PySide6.QtCore import Qt, QRectF, QPointF, QTimer, QSizeF
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QBrush, QPixmap, QKeySequence, QShortcut
from PySide6.QtWidgets import (QGraphicsScene, QGraphicsView, QGraphicsObject, QGraphicsRectItem, QGraphicsItem, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QListWidget,
                               QListWidgetItem, QStackedWidget, QWidget, QSlider, QLineEdit, QSpinBox, QColorDialog, QFileDialog, QComboBox, QDialog, QDialogButtonBox, QInputDialog, QFormLayout)
from .. import boards, scan, people
from .common import *
from .pages_a import Page, btn, VISIBLE


class Handle(QGraphicsRectItem):
    def __init__(self, parent):
        super().__init__(-12, -12, 24, 24, parent)
        self.setBrush(QBrush(QColor("#e0486b"))); self.setPen(QPen(QColor("white"), 2))
        self.setCursor(Qt.SizeFDiagCursor); self.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
        self.setZValue(1e6)

    def mousePressEvent(self, e):
        e.accept()

    def mouseMoveEvent(self, e):
        p = self.parentItem().mapFromScene(e.scenePos())
        self.parentItem().resize_to(max(60, p.x()), max(50, p.y()))

    def mouseReleaseEvent(self, e):
        self.parentItem().editor.commit()


class BoardItem(QGraphicsObject):
    def __init__(self, editor, d):
        super().__init__()
        self.editor, self.d = editor, d
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsFocusable | QGraphicsItem.ItemSendsGeometryChanges)
        self.setAcceptedMouseButtons(Qt.LeftButton)
        self.handle = Handle(self); self.handle.setVisible(False)
        self.sync()

    def sync(self):
        self.prepareGeometryChange()
        self.setPos(self.d["x"], self.d["y"])
        self.setTransformOriginPoint(self.w() / 2, self.h() / 2)
        self.setRotation(self.d.get("rot", 0))
        self.setZValue(self.d.get("z", 0))
        self.handle.setPos(self.w(), self.h())
        self.update()

    def w(self):
        return self.d["w"] if self.d["type"] == "photo" else self.text_rect().width()

    def h(self):
        return self.d["h"] if self.d["type"] == "photo" else self.text_rect().height()

    def text_rect(self):
        f = QFont("Segoe UI", 10); f.setBold(True); f.setPixelSize(int(self.d["size"]))
        return QFontMetricsF(f).boundingRect(self.d["text"]).adjusted(0, 0, 8, 8)

    def boundingRect(self):
        return QRectF(-4, -4, self.w() + 8, self.h() + 8)

    def paint(self, p, opt, widget=None):
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.Antialiasing)
        if self.d["type"] == "photo":
            pm = self.editor.pixmap_for(self.d["photo_id"])
            w, h = self.d["w"], self.d["h"]
            if pm and not pm.isNull():
                zoom = max(1.0, self.d.get("zoom", 1.0))
                s = max(w / pm.width(), h / pm.height()) * zoom
                vw, vh = w / s, h / s
                ox = max(0, min(pm.width() - vw, (pm.width() - vw) / 2 * (1 + self.d.get("px", 0))))
                oy = max(0, min(pm.height() - vh, (pm.height() - vh) / 2 * (1 + self.d.get("py", 0))))
                p.drawPixmap(QRectF(0, 0, w, h), pm, QRectF(ox, oy, vw, vh))
            else:
                p.fillRect(QRectF(0, 0, w, h), QColor("#999"))
        else:
            f = QFont("Segoe UI"); f.setBold(True); f.setPixelSize(int(self.d["size"]))
            p.setFont(f); p.setPen(QColor(self.d["color"]))
            p.drawText(self.boundingRect().adjusted(4, 4, -4, -4), Qt.AlignLeft | Qt.AlignTop, self.d["text"])
        if self.isSelected():
            p.setPen(QPen(QColor("#e0486b"), 3, Qt.DashLine)); p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(0, 0, self.w(), self.h()))

    def resize_to(self, w, h):
        if self.d["type"] == "photo":
            self.d["w"], self.d["h"] = w, h
        else:
            self.d["size"] = max(16, min(300, w / max(1, len(self.d["text"])) * 1.8))
        self.sync()

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemSelectedHasChanged:
            self.handle.setVisible(bool(value) and self.d["type"] == "photo" or bool(value))
            self.editor.on_selection()
        if change == QGraphicsItem.ItemPositionHasChanged:
            self.d["x"], self.d["y"] = value.x(), value.y()
        return super().itemChange(change, value)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        self.editor.commit()


class BoardView(QGraphicsView):
    def __init__(self, scene):
        super().__init__(scene)
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setAccessibleName("Board canvas")

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)


class PickPhotos(QDialog):
    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add photos"); self.resize(760, 520)
        l = QVBoxLayout(self)
        self.model = PhotoModel(db)
        self.model.set_ids([r["id"] for r in db.all(f"SELECT p.id FROM photos p WHERE {VISIBLE} AND p.decision='include' ORDER BY p.taken,p.path")])
        self.grid = make_grid(self.model, 120); l.addWidget(self.grid)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); l.addWidget(bb)

    def ids(self):
        return selected_ids(self.grid)


class Editor(QWidget):
    def __init__(self, win, page):
        super().__init__()
        self.win, self.db, self.page = win, win.db, page
        self.board = None; self.bid = None; self.undo, self.redo = [], []; self.items = {}; self.pix = {}
        self.commit_t = QTimer(self); self.commit_t.setSingleShot(True); self.commit_t.setInterval(600); self.commit_t.timeout.connect(self.commit)
        self.save_t = QTimer(self); self.save_t.setSingleShot(True); self.save_t.setInterval(700); self.save_t.timeout.connect(self.save)
        self.up_t = QTimer(self); self.up_t.setInterval(40); self.up_t.timeout.connect(self.upgrade_one); self.queue = []
        l = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(btn("All boards", self.close_editor))
        self.name = QLineEdit(); self.name.setAccessibleName("Board name"); self.name.editingFinished.connect(self.rename); top.addWidget(self.name, 1)
        self.undo_b = btn("Undo", self.do_undo); self.redo_b = btn("Redo", self.do_redo); top.addWidget(self.undo_b); top.addWidget(self.redo_b)
        self.saved = QLabel("Saved automatically"); self.saved.setObjectName("muted"); top.addWidget(self.saved)
        l.addLayout(top)
        bar = QHBoxLayout()
        for t, k in (("Grid", "grid"), ("Feature", "feature"), ("Scatter", "scatter")):
            bar.addWidget(btn(t + " layout", lambda k=k: self.layout(k)))
        bar.addWidget(btn("Add photos...", self.add_photos)); bar.addWidget(btn("Add text", self.add_text)); bar.addWidget(btn("Background color...", self.pick_bg))
        bar.addStretch(); l.addLayout(bar)
        self.scene = QGraphicsScene(self); self.view = BoardView(self.scene); l.addWidget(self.view, 1)
        self.scene.selectionChanged.connect(self.on_selection)
        self.panel = QWidget(); pf = QFormLayout(self.panel); pf.setContentsMargins(0, 0, 0, 0)
        mk = lambda a, b, key: self._slider(a, b, key)
        self.s_rot = mk(-180, 180, "rot"); self.s_zoom = mk(100, 300, "zoom"); self.s_px = mk(-100, 100, "px"); self.s_py = mk(-100, 100, "py")
        pf.addRow("Rotate", self.s_rot); pf.addRow("Crop zoom", self.s_zoom); pf.addRow("Crop: left or right", self.s_px); pf.addRow("Crop: up or down", self.s_py)
        self.txt = QLineEdit(); self.txt.setAccessibleName("Text"); self.txt.textEdited.connect(lambda t: self.set_prop("text", t)); self.txt.editingFinished.connect(self.commit); pf.addRow("Text", self.txt)
        self.size = QSpinBox(); self.size.setRange(16, 300); self.size.valueChanged.connect(lambda v: (self.set_prop("size", v), self.commit_t.start())); pf.addRow("Text size", self.size)
        self.col_b = btn("Text color...", self.pick_color); pf.addRow(self.col_b)
        r = QHBoxLayout(); r.addWidget(btn("Bring forward", lambda: self.zorder(1))); r.addWidget(btn("Send back", lambda: self.zorder(-1))); r.addWidget(btn("Remove", self.remove_sel)); pf.addRow(r)
        self.hint = QLabel("Drag to move. Select an item to resize (corner handle), rotate and crop. Arrow keys nudge, Delete removes, Ctrl+Z undoes."); self.hint.setObjectName("muted"); self.hint.setWordWrap(True)
        l.addWidget(self.hint); l.addWidget(self.panel)
        ex = QHBoxLayout()
        ex.addWidget(btn("Export image (PNG)...", lambda: self.export("png"), True)); ex.addWidget(btn("Export JPEG...", lambda: self.export("jpg"))); ex.addWidget(btn("Export printable PDF...", lambda: self.export("pdf")))
        ex.addStretch(); l.addLayout(ex)
        for key, fn in (("Ctrl+Z", self.do_undo), ("Ctrl+Y", self.do_redo), ("Ctrl+Shift+Z", self.do_redo), ("Delete", self.remove_sel)):
            QShortcut(QKeySequence(key), self, activated=fn)
        for key, d in (("Left", (-5, 0)), ("Right", (5, 0)), ("Up", (0, -5)), ("Down", (0, 5))):
            QShortcut(QKeySequence(key), self.view, activated=lambda d=d: self.nudge(*d))

    def _slider(self, a, b, key):
        s = QSlider(Qt.Horizontal); s.setRange(a, b); s.setAccessibleName(key)
        s.valueChanged.connect(lambda v, k=key: self.slide(k, v)); s.sliderReleased.connect(self.commit)
        return s

    # ---- model <-> scene
    def open(self, bid):
        self.bid, self.board = bid, boards.load(self.db, bid)
        self.undo, self.redo = [], []
        self.name.setText(self.board["name"])
        self.rebuild()

    def rebuild(self, keep=None):
        self.scene.clear(); self.items = {}
        self.scene.setSceneRect(0, 0, self.board["w"], self.board["h"])
        self.scene.setBackgroundBrush(QColor(self.board["bg"]))
        bg = self.scene.addRect(0, 0, self.board["w"], self.board["h"], QPen(Qt.NoPen), QBrush(QColor(self.board["bg"]))); bg.setZValue(-1e5)
        for d in self.board["items"]:
            it = BoardItem(self, d); self.scene.addItem(it); self.items[d["id"]] = it
            if d["type"] == "photo" and d["photo_id"] not in self.pix:
                self.pix[d["photo_id"]] = QPixmap(scan.thumb_path(d["photo_id"]))  # small preview first
                self.queue.append(d["photo_id"])
        if keep and keep in self.items:
            self.items[keep].setSelected(True)
        self.up_t.start(); self.view.fitInView(self.scene.sceneRect(), Qt.KeepAspectRatio)
        self.refresh_buttons(); self.on_selection()

    def pixmap_for(self, pid):
        return self.pix.get(pid)

    def upgrade_one(self):
        """Swap in a sharper preview, one photo at a time, so editing stays responsive."""
        while self.queue:
            pid = self.queue.pop(0)
            if self.pix.get(pid) is not None and self.pix[pid].width() > 300:
                continue
            try:
                self.pix[pid] = QPixmap(preview_path(self.db, pid))
            except Exception:
                continue
            for it in self.items.values():
                if it.d["type"] == "photo" and it.d["photo_id"] == pid:
                    it.update()
            return
        self.up_t.stop()

    def snapshot(self):
        return json.dumps(self.board)

    def commit(self):
        """Record the state after a finished change: undo point and autosave."""
        cur = self.snapshot()
        if self.undo and self.undo[-1] == cur:
            return
        self.undo.append(cur); self.undo = self.undo[-100:]; self.redo = []
        self.saved.setText("Saving..."); self.save_t.start(); self.refresh_buttons()

    def mutate(self, fn, keep=None):
        fn(); self.commit(); self.rebuild(keep or self.sel_id())

    def save(self):
        boards.save(self.db, self.bid, self.board); self.saved.setText("Saved automatically")

    def restore(self, snap):
        sel = self.sel_id()
        self.board = json.loads(snap); self.rebuild(sel); self.save_t.start()

    def do_undo(self):
        if len(self.undo) > 1:
            self.redo.append(self.undo.pop()); self.restore(self.undo[-1])

    def do_redo(self):
        if self.redo:
            s = self.redo.pop(); self.undo.append(s); self.restore(s)

    def refresh_buttons(self):
        self.undo_b.setEnabled(len(self.undo) > 1); self.redo_b.setEnabled(bool(self.redo))

    # ---- selection and edits
    def sel_item(self):
        s = self.scene.selectedItems()
        return s[0] if s and isinstance(s[0], BoardItem) else None

    def sel_id(self):
        s = self.sel_item()
        return s.d["id"] if s else None

    def on_selection(self):
        for it in self.items.values():
            it.handle.setVisible(it.isSelected()); it.update()
        s = self.sel_item()
        self.panel.setVisible(bool(s)); self.hint.setVisible(not s)
        if not s:
            return
        d, ph = s.d, s.d["type"] == "photo"
        for w in (self.s_zoom, self.s_px, self.s_py):
            w.setEnabled(ph)
        self.txt.setEnabled(not ph); self.size.setEnabled(not ph); self.col_b.setEnabled(not ph)
        for w, v in ((self.s_rot, d.get("rot", 0)), (self.s_zoom, d.get("zoom", 1) * 100), (self.s_px, d.get("px", 0) * 100), (self.s_py, d.get("py", 0) * 100)):
            w.blockSignals(True); w.setValue(int(v)); w.blockSignals(False)
        if not ph:
            self.txt.setText(d["text"]); self.size.blockSignals(True); self.size.setValue(int(d["size"])); self.size.blockSignals(False)

    def slide(self, key, v):
        s = self.sel_item()
        if not s:
            return
        s.d[key] = v / 100 if key in ("zoom", "px", "py") else v
        s.sync()
        if not self.s_rot.isSliderDown() and not self.s_zoom.isSliderDown() and not self.s_px.isSliderDown() and not self.s_py.isSliderDown():
            self.commit()

    def set_prop(self, key, val):
        s = self.sel_item()
        if s:
            s.d[key] = val; s.sync(); self.save_t.start()

    def pick_color(self):
        s = self.sel_item()
        if s:
            c = QColorDialog.getColor(QColor(s.d["color"]), self, "Text color")
            if c.isValid():
                self.mutate(lambda: s.d.__setitem__("color", c.name()))

    def pick_bg(self):
        c = QColorDialog.getColor(QColor(self.board["bg"]), self, "Background")
        if c.isValid():
            self.mutate(lambda: self.board.__setitem__("bg", c.name()))

    def nudge(self, dx, dy):
        s = self.sel_item()
        if s:
            s.d["x"] += dx; s.d["y"] += dy; s.sync(); self.commit()

    def zorder(self, direction):
        s = self.sel_item()
        if s:
            zs = [i.get("z", 0) for i in self.board["items"]]
            s.d["z"] = (max(zs) + 1) if direction > 0 else (min(zs) - 1)
            self.commit(); s.sync()

    def remove_sel(self):
        s = self.sel_item()
        if s:
            self.mutate(lambda: self.board["items"].remove(s.d), keep="")

    def layout(self, kind):
        self.mutate(lambda: boards.apply_layout(self.board, kind))

    def add_text(self):
        d = dict(id=boards._id(), type="text", text="Your words", x=500, y=500, size=64, color="#17332f", rot=0, z=60)
        self.mutate(lambda: self.board["items"].append(d), keep=d["id"])

    def add_photos(self):
        dlg = PickPhotos(self.db, self)
        if dlg.exec() and dlg.ids():
            def add():
                for pid in dlg.ids():
                    self.board["items"].append(dict(id=boards._id(), type="photo", photo_id=pid, x=300, y=300, w=360, h=260, rot=0, zoom=1.0, px=0.0, py=0.0, z=2))
            self.mutate(add)

    def rename(self):
        if self.board and self.name.text().strip() and self.name.text().strip() != self.board["name"]:
            self.board["name"] = self.name.text().strip(); self.commit()

    def export(self, kind):
        path, _ = QFileDialog.getSaveFileName(self, "Export board", f"{self.board['name']}.{kind}", {"png": "PNG image (*.png)", "jpg": "JPEG image (*.jpg)", "pdf": "PDF (*.pdf)"}[kind])
        if not path:
            return
        if not path.lower().endswith("." + kind):
            path += "." + kind
        self.save(); b = copy.deepcopy(self.board)
        self.win.statusBar().showMessage("Exporting...")
        self.job = Job(lambda prog: boards.export(self.db, b, path, scale=3.0), self)
        self.job.done.connect(lambda p: (self.win.statusBar().showMessage("Exported " + p, 8000)))
        self.job.failed.connect(lambda m: error(self, "Export failed", m))
        self.job.start()

    def close_editor(self):
        self.save_t.stop(); self.save(); self.page.show_list()


class NewBoardDialog(QDialog):
    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("New vision board")
        f = QFormLayout(self)
        self.name = QLineEdit("My vision board"); f.addRow("Name", self.name)
        self.src = QComboBox(); self.src.addItems(["A person's album", "A collection", "A folder", "All included photos"]); f.addRow("Make it from", self.src)
        self.tgt = QComboBox(); f.addRow("Choose", self.tgt)
        self.lay = QComboBox(); self.lay.addItems(["grid", "feature", "scatter"]); f.addRow("Layout", self.lay)
        self.src.currentIndexChanged.connect(self.fill); self.fill()
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); f.addRow(bb)

    def fill(self):
        self.tgt.clear()
        i = self.src.currentIndex()
        if i == 0:
            for p in self.db.all("SELECT id,name FROM people WHERE name!='' ORDER BY name"):
                self.tgt.addItem(p["name"], p["id"])
        elif i == 1:
            for c in self.db.all("SELECT id,name FROM collections ORDER BY name"):
                self.tgt.addItem(c["name"], c["id"])
        elif i == 2:
            for d in sorted({os.path.dirname(r["path"]) for r in self.db.all(f"SELECT path FROM photos p WHERE {VISIBLE} AND p.decision='include'")}):
                self.tgt.addItem(d, d)
        self.tgt.setEnabled(i != 3)

    def photo_ids(self):
        i, t = self.src.currentIndex(), self.tgt.currentData()
        if i == 0 and t:
            return people.album(self.db, t)
        if i == 1 and t:
            return [r["photo_id"] for r in self.db.all("SELECT photo_id FROM collection_photos WHERE collection_id=?", (t,))]
        if i == 2 and t:
            return [r["id"] for r in self.db.all(f"SELECT p.id FROM photos p WHERE {VISIBLE} AND p.decision='include' AND p.path LIKE ? ORDER BY p.taken", (t + os.sep + "%",))]
        if i == 3:
            return [r["id"] for r in self.db.all(f"SELECT p.id FROM photos p WHERE {VISIBLE} AND p.decision='include' ORDER BY p.taken")]
        return []


class BoardsPage(Page):
    def __init__(self, win):
        super().__init__(win)
        self.stack = QStackedWidget()
        l = QVBoxLayout(self); l.setContentsMargins(0, 0, 0, 0); l.addWidget(self.stack)
        lw = QWidget(); ll = QVBoxLayout(lw)
        ll.addWidget(heading("Vision boards", "Arrange photos into a board and export it as an image or a printable PDF. Boards only point to your photos, so editing never changes them."))
        self.lst = QListWidget(); self.lst.setAccessibleName("Your boards"); self.lst.itemDoubleClicked.connect(lambda *_: self.open_sel())
        ll.addWidget(self.lst, 1)
        r = QHBoxLayout()
        for t, s, p in (("New board...", self.new, True), ("Open", self.open_sel, False), ("Rename", self.rename, False), ("Delete", self.delete, False)):
            r.addWidget(btn(t, s, p))
        r.addStretch(); ll.addLayout(r)
        self.empty = empty_state("No boards yet. Choose New board, or select photos in Library and press Make a vision board.")
        ll.addWidget(self.empty)
        self.editor = Editor(win, self)
        self.stack.addWidget(lw); self.stack.addWidget(self.editor)

    def refresh(self):
        if self.stack.currentIndex() == 1:
            return
        self.lst.clear()
        for b in self.db.all("SELECT id,name,updated FROM boards ORDER BY updated DESC"):
            it = QListWidgetItem(f"{b['name']}    (edited {b['updated']})"); it.setData(Qt.UserRole, b["id"]); self.lst.addItem(it)
        self.empty.setVisible(self.lst.count() == 0)

    def show_list(self):
        self.stack.setCurrentIndex(0); self.refresh()

    def new(self):
        d = NewBoardDialog(self.db, self)
        if d.exec():
            ids = d.photo_ids()
            if not ids:
                info(self, "No photos", "That choice has no included photos yet. Scan some photos with faces first."); return
            self.create(ids, d.name.text().strip() or "Vision board", d.lay.currentText())

    def create(self, ids, name=None, layout="grid"):
        name = name or f"Vision board {self.db.one('SELECT COUNT(*) c FROM boards')['c'] + 1}"
        bid = boards.create(self.db, boards.new_board(name, ids, title=name, layout=layout))
        self.open_board(bid)
        if len(ids) > 24:
            self.win.statusBar().showMessage("The first 24 photos were placed. Add more with Add photos.", 8000)

    def open_board(self, bid):
        self.editor.open(bid); self.editor.commit(); self.stack.setCurrentIndex(1)

    def cur(self):
        it = self.lst.currentItem()
        return it.data(Qt.UserRole) if it else None

    def open_sel(self):
        if self.cur():
            self.open_board(self.cur())

    def rename(self):
        b = self.cur()
        if b:
            n, ok = QInputDialog.getText(self, "Rename board", "Name:")
            if ok and n.strip():
                d = boards.load(self.db, b); d["name"] = n.strip(); boards.save(self.db, b, d); self.refresh()

    def delete(self):
        b = self.cur()
        if b and confirm(self, "Delete board", "Delete this board? Your photos are not touched.", "Delete"):
            self.db.q("DELETE FROM boards WHERE id=?", (b,)); self.db.commit(); self.refresh()

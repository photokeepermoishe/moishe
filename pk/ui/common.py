"""Shared UI pieces: background jobs, thumbnail models, dialogs."""
import os
from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt, QThread, Signal, QSize, QObject
from PySide6.QtGui import QPixmap, QPixmapCache, QColor, QIcon
from PySide6.QtWidgets import QListView, QAbstractItemView, QMessageBox, QLabel, QWidget, QVBoxLayout, QPushButton, QHBoxLayout, QFrame
from PIL import Image
from .. import scan, imaging
from ..paths import sub

THUMB = 168


class Job(QThread):
    """Run a function off the interface thread. Never touch widgets inside `fn`."""
    progress = Signal(int, int)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn(lambda a, b: self.progress.emit(a, b)))
        except Exception as e:  # reported in the UI, never crashes the app
            self.failed.emit(f"{type(e).__name__}: {e}")


def preview_path(db, pid, side=1280):
    """Larger preview, made the first time it is needed and cached."""
    p = str(sub("previews") / f"{pid}.jpg")
    if not os.path.exists(p):
        row = db.one("SELECT path FROM photos WHERE id=?", (pid,))
        im, *_ = imaging.load(row["path"], max_side=side)
        im.save(p, "JPEG", quality=88)
    return p


def face_crop_path(db, face_id, side=160):
    p = str(sub("faces") / f"{face_id}.jpg")
    if not os.path.exists(p):
        r = db.one("SELECT f.x,f.y,f.w,f.h,p.path FROM faces f JOIN photos p ON p.id=f.photo_id WHERE f.id=?", (face_id,))
        im, size, *_ = imaging.load(r["path"], max_side=4000)
        s = im.width / size[0] if size[0] else 1
        pad = 0.35
        x0, y0 = (r["x"] - r["w"] * pad) * s, (r["y"] - r["h"] * pad) * s
        x1, y1 = (r["x"] + r["w"] * (1 + pad)) * s, (r["y"] + r["h"] * (1 + pad)) * s
        c = im.crop((max(0, int(x0)), max(0, int(y0)), min(im.width, int(x1)), min(im.height, int(y1)))).convert("RGB")
        c.thumbnail((side, side))
        c.save(p, "JPEG", quality=88)
    return p


def pixmap(path, key):
    pm = QPixmap()
    if not QPixmapCache.find(key, pm):
        pm = QPixmap(path)
        if pm.isNull():
            pm = QPixmap(THUMB, THUMB)
            pm.fill(QColor("#888"))
        QPixmapCache.insert(key, pm)
    return pm


class PhotoModel(QAbstractListModel):
    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db, self.ids, self.cache = db, [], {}

    def set_ids(self, ids):
        self.beginResetModel()
        self.ids, self.cache = list(ids), {}
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.ids)

    def info(self, pid):
        i = self.cache.get(pid)
        if i is None:
            p = self.db.one("SELECT path,decision,taken FROM photos WHERE id=?", (pid,))
            fl = self.db.all("SELECT code,reason FROM flags WHERE photo_id=?", (pid,))
            i = self.cache[pid] = (p, fl)
        return i

    def data(self, idx, role):
        if not idx.isValid():
            return None
        pid = self.ids[idx.row()]
        if role == Qt.UserRole:
            return pid
        if role == Qt.DecorationRole:
            return QIcon(pixmap(scan.thumb_path(pid), f"t{pid}"))
        p, fl = self.info(pid)
        if role == Qt.DisplayRole:
            mark = {"include": "Included", "exclude": "Excluded"}.get(p["decision"], "")
            tags = ", ".join(sorted({f["code"] for f in fl}))
            return os.path.basename(p["path"]) + (f"\n{mark}" if mark else "") + (f"\n{tags}" if tags and not mark else "")
        if role == Qt.ToolTipRole:
            return p["path"] + "".join(f"\n- {f['reason']}" for f in fl)
        if role == Qt.AccessibleTextRole:
            return os.path.basename(p["path"]) + (", flagged: " + ", ".join(f["code"] for f in fl) if fl else "")
        return None


class FaceModel(PhotoModel):
    def info(self, fid):
        i = self.cache.get(fid)
        if i is None:
            i = self.cache[fid] = self.db.one("SELECT f.state,f.quality,f.sim,p.path FROM faces f JOIN photos p ON p.id=f.photo_id WHERE f.id=?", (fid,))
        return i

    def data(self, idx, role):
        if not idx.isValid():
            return None
        fid = self.ids[idx.row()]
        if role == Qt.UserRole:
            return fid
        i = self.info(fid)
        if role == Qt.DecorationRole:
            try:
                return QIcon(pixmap(face_crop_path(self.db, fid), f"f{fid}"))
            except Exception:
                return QIcon(pixmap("", "none"))
        if role == Qt.DisplayRole:
            return {"auto": "Suggested", "confirmed": "Confirmed", "uncertain": "Uncertain, please check", "unclear": "Unclear"}.get(i["state"], i["state"])
        if role == Qt.ToolTipRole:
            return f"{i['path']}\nPicture clarity {int((i['quality'] or 0) * 100)}%"
        return None


def make_grid(model, size=THUMB, multi=True):
    v = QListView()
    v.setViewMode(QListView.IconMode)
    v.setResizeMode(QListView.Adjust)
    v.setMovement(QListView.Static)
    v.setIconSize(QSize(size, size))
    v.setGridSize(QSize(size + 28, size + 58))
    v.setUniformItemSizes(True)
    v.setWordWrap(True)
    v.setSelectionMode(QAbstractItemView.ExtendedSelection if multi else QAbstractItemView.SingleSelection)
    v.setModel(model)
    v.setAccessibleName("Photo grid")
    return v


def selected_ids(view):
    return [i.data(Qt.UserRole) for i in view.selectionModel().selectedIndexes()]


def confirm(parent, title, text, yes="Continue"):
    b = QMessageBox(QMessageBox.Warning, title, text, QMessageBox.NoButton, parent)
    ok = b.addButton(yes, QMessageBox.AcceptRole)
    b.addButton("Cancel", QMessageBox.RejectRole)
    b.setDefaultButton(b.buttons()[-1])
    b.exec()
    return b.clickedButton() is ok


def info(parent, title, text):
    QMessageBox.information(parent, title, text)


def error(parent, title, text):
    QMessageBox.critical(parent, title, text)


def heading(text, sub_text=""):
    w = QWidget()
    l = QVBoxLayout(w)
    l.setContentsMargins(0, 0, 0, 0)
    l.setSpacing(2)
    h = QLabel(text)
    h.setObjectName("h1")
    l.addWidget(h)
    bar = QFrame(); bar.setFixedHeight(4); bar.setFixedWidth(64)
    bar.setStyleSheet("background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #0fa392, stop:0.6 #ffc440, stop:1 #ff7060); border-radius: 2px;")
    l.addWidget(bar)
    if sub_text:
        s = QLabel(sub_text)
        s.setWordWrap(True)
        s.setObjectName("muted")
        l.addWidget(s)
    return w


def empty_state(text):
    l = QLabel(text)
    l.setAlignment(Qt.AlignCenter)
    l.setWordWrap(True)
    l.setObjectName("muted")
    return l

"""Shared UI pieces: background jobs, thumbnail models, dialogs."""
import os
from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt, QThread, Signal, QSize, QObject
from PySide6.QtGui import QPixmap, QPixmapCache, QColor, QIcon, QPainter, QPainterPath, QPen, QFont, QFontMetrics
from PySide6.QtCore import QRectF
from PySide6.QtWidgets import QStyledItemDelegate, QStyle
from PySide6.QtWidgets import QListView, QAbstractItemView, QMessageBox, QLabel, QWidget, QVBoxLayout, QPushButton, QHBoxLayout, QFrame
from PIL import Image
from .. import scan, imaging
from ..paths import sub

THUMB = 168
BADGE_ROLE = Qt.UserRole + 1
PILL = {"good": ("#dff5e6", "#15703a"), "bad": ("#e9edf0", "#4b5d68"), "warn": ("#fff0c9", "#8a5a00"), "info": ("#e1ecff", "#1f4fa3"), "alert": ("#ffe1dc", "#a3321f")}
FLAG_NAMES = {"lowres": "Small picture", "ai": "Possible AI", "blurry": "Blurry", "illustration": "Illustration", "collage": "Collage", "noface": "No face", "manyfaces": "Many faces",
              "unclearface": "Unclear face", "duplicate": "Duplicate", "similar": "Similar", "smallface": "Small face"}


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


def log_error(msg):
    """Append a line to problems.log in the app data folder, so 'nothing shows' can be diagnosed."""
    try:
        import time as _t
        from ..paths import data_dir
        with open(data_dir() / "problems.log", "a", encoding="utf-8") as f:
            f.write(_t.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except Exception:
        pass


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
        if role == BADGE_ROLE:
            if p["decision"] == "include":
                return [("Included", "good")]
            if p["decision"] == "exclude":
                return [("Excluded", "bad")]
            codes = sorted({f["code"] for f in fl})
            return [(FLAG_NAMES.get(c, c.replace("_", " ").capitalize()), "warn") for c in codes[:2]] + ([(f"+{len(codes) - 2}", "warn")] if len(codes) > 2 else [])
        if role == Qt.AccessibleTextRole:
            return os.path.basename(p["path"]) + (", flagged: " + ", ".join(f["code"] for f in fl) if fl else "")
        return None


class FaceModel(PhotoModel):
    """Face pictures. Never opens a photo while the screen is drawing: missing pictures are made in the background."""
    def __init__(self, db, parent=None):
        super().__init__(db, parent)
        self.asked = set(); self.job = None

    def set_ids(self, ids):
        super().set_ids(ids)
        self.asked = set()

    def info(self, fid):
        i = self.cache.get(fid)
        if i is None:
            i = self.cache[fid] = self.db.one("SELECT f.state,f.quality,f.sim,p.path FROM faces f JOIN photos p ON p.id=f.photo_id WHERE f.id=?", (fid,))
        return i

    def ask(self):
        if self.job is not None:
            return
        todo = [f for f in self.ids if f not in self.asked and not os.path.exists(str(sub("faces") / f"{f}.jpg"))]
        if not todo:
            return
        self.asked.update(todo)
        from .. import facecrops
        db = self.db
        self.job = Job(lambda prog: facecrops.make_for(db, todo), self)
        self.job.done.connect(self._made); self.job.failed.connect(lambda m: self._made([]))
        self.job.start()

    def _made(self, made):
        self.job = None
        if self.ids:
            self.dataChanged.emit(self.index(0), self.index(len(self.ids) - 1), [Qt.DecorationRole])
        self.ask()

    def data(self, idx, role):
        if not idx.isValid():
            return None
        fid = self.ids[idx.row()]
        if role == Qt.UserRole:
            return fid
        i = self.info(fid)
        if role == Qt.DecorationRole:
            path = str(sub("faces") / f"{fid}.jpg")
            if os.path.exists(path):
                return QIcon(pixmap(path, f"f{fid}"))
            self.ask()
            return QIcon(pixmap("", "none"))
        if role == BADGE_ROLE:
            return [({"auto": "Suggested", "confirmed": "Confirmed", "uncertain": "Check", "unclear": "Unclear"}.get(i["state"], i["state"]),
                     {"confirmed": "good", "uncertain": "alert", "unclear": "bad"}.get(i["state"], "info"))]
        if role == Qt.DisplayRole:
            return {"auto": "Suggested", "confirmed": "Confirmed", "uncertain": "Uncertain, please check", "unclear": "Unclear"}.get(i["state"], i["state"])
        if role == Qt.ToolTipRole:
            return f"{i['path']}\nPicture clarity {int((i['quality'] or 0) * 100)}%"
        return None


class TileDelegate(QStyledItemDelegate):
    """Draws each photo as a rounded card: picture cropped to fill, status pill, file name underneath."""
    def __init__(self, size, show_name=True, parent=None):
        super().__init__(parent)
        self.size, self.show_name = size, show_name

    def sizeHint(self, option, index):
        return QSize(self.size + 16, self.size + (46 if self.show_name else 18))

    def paint(self, p, option, index):
        p.save(); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(option.rect).adjusted(6, 6, -6, -6)
        sel, hov = bool(option.state & QStyle.State_Selected), bool(option.state & QStyle.State_MouseOver)
        card = QPainterPath(); card.addRoundedRect(r, 12, 12)
        p.fillPath(card, QColor("#ffffff"))
        p.setPen(QPen(QColor("#0fa392") if sel else (QColor("#8fcfc8") if hov else QColor("#d3e3e5")), 3 if sel else 1)); p.drawPath(card)
        pic = QRectF(r.x() + 5, r.y() + 5, r.width() - 10, self.size - 10 + 6)
        icon = index.data(Qt.DecorationRole)
        pm = icon.pixmap(QSize(self.size * 2, self.size * 2)) if icon else QPixmap()
        clip = QPainterPath(); clip.addRoundedRect(pic, 8, 8)
        p.setClipPath(clip)
        if not pm.isNull():
            k = max(pic.width() / pm.width(), pic.height() / pm.height())
            w, h = pm.width() * k, pm.height() * k
            p.drawPixmap(QRectF(pic.center().x() - w / 2, pic.center().y() - h / 2, w, h), pm, QRectF(pm.rect()))
        if sel:
            p.fillRect(pic, QColor(15, 163, 146, 55))
        p.setClipping(False)
        badges = index.data(BADGE_ROLE) or []
        f = QFont(option.font); f.setPixelSize(11); f.setBold(True); p.setFont(f); fm = QFontMetrics(f)
        x = pic.x() + 6
        for text, kind in badges:
            bg, fg = PILL.get(kind, PILL["info"])
            w = fm.horizontalAdvance(text) + 14
            if x + w > pic.right() - 4:
                break
            pr = QRectF(x, pic.bottom() - 24, w, 19)
            p.setPen(Qt.NoPen); p.setBrush(QColor(bg)); p.drawRoundedRect(pr, 9.5, 9.5)
            p.setPen(QColor(fg)); p.drawText(pr, Qt.AlignCenter, text)
            x += w + 4
        if self.show_name:
            name = (index.data(Qt.DisplayRole) or "").split("\n")[0]
            f2 = QFont(option.font); f2.setPixelSize(12); p.setFont(f2)
            p.setPen(QColor("#12303a"))
            tr = QRectF(r.x() + 8, pic.bottom() + 4, r.width() - 16, 20)
            p.drawText(tr, Qt.AlignVCenter | Qt.AlignLeft, QFontMetrics(f2).elidedText(name, Qt.ElideMiddle, int(tr.width())))
        p.restore()


AVATAR_ROLE = Qt.UserRole + 5


class PersonDelegate(QStyledItemDelegate):
    """Draws one person as a card: round picture, name, photo count. Painted by hand so it looks the same at any screen scaling."""
    CELL = QSize(170, 200)
    AV = 120

    def sizeHint(self, option, index):
        return self.CELL

    def paint(self, painter, option, index):
        painter.save(); painter.setRenderHint(QPainter.Antialiasing); painter.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(option.rect).adjusted(5, 5, -5, -5)
        sel = bool(option.state & QStyle.State_Selected); hov = bool(option.state & QStyle.State_MouseOver)
        if sel or hov:
            painter.setPen(QPen(QColor("#0f9d8a"), 2) if sel else Qt.NoPen)
            painter.setBrush(QColor(15, 157, 138, 60 if sel else 25))
            painter.drawRoundedRect(r, 16, 16)
        ax = r.center().x() - self.AV / 2; ay = r.top() + 10
        pm = index.data(AVATAR_ROLE)
        target = QRectF(ax, ay, self.AV, self.AV)
        if isinstance(pm, QPixmap) and not pm.isNull():
            painter.drawPixmap(target.toRect(), pm)
        else:
            painter.setPen(Qt.NoPen); painter.setBrush(QColor("#b9d9d4")); painter.drawEllipse(target)
        painter.setPen(QPen(QColor(255, 255, 255, 200), 3)); painter.setBrush(Qt.NoBrush); painter.drawEllipse(target)
        lines = (index.data(Qt.DisplayRole) or "").split("\n")
        f = QFont(option.font); f.setBold(True); f.setPointSizeF(f.pointSizeF() + 1)
        fm = QFontMetrics(f)
        top = int(ay + self.AV + 8)
        painter.setPen(QColor("#0b3a53")); painter.setFont(f)
        painter.drawText(QRectF(r.left() + 4, top, r.width() - 8, fm.height() + 2), Qt.AlignHCenter | Qt.AlignVCenter, fm.elidedText(lines[0], Qt.ElideRight, int(r.width() - 8)))
        f2 = QFont(option.font); fm2 = QFontMetrics(f2); painter.setFont(f2); painter.setPen(QColor("#4b6b7c"))
        painter.drawText(QRectF(r.left() + 4, top + fm.height() + 2, r.width() - 8, fm2.height() + 2), Qt.AlignHCenter | Qt.AlignVCenter,
                         fm2.elidedText(" - ".join(lines[1:]), Qt.ElideRight, int(r.width() - 8)))
        painter.restore()


def make_grid(model, size=THUMB, multi=True, names=True):
    v = QListView()
    v.setViewMode(QListView.IconMode)
    v.setResizeMode(QListView.Adjust)
    v.setMovement(QListView.Static)
    v.setIconSize(QSize(size, size))
    v.setItemDelegate(TileDelegate(size, names, v))
    v.setGridSize(QSize(size + 16, size + (46 if names else 18)))
    v.setSpacing(2)
    v.setMouseTracking(True)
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
    """Friendly centred message used when a page has nothing to show yet."""
    l = QLabel(text)
    l.setAlignment(Qt.AlignCenter)
    l.setWordWrap(True)
    l.setObjectName("empty")
    return l


def round_pixmap(pm, size):
    """Square-crop a picture and clip it to a circle (used for profile pictures)."""
    out = QPixmap(size * 2, size * 2); out.fill(Qt.transparent)
    if pm.isNull():
        return out
    side = min(pm.width(), pm.height())
    sq = pm.copy((pm.width() - side) // 2, (pm.height() - side) // 2, side, side).scaled(size * 2, size * 2, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    p = QPainter(out); p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath(); path.addEllipse(0, 0, size * 2, size * 2); p.setClipPath(path); p.drawPixmap(0, 0, sq); p.end()
    return out

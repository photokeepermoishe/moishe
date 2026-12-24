# PyInstaller recipe. Build with:  pyinstaller photokeeper.spec --noconfirm
from PyInstaller.utils.hooks import collect_all, collect_submodules
datas, binaries, hidden = [("models", "models"), ("assets", "assets")], [], []
for pkg in ("insightface", "onnxruntime", "skimage", "scipy", "pillow_heif"):
    try:
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hidden += h
    except Exception:
        pass
hidden += collect_submodules("pk")

a = Analysis(["photokeeper.py"], pathex=["."], binaries=binaries, datas=datas, hiddenimports=hidden,
             excludes=["tkinter", "matplotlib", "sklearn", "pandas", "imageio", "imageio_ffmpeg", "dask", "sympy", "numba", "pytest", "PyQt5", "PyQt6", "PySide2", "torch", "tensorflow", "IPython", "pytest"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="PhotoKeeper", console=False, icon="assets/icon.ico")
coll = COLLECT(exe, a.binaries, a.datas, name="PhotoKeeper")

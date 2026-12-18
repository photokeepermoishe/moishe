# Photo Keeper

Organize photos by the people in them, review duplicates and doubtful pictures, export an organized copy, and make vision boards.
A Windows desktop program (Python + Qt). Everything runs on your computer and works offline. Nothing is uploaded.

## Status

| Stage | What | State |
| --- | --- | --- |
| 1 | Folder scan (pause/resume/crash-safe), duplicates, blur / low-res / AI-guess / illustration / collage flags, review screen | Built, tested |
| 2 | Face detection and matching (InsightFace), people groups, name, confirm, reject, merge, split, move, unclear, profile picture, learning from corrections | Built. Logic tested with a stand-in face engine; **not yet run with the real models** |
| 3 | Preview, copy or move export, collision-safe names, change record, resume, undo, portable catalog, Recycle Bin for duplicates | Built, tested (copy, move, interrupt, resume, undo) |
| 4 | Vision boards (drag, resize, rotate, crop, layouts, text, colors, undo/redo, autosave, PNG/JPEG/PDF export), library search and browsing, collections | Built, tested headless |

Not built yet: browsing by **place** (needs offline GPS lookup), **AI profile portraits** (needs a local image-generation model; the app suggests your clearest real photo instead), a mobile app.

## First run on your PC

1. Install Python 3.12 (64-bit) from python.org. Tick "Add python.exe to PATH".
2. Double-click **build_exe.bat**. It needs internet once: it installs packages, downloads the face models (InsightFace buffalo_l, about 300 MB), runs the tests and builds the program.
3. Run **dist\PhotoKeeper\PhotoKeeper.exe**. Copy the whole `PhotoKeeper` folder to move it. No internet needed after the build.

To run from source instead: `pip install -r requirements.txt`, `python tools\fetch_models.py`, `python photokeeper.py`.
Tests: `python -m pytest -q tests`.

### If the build fails
Send me the last 30 lines of the error. The most likely causes are a Python version that is too new or old for a package, or a missing Windows build tool for a package that has no ready-made file for your Python version.

## Using it

Import (add a small test folder first, press Scan) -> Review (include or exclude flagged photos, keep one of each duplicate group) -> People (name groups, fix mistakes) -> Library (search, collections) -> Export (preview folders, copy or move) -> Vision boards.

* Only photos you **include** go into person albums. "Include all photos with no flags" is one click.
* Faces the program is unsure about show as **Uncertain** and wait for you. They never join an album silently.
* Nothing is deleted. Excluding hides a photo from albums only. Duplicates go to the Recycle Bin only after you confirm.
* Organizing originals moves files, keeps a change record next to the destination, and can be undone from Export.

## Where things are stored

`%LOCALAPPDATA%\PhotoKeeper` holds `catalog.db` (names, decisions, groups, settings), small thumbnails and previews. Photos are never copied there.
Privacy > Delete face data / Delete all app data removes it. Your photos are not touched.

## Honest limits

* Face matching makes mistakes with children growing up, siblings, sunglasses, masks, side views and old photos. Thresholds in `pk/faces.py` (`PROFILES`) are starting values and should be tuned on your own test folder.
* Blur, AI-image, illustration and collage flags are simple signals. The AI check only looks for generator metadata and typical generator image sizes. Published research shows no detector is reliable against modern generators, so these flags are hints for you to judge.
* Not yet tested on very large libraries (50,000+ photos). Scanning is resumable, so start with a small folder and grow.

## License note (important if you ever share this)

The code here is yours to do with as you like. The **InsightFace pretrained models are licensed for non-commercial research use only**. Fine for your own library. Do not sell or give out a build that contains them without checking the current terms and getting permission.
To change that later, `pk/faces.py` has a second engine (OpenCV YuNet + SFace, `python tools\fetch_models.py --opencv`, check its license too) and a clear `engine.detect/embed` interface for others.

## Layout

```
photokeeper.py        program entry
pk/                   engine: db, scan, review, faces, people, export, boards
pk/ui/                Qt screens
tools/fetch_models.py downloads the face models
tests/                automated tests
build_exe.bat, photokeeper.spec, .github/workflows/build-windows.yml
```

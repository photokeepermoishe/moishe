@echo off
REM Builds dist\PhotoKeeper\PhotoKeeper.exe. Needs internet once (packages and face models). The finished app works offline.
setlocal
cd /d "%~dp0"
if not exist .venv (py -3 -m venv .venv || goto :fail)
call .venv\Scripts\activate.bat || goto :fail
python -m pip install --upgrade pip || goto :fail
pip install -r requirements-dev.txt || goto :fail
python tools\fetch_models.py || goto :fail
python -m pytest -q tests || echo WARNING: some tests failed. Continuing with the build.
pyinstaller photokeeper.spec --noconfirm || goto :fail
echo.
echo Done. Run dist\PhotoKeeper\PhotoKeeper.exe  (zip the whole PhotoKeeper folder to move it to another PC)
exit /b 0
:fail
echo.
echo Build stopped because a step failed. Scroll up to read the error.
exit /b 1

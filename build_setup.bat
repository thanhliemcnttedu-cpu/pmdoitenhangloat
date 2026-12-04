@echo off
rem Tao file cai dat Setup.exe: test -> build ung dung -> nen goi -> dong Setup mot file
rem Can: Python 3.13, PySide6, PyInstaller. Khong can Inno Setup.
rem May moi: python -m venv .venv  roi  .venv\Scripts\pip install -r requirements.txt pyinstaller
chcp 65001 >nul
cd /d "%~dp0"
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"

echo [1/5] Chay test...
%PY% -m unittest discover -s tests || goto :loi
echo [2/5] Build ung dung va trinh go cai dat...
%PY% -m PyInstaller installer\app.spec --noconfirm --distpath dist --workpath build || goto :loi
echo [3/5] Ve anh trinh cai dat...
%PY% installer\make_images.py || goto :loi
echo [4/5] Nen goi cai...
%PY% installer\build_payload.py || goto :loi
echo [5/5] Dong Setup.exe...
%PY% -m PyInstaller installer\setup.spec --noconfirm --distpath release --workpath build || goto :loi
echo.
echo Xong. File cai dat nam trong thu muc release\
pause
exit /b 0

:loi
echo.
echo Co loi, da dung lai. Xem thong bao phia tren.
pause
exit /b 1

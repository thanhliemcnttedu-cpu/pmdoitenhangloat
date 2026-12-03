@echo off
rem Tao file cai dat Setup.exe: test -> build ung dung -> nen goi -> dong Setup mot file
rem Can: Python 3.13, PySide6, PyInstaller. Khong can Inno Setup.
chcp 65001 >nul
cd /d "%~dp0"

echo [1/5] Chay test...
python -m unittest discover -s tests || goto :loi
echo [2/5] Build ung dung va trinh go cai dat...
python -m PyInstaller installer\app.spec --noconfirm --distpath dist --workpath build || goto :loi
echo [3/5] Ve anh trinh cai dat...
python installer\make_images.py || goto :loi
echo [4/5] Nen goi cai...
python installer\build_payload.py || goto :loi
echo [5/5] Dong Setup.exe...
python -m PyInstaller installer\setup.spec --noconfirm --distpath release --workpath build || goto :loi
echo.
echo Xong. File cai dat nam trong thu muc release\
pause
exit /b 0

:loi
echo.
echo Co loi, da dung lai. Xem thong bao phia tren.
pause
exit /b 1

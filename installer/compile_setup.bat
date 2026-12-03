@echo off
rem Chi dong goi file cai dat tu dist\DoiTenVaCatAnh (khong build lai ung dung)
cd /d "%~dp0.."
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (echo Chua cai Inno Setup 6. & pause & exit /b 1)
if not exist build mkdir build
"%ISCC%" installer\setup.iss > build\iscc.log 2>&1
set "RC=%errorlevel%"
echo exit=%RC%>> build\iscc.log
if "%RC%"=="0" (
  echo Xong. File cai dat nam trong thu muc release\
) else (
  echo Dong goi loi, ma %RC%. Chi tiet trong build\iscc.log
)
pause

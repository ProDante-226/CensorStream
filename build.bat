@echo off
REM ===========================================================================
REM  Build UDP_Streamer.exe (Windows, onedir) from udp_streamer.py
REM  Requirements: Python 3.10+ with the same packages used to run the script:
REM    pip install customtkinter opencv-python pillow easyocr
REM    pip install torch torchvision --index-url https://download.pytorch.org/whl/cu132
REM    pip install pyinstaller
REM  Output: dist\UDP_Streamer\UDP_Streamer.exe  (+ _internal folder + tools)
REM  Usage:  build.bat          normal build (runs PyInstaller --clean)
REM          build.bat noclean  reuse PyInstaller cache (faster)
REM ===========================================================================
setlocal EnableExtensions
cd /d "%~dp0"

set "APP=CensorStream"
set "DIST=dist\%APP%"
set "PY=python"
set "CLEAN=--clean"
if /i "%~1"=="noclean" set "CLEAN="

echo [1/5] Checking Python...
where %PY% >nul 2>nul
if errorlevel 1 (
    echo ERROR: Python was not found in PATH.
    exit /b 1
)
%PY% -c "import sys; print('      Python', sys.version.split()[0])"

echo [2/5] Checking PyInstaller...
%PY% -m PyInstaller --version >nul 2>nul
if errorlevel 1 (
    echo       PyInstaller not found - installing...
    %PY% -m pip install pyinstaller
    if errorlevel 1 (
        echo ERROR: could not install PyInstaller.
        exit /b 1
    )
)

echo [3/5] Checking required packages...
%PY% -c "import customtkinter, cv2, numpy, PIL, easyocr, torch, torchvision" 2>nul
if errorlevel 1 (
    echo ERROR: some packages are missing. Install them first:
    echo   pip install customtkinter opencv-python pillow easyocr pyinstaller
    echo   pip install torch torchvision --index-url https://download.pytorch.org/whl/cu132
    exit /b 1
)

echo [4/5] Building %APP%.exe with PyInstaller (this takes several minutes)...
%PY% -m PyInstaller --noconfirm %CLEAN% "udp_streamer.spec"
if errorlevel 1 (
    echo ERROR: PyInstaller build failed.
    exit /b 1
)

if not exist "%DIST%\%APP%.exe" (
    echo ERROR: %DIST%\%APP%.exe was not created.
    exit /b 1
)

echo [5/5] Copying ffmpeg / ffprobe / yt-dlp next to the exe (if available in PATH)...
call :copytool ffmpeg.exe
call :copytool ffprobe.exe
call :copytool yt-dlp.exe

echo.
echo Build finished:
echo   %CD%\%DIST%\%APP%.exe
echo.
echo Notes:
echo   - Keep the whole folder "%DIST%" together (exe + _internal + tools).
echo   - Self-test:  "%DIST%\%APP%.exe" --selftest "%CD%\selftest.txt"
echo   - EasyOCR models are stored in %%USERPROFILE%%\.EasyOCR (downloaded on first use).
exit /b 0

:copytool
for /f "delims=" %%P in ('where %1 2^>nul') do (
    if not exist "%DIST%\%1" copy /y "%%P" "%DIST%\" >nul
    echo       %1  ^<-  %%P
    goto :eof
)
echo       %1  not found in PATH (skipped)
goto :eof

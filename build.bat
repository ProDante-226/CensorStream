@echo off
REM ===========================================================================
REM  Build CensorStream.exe (Windows, onedir) from udp_streamer.py
REM  This file is self-contained: it does NOT need a .spec file.
REM
REM  Requirements (Python 3.10+):
REM    pip install customtkinter opencv-python pillow easyocr pyinstaller
REM    pip install torch torchvision --index-url https://download.pytorch.org/whl/cu132
REM
REM  Output: dist\CensorStream\CensorStream.exe  (+ _internal + ffmpeg/ffprobe/yt-dlp)
REM          dist\CensorStream.rar  (the whole folder compressed; needs WinRAR)
REM  Usage:  build.bat            normal build (PyInstaller --clean)
REM          build.bat noclean    reuse PyInstaller cache (faster)
REM          build.bat console    build with a console window (to see errors)
REM          build.bat norar      skip creating the .rar archive
REM ===========================================================================
setlocal EnableExtensions
cd /d "%~dp0"

set "APP=CensorStream"
set "SRC=udp_streamer.py"
set "DIST=dist\%APP%"
REM Same Python as VS Code.
set "PY=%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe"
set "CLEAN=--clean"
set "WINMODE=--windowed"
set "MAKERAR=1"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

:parseargs
if "%~1"=="" goto argsdone
if /i "%~1"=="noclean" set "CLEAN="
if /i "%~1"=="console" set "WINMODE=--console"
if /i "%~1"=="norar" set "MAKERAR="
shift
goto parseargs
:argsdone

echo [1/6] Checking Python and source file...
if not exist "%PY%" (
    echo ERROR: Python was not found: "%PY%"
    exit /b 1
)
"%PY%" -c "import sys; print('      Python', sys.version.split()[0]); sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 (
    echo ERROR: Python 3.10 or newer is required.
    exit /b 1
)
if not exist "%SRC%" (
    echo ERROR: %SRC% was not found next to build.bat.
    exit /b 1
)

REM Require exactly the torch build that works in VS Code.
"%PY%" -c "import sys,torch; print('      torch', torch.__version__, 'CUDA', torch.version.cuda); sys.exit(0 if torch.__version__=='2.16.0+cu132' else 1)"
if errorlevel 1 (
    echo ERROR: torch 2.16.0+cu132 is required.
    exit /b 1
)

echo [2/6] Checking PyInstaller...
"%PY%" -m pip install -U pyinstaller pyinstaller-hooks-contrib
"%PY%" -m PyInstaller --version >nul 2>nul
if errorlevel 1 (
    echo       PyInstaller not found - installing...
    "%PY%" -m pip install pyinstaller
    if errorlevel 1 (
        echo ERROR: could not install PyInstaller.
        exit /b 1
    )
)

echo [3/6] Checking required packages...
set "MISSING="
for %%M in (customtkinter cv2 numpy PIL easyocr torch torchvision) do (
    "%PY%" -c "import %%M" >nul 2>nul
    if errorlevel 1 (
        echo       missing: %%M
        set "MISSING=1"
    )
)
if defined MISSING (
    echo ERROR: some packages are missing. Install them first:
    echo   pip install customtkinter opencv-python pillow easyocr pyinstaller
    echo   pip install torch torchvision --index-url https://download.pytorch.org/whl/cu132
    exit /b 1
)

REM Optional window icon: put app.ico next to this file and it is bundled.
set "ICONARGS="
if exist "app.ico" set "ICONARGS=--icon app.ico --add-data app.ico;."

REM Show which Python and torch are used for this build (compare with VS Code).
"%PY%" -c "import sys,torch; print('      exe  :', sys.executable); print('      torch:', torch.__version__, '| cuda available:', torch.cuda.is_available())"

REM PyInstaller recreates the dist folder, so keep a copy of the settings.
if exist "%DIST%\settings.json" copy /y "%DIST%\settings.json" "settings.backup.json" >nul

echo [4/6] Building %APP%.exe with PyInstaller (this takes several minutes)...
"%PY%" -m PyInstaller --noconfirm %CLEAN% --onedir %WINMODE% --name %APP% ^
    --collect-all customtkinter ^
    --collect-all easyocr ^
    --collect-all skimage ^
    --collect-submodules torchvision ^
    --collect-all torch ^
    --collect-all cuda ^
    --collect-all nvidia ^
    --noupx ^
    --collect-submodules bidi ^
    --hidden-import PIL._tkinter_finder ^
    --hidden-import PIL.ImageTk ^
    --hidden-import cv2 ^
    --hidden-import numpy ^
    --hidden-import yaml ^
    --hidden-import pyclipper ^
    --hidden-import shapely ^
    --hidden-import scipy.special._cdflib ^
    --exclude-module tensorboard ^
    --exclude-module matplotlib ^
    --exclude-module IPython ^
    --exclude-module pytest ^
    %ICONARGS% ^
    "%SRC%"
if errorlevel 1 (
    echo ERROR: PyInstaller build failed.
    exit /b 1
)

if not exist "%DIST%\%APP%.exe" (
    echo ERROR: %DIST%\%APP%.exe was not created.
    exit /b 1
)

REM Copy the CUDA DLLs that the frozen torch could not find.
echo       Copying CUDA DLLs...
"%PY%" -c "import os,sys,glob,shutil; dst=sys.argv[1]; os.makedirs(dst,exist_ok=True); sp=[p for p in sys.path if p.endswith('site-packages')]; dirs=[os.path.join(p,'torch','lib') for p in sp]+[d for p in sp for d in glob.glob(os.path.join(p,'nvidia','*','bin'))]+[d for d in os.environ['PATH'].split(os.pathsep) if d]; found={n:next((f for d in dirs for f in [glob.glob(os.path.join(d,n+'*.dll'))] if f),None) for n in ['cudart','nvJitLink','curand','cusolver','cusparse']}; [shutil.copy2(x,dst) for f in found.values() if f for x in f]; [print('     ',n,'->',os.path.dirname(f[0]) if f else 'NOT FOUND') for n,f in found.items()]" "%DIST%\_internal\torch\lib"

echo [5/6] Copying ffmpeg / ffprobe / yt-dlp next to the exe (if found in PATH)...
call :copytool ffmpeg.exe
call :copytool ffprobe.exe
call :copytool yt-dlp.exe

echo [6/6] Compressing the project into a .rar file...
if defined MAKERAR (
    call :makerar
) else (
    echo       skipped ^(norar^)
)

REM Restore settings after archiving, so they are not included in the .rar file.
if exist "settings.backup.json" copy /y "settings.backup.json" "%DIST%\settings.json" >nul

echo.
echo Build finished:
echo   %CD%\%DIST%\%APP%.exe
if exist "dist\%APP%.rar" echo   %CD%\dist\%APP%.rar
echo.
echo Notes:
echo   - Keep the whole folder "%DIST%" together (exe + _internal + tools).
echo   - Self-test:  "%DIST%\%APP%.exe" --selftest "%CD%\selftest.txt"
echo   - If the exe closes immediately, rebuild with:  build.bat console
echo   - EasyOCR models are stored in %%USERPROFILE%%\.EasyOCR (downloaded on first use).
exit /b 0

:copytool
set "FOUND="
for /f "delims=" %%P in ('where %1 2^>nul') do (
    if not defined FOUND (
        set "FOUND=%%P"
        copy /y "%%P" "%DIST%\" >nul
        echo       %1  copied from  %%P
    )
)
if not defined FOUND echo       %1  not found in PATH - skipped
exit /b 0

:makerar
set "RARBIN="
for /f "delims=" %%R in ('where rar.exe 2^>nul') do if not defined RARBIN set "RARBIN=%%R"
if not defined RARBIN if exist "%ProgramFiles%\WinRAR\Rar.exe" set "RARBIN=%ProgramFiles%\WinRAR\Rar.exe"
if not defined RARBIN if exist "%ProgramFiles(x86)%\WinRAR\Rar.exe" set "RARBIN=%ProgramFiles(x86)%\WinRAR\Rar.exe"
if not defined RARBIN (
    echo       WinRAR ^(Rar.exe^) was not found - .rar archive skipped.
    echo       Install WinRAR or add its folder to PATH, then run build.bat again.
    exit /b 0
)
echo       using: %RARBIN%
if exist "dist\%APP%.rar" del /q "dist\%APP%.rar"
pushd dist
"%RARBIN%" a -r -s -m5 -ma5 -idq "%APP%.rar" "%APP%\"
set "RARERR=%errorlevel%"
popd
if not "%RARERR%"=="0" (
    echo       WARNING: RAR failed ^(code %RARERR%^).
    exit /b 0
)
echo       created: dist\%APP%.rar
exit /b 0

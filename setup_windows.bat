@echo off
rem ============================================================
rem  setup_windows.bat - install everything on a NEW Windows PC
rem  (Python + libraries + ffmpeg + yt-dlp + OCR models) and run
rem  Put this file next to udp_streamer.py and double-click it.
rem  Internet connection is required.
rem ============================================================
setlocal
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
set "PYV=3.12.8"
set "PYEXE="

call :findpy
if defined PYEXE goto havepy

echo [1/4] Python not found. Trying winget...
where winget >nul 2>&1 && winget install -e --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements
call :findpy
if defined PYEXE goto havepy

echo [1/4] Downloading Python %PYV% installer from python.org ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri 'https://www.python.org/ftp/python/%PYV%/python-%PYV%-amd64.exe' -OutFile '%TEMP%\python_setup.exe'"
if not exist "%TEMP%\python_setup.exe" goto fail
echo Installing Python (silent, current user, with Tcl/Tk) ...
"%TEMP%\python_setup.exe" /quiet InstallAllUsers=0 PrependPath=1 Include_tcltk=1 Include_pip=1 Include_launcher=1
call :findpy
if not defined PYEXE goto fail

:havepy
echo Using Python: %PYEXE%
echo [2/4] Installing Python libraries (this can take several minutes) ...
"%PYEXE%" -m pip install --upgrade pip
"%PYEXE%" -m pip install numpy opencv-python Pillow easyocr yt-dlp
if errorlevel 1 (
  echo.
  echo Library installation failed. Check the internet connection and run this file again.
  goto fail
)
echo [3/4] Downloading ffmpeg, yt-dlp and OCR models ...
"%PYEXE%" udp_streamer.py --install-tools --langs en
echo [4/4] Starting the program ...
start "" "%PYEXE%" udp_streamer.py
goto :eof

:fail
echo.
echo Setup failed. Install Python 3.12 manually from https://www.python.org/downloads/ (tick "Add python.exe to PATH"),
echo then run this file again.
pause
exit /b 1

:findpy
set "PYEXE="
for %%P in ("%LocalAppData%\Programs\Python\Python312\python.exe" "%LocalAppData%\Programs\Python\Python313\python.exe" "%LocalAppData%\Programs\Python\Python311\python.exe" "%ProgramFiles%\Python312\python.exe" "%ProgramFiles%\Python313\python.exe") do (
  if exist "%%~P" if not defined PYEXE set "PYEXE=%%~P"
)
if not defined PYEXE (
  for /f "delims=" %%I in ('where python 2^>nul') do (
    echo %%I | find /i "WindowsApps" >nul || if not defined PYEXE set "PYEXE=%%I"
  )
)
exit /b 0

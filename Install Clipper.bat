@echo off
rem ============================================================================================
rem  Clipper installer: double-click once. Installs everything Clipper needs, makes a desktop
rem  icon, then opens the app. Safe to run again any time (it only adds what's missing / repairs).
rem ============================================================================================
setlocal EnableExtensions
cd /d "%~dp0"
title Installing Clipper
echo.
echo   ==============================
echo     Installing Clipper
echo   ==============================
echo.

rem --- 1. must be run from an extracted folder, not from inside the zip ------------------------
echo "%~dp0" | findstr /i /c:"\AppData\Local\Temp\" >nul
if not errorlevel 1 if not exist "%~dp0clipper\config.py" (
  echo  You opened this from inside the zip file.
  echo  Right-click Clipper.zip - "Extract All..." - then open the extracted Clipper folder
  echo  and double-click "Install Clipper.bat" there.
  echo.
  pause
  exit /b 1
)
if not exist "%~dp0app.py" (
  echo  Can't find app.py next to this installer. Extract the whole zip first, then run this again.
  pause
  exit /b 1
)

rem the folder path goes to PowerShell through an environment variable, so names with ' or & still work
set "CLIPPER_HOME=%~dp0"
if "%CLIPPER_HOME:~-1%"=="\" set "CLIPPER_HOME=%CLIPPER_HOME:~0,-1%"

rem files from a downloaded zip are marked "from the internet"; unmark Clipper's own files
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-ChildItem -LiteralPath $env:CLIPPER_HOME -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue" >nul 2>nul

rem --- 2. Python 3.12 ---------------------------------------------------------------------------
echo [1/5] Python...
set "PYEXE="
if exist ".venv\Scripts\python.exe" goto :have_venv
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PYEXE if exist "%ProgramFiles%\Python312\python.exe" set "PYEXE=%ProgramFiles%\Python312\python.exe"
if not defined PYEXE (
  py -3.12 -c "import sys; print(sys.executable)" >"%TEMP%\clipper_py.txt" 2>nul && set /p PYEXE=<"%TEMP%\clipper_py.txt"
)
if not defined PYEXE (
  echo       Python 3.12 not found - installing it (a few minutes^)...
  winget --version >nul 2>nul
  if not errorlevel 1 winget install --id Python.Python.3.12 -e --scope user --architecture x64 --silent --accept-source-agreements --accept-package-agreements
  if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
  if not defined PYEXE if exist "%ProgramFiles%\Python312\python.exe" set "PYEXE=%ProgramFiles%\Python312\python.exe"
)
if not defined PYEXE (
  rem no winget or winget failed - get the official 64-bit installer from python.org instead
  echo       downloading Python 3.12 from python.org...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol='Tls12'; Invoke-WebRequest 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe' -OutFile (Join-Path $env:TEMP 'clipper-python-setup.exe') -UseBasicParsing"
  if exist "%TEMP%\clipper-python-setup.exe" (
    echo       installing Python 3.12...
    "%TEMP%\clipper-python-setup.exe" /quiet InstallAllUsers=0 PrependPath=0 Include_test=0 Include_launcher=0 Shortcuts=0
    del "%TEMP%\clipper-python-setup.exe" >nul 2>nul
  )
  if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
)
if not defined PYEXE goto :no_python
echo       using %PYEXE%
"%PYEXE%" -m venv .venv
if errorlevel 1 goto :venv_failed
:have_venv
echo       ok

rem --- 3. FFmpeg (video engine) -----------------------------------------------------------------
echo [2/5] FFmpeg (video engine)...
if exist "ffmpeg\bin\ffmpeg.exe" goto :have_ffmpeg
where ffmpeg >nul 2>nul
if not errorlevel 1 goto :have_ffmpeg
dir /b /ad "%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*" >nul 2>nul
if not errorlevel 1 goto :have_ffmpeg
winget --version >nul 2>nul
if errorlevel 1 goto :have_ffmpeg
echo       installing FFmpeg (a few minutes)...
winget install --id Gyan.FFmpeg -e --silent --accept-source-agreements --accept-package-agreements
:have_ffmpeg
rem checked for real after step 3; if it's still missing, it gets downloaded into this folder there
echo       ok

rem --- 4. Clipper's Python packages ---------------------------------------------------------------
echo [3/5] Clipper's parts (first time: 5-10 minutes, needs internet)...
".venv\Scripts\python.exe" -m pip install --upgrade pip --disable-pip-version-check -q
".venv\Scripts\python.exe" -m pip install -r requirements.txt --disable-pip-version-check -q
if errorlevel 1 goto :pip_failed
".venv\Scripts\python.exe" -c "import fastapi, uvicorn, cv2, numpy, PIL, faster_whisper, yt_dlp, playwright" 2>nul
if errorlevel 1 goto :pip_failed
if not exist ".env" if exist ".env.example" copy ".env.example" ".env" >nul
rem can Clipper find FFmpeg? (this is the same check the app does at start)
".venv\Scripts\python.exe" -c "import clipper.config" >nul 2>nul
if not errorlevel 1 goto :ffmpeg_ok
echo       FFmpeg missing - downloading it (about 100 MB)...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol='Tls12'; $z=Join-Path $env:TEMP 'clipper-ffmpeg.zip'; $x=Join-Path $env:TEMP 'clipper-ffmpeg'; Invoke-WebRequest 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip' -OutFile $z -UseBasicParsing; if (Test-Path $x) { Remove-Item $x -Recurse -Force }; Expand-Archive $z $x -Force; $bin = Get-ChildItem $x -Recurse -Filter ffmpeg.exe | Select-Object -First 1; $dst = Join-Path $env:CLIPPER_HOME 'ffmpeg\bin'; New-Item -ItemType Directory -Force $dst | Out-Null; Copy-Item (Join-Path $bin.DirectoryName '*') $dst -Force; Remove-Item $z, $x -Recurse -Force"
".venv\Scripts\python.exe" -c "import clipper.config" >nul 2>nul
if errorlevel 1 goto :no_ffmpeg
:ffmpeg_ok
echo       ok

rem --- 5. shortcuts ---------------------------------------------------------------------------
echo [4/5] Desktop + Start menu shortcuts...
if defined CLIPPER_INSTALL_TEST goto :skip_shortcuts
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$w = New-Object -ComObject WScript.Shell; $here = $env:CLIPPER_HOME;" ^
  "foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {" ^
  "  $l = $w.CreateShortcut((Join-Path $dir 'Clipper.lnk')); $l.TargetPath = Join-Path $here 'start.bat';" ^
  "  $l.WorkingDirectory = $here; $l.IconLocation = (Join-Path $here 'clipper.ico') + ',0'; $l.WindowStyle = 7;" ^
  "  $l.Description = 'Clipper - AI clipping'; $l.Save() }"
:skip_shortcuts
echo       ok

rem --- 6. start -----------------------------------------------------------------------------------
echo [5/5] Done!
echo.
echo   Clipper is installed. Next time, just double-click the "Clipper" icon on your desktop.
echo   Turn on the AI: in Clipper open Settings - AI - "Sign in with my Claude plan"
echo   (or paste your own API key in Settings - Keys). See "START HERE.txt".
echo.
if defined CLIPPER_INSTALL_TEST exit /b 0
start "" "%~dp0start.bat"
timeout /t 8 >nul
exit /b 0

:no_winget
echo.
echo  Windows' app installer (winget) isn't available on this PC.
echo  Install these yourself, then run "Install Clipper.bat" again:
echo    - Python 3.12:  https://www.python.org/downloads/  (tick "Add python.exe to PATH")
echo    - FFmpeg:       https://www.gyan.dev/ffmpeg/builds/
start "" "https://www.python.org/downloads/"
pause
exit /b 1

:no_python
echo.
echo  Python 3.12 couldn't be installed automatically.
echo  Install it from https://www.python.org/downloads/ (tick "Add python.exe to PATH"),
echo  then run "Install Clipper.bat" again.
start "" "https://www.python.org/downloads/"
pause
exit /b 1

:venv_failed
echo.
echo  Couldn't create Clipper's Python environment (.venv). Try running this again; if it keeps
echo  failing, delete the ".venv" folder inside the Clipper folder and run it again.
pause
exit /b 1

:no_ffmpeg
echo.
echo  FFmpeg (Clipper's video engine) couldn't be installed. Check your internet and run
echo  "Install Clipper.bat" again. Or download it yourself from https://www.gyan.dev/ffmpeg/builds/
echo  ("release essentials" zip) and put its bin folder at: %CLIPPER_HOME%\ffmpeg\bin
pause
exit /b 1

:pip_failed
echo.
echo  Installing Clipper's parts failed (see the messages above). Check your internet and run
echo  "Install Clipper.bat" again - it continues where it stopped.
pause
exit /b 1

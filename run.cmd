@echo off
rem Subtle: meetings, dictation and files. Sets up a Python 3.12 venv in %LOCALAPPDATA%\subtle on first run.
setlocal
set "VENV=%LOCALAPPDATA%\subtle\venv"
rem fc cannot open \\wsl.localhost paths, so compare a local copy of requirements.txt.
if not exist "%VENV%" mkdir "%VENV%"
copy /y "%~dp0requirements.txt" "%VENV%\wanted.txt" >nul
fc /b "%VENV%\wanted.txt" "%VENV%\installed.txt" >nul 2>&1
if errorlevel 1 (
  echo Setting up Python 3.12 environment in %VENV% ...
  if not exist "%VENV%\Scripts\python.exe" py -3.12 -m venv "%VENV%" || goto :fail
  "%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -r "%VENV%\wanted.txt" || goto :fail
  move /y "%VENV%\wanted.txt" "%VENV%\installed.txt" >nul
)
set "PYTHONPATH=%~dp0."
rem -P keeps the working folder off sys.path: cmd runs a script from \\wsl.localhost in C:\Windows,
rem and its System folder would hide .NET's System namespace, which the window needs.
if "%~1"=="" goto :window
if /i "%~1"=="--hidden" goto :window
if /i "%~1"=="--classic" goto :window
"%VENV%\Scripts\python.exe" -P -m subtle %*
exit /b
:window
start "" "%VENV%\Scripts\pythonw.exe" -P -m subtle %*
exit /b
:fail
echo Setup failed. Python 3.12 is required: py install 3.12
pause
exit /b 1

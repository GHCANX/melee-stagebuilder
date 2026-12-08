@echo off
REM Melee Stage Builder launcher for Windows.
REM
REM Finds Python 3.10+ (and offers to install it with winget), then runs stagebuilder\prereqs.py, which checks
REM Pillow and .NET 10 and offers to install them, then starts stagebuilder\serve.py with all your arguments.
REM Set STAGEBUILDER_YES=1 to install without asking.
setlocal
set "DIR=%~dp0"
call :find_python
if defined PY goto have_python

if "%STAGEBUILDER_YES%"=="1" goto install_python
set "ANSWER="
set /p "ANSWER=Python 3.10 or newer is required and was not found. Install it with winget? [Y/n] "
if /i "%ANSWER%"=="" goto install_python
if /i "%ANSWER%"=="y" goto install_python
if /i "%ANSWER%"=="yes" goto install_python
goto no_python

:install_python
where winget >nul 2>&1 || goto no_python
winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
REM winget does not update this window's PATH, so also look where a per-user install goes.
call :find_python
if defined PY goto have_python
goto no_python

:have_python
%PY% "%DIR%stagebuilder\prereqs.py" || exit /b 1
%PY% "%DIR%stagebuilder\serve.py" %*
exit /b %ERRORLEVEL%

:no_python
echo error: Stage Builder needs Python 3.10 or newer: https://www.python.org/downloads/
exit /b 1

REM Sets PY to a Python 3.10+ command, or leaves it undefined. "python" alone can be the Microsoft Store
REM stub, which fails the version check below. "python" goes first: it is the one "pip install" on PATH uses.
:find_python
set "PY="
for %%C in ("python" "py -3" "python3") do (
  if not defined PY (
    %%~C -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=%%~C"
  )
)
if defined PY exit /b 0
set "USERPY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist "%USERPY%" "%USERPY%" -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set PY="%USERPY%"
exit /b 0

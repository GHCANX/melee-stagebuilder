@echo off
REM Cross-platform Windows launcher for Melee Stage Builder.
REM Passes all arguments through to stagebuilder\serve.py.
setlocal
set "DIR=%~dp0"
where py >nul 2>&1 && (py -3 "%DIR%stagebuilder\serve.py" %* & exit /b %ERRORLEVEL%)
where python >nul 2>&1 && (python "%DIR%stagebuilder\serve.py" %* & exit /b %ERRORLEVEL%)
echo error: Python 3 is required
exit /b 1

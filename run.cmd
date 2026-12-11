@echo off
chcp 65001 >nul
setlocal
set "ROOT=%~dp0"
set "PYTHONPATH=%ROOT%src"

if exist "%ROOT%.venv\Scripts\python.exe" goto :venv
if defined LOCSIM_PYTHON goto :envpy
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 -m locsim.cli %*
  goto :done
)
python -m locsim.cli %*
goto :done

:venv
"%ROOT%.venv\Scripts\python.exe" -m locsim.cli %*
goto :done

:envpy
"%LOCSIM_PYTHON%" -m locsim.cli %*

:done
set "RC=%ERRORLEVEL%"
if "%~1"=="" pause
exit /b %RC%

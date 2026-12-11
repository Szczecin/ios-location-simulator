@echo off
chcp 65001 >nul
setlocal
set "ROOT=%~dp0.."
cd /d "%ROOT%"

set "PY=%LOCSIM_PYTHON%"
if "%PY%"=="" (
  if exist "%ROOT%\.venv\Scripts\python.exe" (
    set "PY=%ROOT%\.venv\Scripts\python.exe"
  ) else (
    where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
  )
)

echo [1/2] 检查依赖…
%PY% -m PyInstaller --version >nul 2>nul
if errorlevel 1 (
  echo    缺少 pyinstaller，正在安装…
  %PY% -m pip install -U pyinstaller || goto :fail
)

echo [2/2] 打包…
%PY% -m PyInstaller --noconfirm --clean --onefile --noconsole ^
  --name LocSim ^
  --icon assets/icon.ico ^
  --paths src ^
  --add-data "src/locsim/assets;locsim/assets" ^
  --distpath dist --workpath build ^
  scripts/launcher.py || goto :fail

echo.
echo 完成：%ROOT%\dist\LocSim.exe
pause
exit /b 0

:fail
echo.
echo 打包失败，请检查上面的日志。
pause
exit /b 1

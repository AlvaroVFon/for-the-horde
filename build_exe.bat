@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo Primero ejecuta run.bat al menos una vez.
  pause
  exit /b 1
)

echo Instalando PyInstaller...
".venv\Scripts\python.exe" -m pip install --quiet -r requirements-dev.txt
if errorlevel 1 goto :error

echo Generando dist\ForTheHorde.exe ...
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "ForTheHorde" ^
  --collect-submodules mss ^
  --exclude-module tkinter.test ^
  for_the_horde_launcher.py
if errorlevel 1 goto :error

echo.
echo Listo: dist\ForTheHorde.exe
echo La carpeta data\ con config y calibracion se crea junto al .exe.
pause
goto :eof

:error
echo.
echo La compilacion ha fallado.
pause
exit /b 1

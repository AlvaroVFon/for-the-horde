@echo off
setlocal
cd /d "%~dp0"

set "PYEXE="
where py >nul 2>nul && set "PYEXE=py -3"
if not defined PYEXE (
  where python >nul 2>nul && set "PYEXE=python"
)
if not defined PYEXE (
  echo.
  echo No encuentro Python 3.11 o superior.
  echo Instalalo desde https://www.python.org/downloads/windows/
  echo y marca la casilla "Add python.exe to PATH" durante la instalacion.
  echo.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creando entorno virtual...
  %PYEXE% -m venv .venv
  if errorlevel 1 goto :error
)

echo Instalando dependencias...
".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt
if errorlevel 1 goto :error

".venv\Scripts\python.exe" -m for_the_horde %*
goto :eof

:error
echo.
echo Algo ha fallado preparando el entorno. Revisa los mensajes de arriba.
pause
exit /b 1

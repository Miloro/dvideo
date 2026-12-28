@echo off
rem Windows: crea dist\Guardaclip\Guardaclip.exe (requiere Python 3.11 o superior).
cd /d "%~dp0"
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
if not exist .venv-win %PY% -m venv .venv-win || goto :error
.venv-win\Scripts\python -m pip install -U -r requirements.txt pyinstaller || goto :error
.venv-win\Scripts\python build.py || goto :error
echo.
echo Listo: dist\Guardaclip\Guardaclip.exe
pause
exit /b 0
:error
echo.
echo Hubo un error. Revisa que Python este instalado.
pause
exit /b 1

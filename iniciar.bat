@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  py -3 -m venv .venv || python -m venv .venv
)
if not exist .venv\Scripts\python.exe goto error
if not exist .venv\patio-v1.ok (
  .venv\Scripts\python.exe -m pip install -r requirements.txt || goto error
  echo instalado > .venv\patio-v1.ok
)
.venv\Scripts\python.exe app.py
if errorlevel 1 goto error
exit /b
:error
echo Revisa la instalacion de Python 3.11 o posterior y la conexion a Internet.
pause

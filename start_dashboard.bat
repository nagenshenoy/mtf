@echo off
cd /d "%~dp0"
set PY=python
where py >nul 2>nul && set PY=py
echo Serving this folder at http://localhost:8000  (close this window to stop)
start "" cmd /c "timeout /t 2 >nul & start http://localhost:8000/mtf_dashboard.html"
%PY% -m http.server 8000

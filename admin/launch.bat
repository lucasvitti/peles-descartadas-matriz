@echo off
REM Double-click to launch the kombucha admin panel.
REM First run: install Flask via `pip install flask`.

cd /d "%~dp0"
start "" http://127.0.0.1:5000
python kombucha_admin.py
pause

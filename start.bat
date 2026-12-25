@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe py -3.12 -m venv .venv || goto failed
rem The list of installed libraries is kept, so a changed requirements.txt is installed on the next start.
fc /b requirements.txt .venv\installed.txt >nul 2>&1 && goto run
echo Installing the libraries. The first time this downloads about 1 GB.
.venv\Scripts\python -m pip install --disable-pip-version-check -r requirements.txt || goto failed
copy /y requirements.txt .venv\installed.txt >nul

:run
.venv\Scripts\python run.py
if errorlevel 1 pause
exit /b

:failed
echo.
echo Setup failed. Check that Python 3.12 is installed and the computer is online, then start this file again.
pause
exit /b 1

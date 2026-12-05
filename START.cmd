@echo off
setlocal
cd /d "%~dp0"
where python >nul 2>nul || goto :missing
python -c "import sys; sys.exit(sys.version_info < (3,10))" || goto :missing
python -X utf8 start.py
pause
exit /b
:missing
echo Install Python 3.10 or later from python.org and select Add python.exe to PATH.
pause
exit /b 1

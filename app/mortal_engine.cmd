@echo off
setlocal
"%RATING_MORTAL_PYTHON%" -I -B -X utf8 "%~dp0mortal_engine.py" %1
exit /b %errorlevel%

@echo off
rem Starts the Unlimited-SVG UI. Optional: drop an image file onto this file.
"%~dp0.venv-svg-hf\Scripts\python.exe" "%~dp0svg_ui.py" %*
if errorlevel 1 pause

@echo off
setlocal
set "PYTHON=%~dp0external\asr_runtime\python312_embed\python.exe"
if not exist "%PYTHON%" (
  echo Bundled Python runtime was not found: "%PYTHON%" 1>&2
  exit /b 2
)
"%PYTHON%" "%~dp0asr_gigaam_transcribe.py" %*
exit /b %errorlevel%

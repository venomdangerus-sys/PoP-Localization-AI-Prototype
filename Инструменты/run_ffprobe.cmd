@echo off
setlocal
set "BIN_DIR=%~dp0external\ffmpeg\bin"
if not exist "%BIN_DIR%\ffprobe.exe" (
  echo Bundled ffprobe was not found: "%BIN_DIR%" 1>&2
  exit /b 2
)
"%BIN_DIR%\ffprobe.exe" %*
exit /b %errorlevel%

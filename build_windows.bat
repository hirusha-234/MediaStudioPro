@echo off
setlocal
call .venv\Scripts\activate.bat

pip install --upgrade pyinstaller certifi

pyinstaller --noconfirm --clean --windowed --name "MediaStudioPro" ^
  --collect-all customtkinter ^
  --collect-all faster_whisper ^
  --collect-all ctranslate2 ^
  --collect-all onnxruntime ^
  --collect-all huggingface_hub ^
  --collect-all tokenizers ^
  --collect-all av ^
  --collect-all certifi ^
  --collect-all static_ffmpeg ^
  main.py

if errorlevel 1 (
    echo Build failed!
    pause
    exit /b 1
)

mkdir "dist\MediaStudioPro\bin" 2>nul
for /f "delims=" %%i in ('where ffmpeg 2^>nul') do (
    copy /Y "%%~dpiffmpeg.exe" "dist\MediaStudioPro\bin\" >nul
    copy /Y "%%~dpiffprobe.exe" "dist\MediaStudioPro\bin\" >nul
    goto :copied_ff
)
:copied_ff

echo.
echo Build complete! Folder ready at: dist\MediaStudioPro\
pause
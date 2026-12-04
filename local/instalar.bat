@echo off
chcp 65001 >nul
echo === Generador de clips en tu tarjeta grafica (Wan 2.2) ===
cd /d "%~dp0"
where python >nul 2>nul || winget install -e --id Python.Python.3.11 --accept-package-agreements --accept-source-agreements
where ffmpeg >nul 2>nul || winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
if not exist .venv python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu124
pip install "diffusers>=0.35" transformers accelerate sentencepiece ftfy imageio imageio-ffmpeg requests pillow
if not exist config.json copy config.example.json config.json
echo.
echo Listo. Abre config.json y pega tu clave de la app en "clave".
echo Para probar: generar.bat   (la primera vez descarga el modelo, unos 20 GB)
pause

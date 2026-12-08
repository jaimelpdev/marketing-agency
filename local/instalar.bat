@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
echo === Generador de clips en tu tarjeta grafica (Wan 2.2) ===
cd /d "%~dp0"

rem --- Python 3.11 (con el lanzador "py"; el "python" de la Microsoft Store no sirve) ---
py -3.11 --version >nul 2>nul
if errorlevel 1 (
  echo Instalando Python 3.11...
  winget install -e --id Python.Python.3.11 --accept-package-agreements --accept-source-agreements
  echo.
  echo Python instalado. CIERRA esta ventana y vuelve a abrir instalar.bat para seguir.
  pause
  exit /b
)
rem --- ffmpeg y git ---
ffmpeg -version >nul 2>nul
if errorlevel 1 (
  winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
  set REABRIR=1
)
git --version >nul 2>nul
if errorlevel 1 (
  winget install -e --id Git.Git --accept-package-agreements --accept-source-agreements
  set REABRIR=1
)
if defined REABRIR (
  echo.
  echo Se han instalado programas nuevos. CIERRA esta ventana y vuelve a abrir instalar.bat para seguir.
  pause
  exit /b
)

rem --- tarjeta grafica: las RTX 50 necesitan PyTorch para CUDA 12.8 ---
set IDX=cu124
for /f "tokens=1 delims=." %%c in ('nvidia-smi --query-gpu=compute_cap --format=csv^,noheader 2^>nul') do set CC=%%c
if "!CC!"=="12" set IDX=cu128
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
echo Usando PyTorch !IDX!
echo Recuerda: el modelo ocupa unos 25 GB en el disco C: (carpeta de usuario\.cache\huggingface).

if not exist .venv py -3.11 -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install torch torchvision --index-url https://download.pytorch.org/whl/!IDX!
rem el modelo necesita diffusers de la rama principal (lo dice su ficha en Hugging Face)
pip install git+https://github.com/huggingface/diffusers transformers accelerate sentencepiece ftfy imageio imageio-ffmpeg requests pillow
if not exist config.json copy config.example.json config.json
echo.
echo Listo. Abre config.json y pega tu clave de la app en "clave".
echo Primero haz la prueba rapida: probar.bat
pause

@echo off
rem Se queda generando clips cada 20 minutos mientras el PC esté encendido (ponlo en el Inicio de Windows si quieres)
chcp 65001 >nul
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python gpu_worker.py --bucle

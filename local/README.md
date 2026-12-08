# Clips de vídeo en tu tarjeta gráfica

Cuando tu PC está encendido, este programa hace los clips de la agencia con **Wan 2.2** en tu gráfica NVIDIA:
sin cupo, con más calidad que Hugging Face y animando fotogramas de tu galería (tu simulador, tu escenario).
Los sube a la agencia igual que Google Flow: la agencia los revisa, los monta con la voz y los programa.

## Instalar (una vez)
1. Copia esta carpeta `local` a tu PC (o usa la del repositorio clonado).
2. Doble clic en `instalar.bat` (instala Python, ffmpeg y las librerías).
3. Abre `config.json` y pega en `"clave"` la clave con la que entras en la app de la agencia.

## Usar
- `probar.bat` → prueba rápida: un clip de baja calidad en `prueba.mp4`, sin subir nada (hazla primero).
- `generar.bat` → hace los clips que falten y termina.
- `vigilar.bat` → se queda haciéndolos cada 20 minutos mientras el PC esté encendido.

La primera vez descarga el modelo (unos 20 GB). Con 24 GB de memoria gráfica, cada clip tarda unos minutos;
con 12-16 GB funciona más lento. En `config.json`, `"pasos"` sube o baja la calidad (30 rápido · 50 máxima).
Todo queda anotado en `gpu_worker.log`.

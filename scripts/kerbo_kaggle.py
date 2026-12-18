"""Kerbo hablando con calidad (InfiniteTalk en ComfyUI) en la GPU gratuita de Kaggle (unas 30 h a la semana).
Necesita los secretos KAGGLE_USERNAME y KAGGLE_KEY (cuenta de Kaggle verificada con el teléfono, para tener GPU e internet).

    hablar(imagen, wav, salida.mp4) → ruta del vídeo o None"""
import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def disponible():
    return bool(os.environ.get("KAGGLE_USERNAME", "").strip() and os.environ.get("KAGGLE_KEY", "").strip())


def _env():
    """Kaggle tiene dos tipos de credencial: el token nuevo («Generate New Token», KAGGLE_API_TOKEN) y el antiguo
    usuario + clave (kaggle.json). Con lo guardado en KAGGLE_KEY se prueban las dos."""
    env = dict(os.environ)
    k = env.get("KAGGLE_KEY", "").strip()
    u = env.get("KAGGLE_USERNAME", "").strip()
    if k:
        env.setdefault("KAGGLE_API_TOKEN", k)
        d = Path.home() / ".kaggle"
        d.mkdir(exist_ok=True)
        (d / "access_token").write_text(k, encoding="utf-8")
        (d / "kaggle.json").write_text(json.dumps({"username": u, "key": k}), encoding="utf-8")
        for f in ("access_token", "kaggle.json"):
            os.chmod(d / f, 0o600)
    return env


def _kaggle(*args, check=True):
    r = subprocess.run(["kaggle", *args], capture_output=True, text=True, env=_env())
    if check and r.returncode:
        raise RuntimeError((r.stderr or r.stdout)[-800:])
    return (r.stdout or "") + (r.stderr or "")


def hablar(imagen, wav, out, log=print, prompt=None, espera_max=110 * 60):
    if not disponible():
        log("  Kaggle no configurado (faltan KAGGLE_USERNAME / KAGGLE_KEY)")
        return None
    user = os.environ["KAGGLE_USERNAME"].strip()
    slug = "kerbo-habla"
    datos = {"img": base64.b64encode(Path(imagen).read_bytes()).decode(), "wav": base64.b64encode(Path(wav).read_bytes()).decode()}
    if prompt:
        datos["prompt"] = prompt
    code = (RAIZ / "kaggle" / "kerbo_infinitetalk.py").read_text(encoding="utf-8").replace(
        "__KERBO_DATA__", base64.b64encode(json.dumps(datos).encode()).decode())
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "kerbo.py").write_text(code, encoding="utf-8")
        (d / "kernel-metadata.json").write_text(json.dumps({
            "id": f"{user}/{slug}", "title": "kerbo habla", "code_file": "kerbo.py", "language": "python",
            "kernel_type": "script", "is_private": True, "enable_gpu": True, "enable_internet": True,
            "dataset_sources": [], "competition_sources": [], "kernel_sources": [], "model_sources": [],
            "machine_shape": "NvidiaTeslaT4"}), encoding="utf-8")
        log("  ☁ Kaggle: subo el trabajo de Kerbo")
        res = _kaggle("kernels", "push", "-p", str(d)).strip()
        log("   " + res[-300:])
        if "error" in res.lower():  # p. ej. cuenta demasiado nueva: no tiene sentido esperar
            return None
    t0 = time.time()
    estado = ""
    while time.time() - t0 < espera_max:
        time.sleep(45)
        txt = _kaggle("kernels", "status", f"{user}/{slug}", check=False)
        m = re.search(r'status "?([A-Za-z_.]+)', txt)
        estado = (m.group(1) if m else txt.strip()[-80:]).lower().replace("kernelworkerstatus.", "")
        if any(k in estado for k in ("complete", "error", "cancel")):
            break
    log(f"  ☁ Kaggle: {estado} en {int(time.time() - t0)} s")
    with tempfile.TemporaryDirectory() as d:
        _kaggle("kernels", "output", f"{user}/{slug}", "-p", d, check=False)
        mp4 = Path(d) / "kerbo.mp4"
        logs = list(Path(d).glob("*.log"))
        if logs:
            txt = logs[0].read_text(encoding="utf-8", errors="ignore")
            (RAIZ / "content" / "avatar" / "kaggle-log.txt").write_text(txt[-20000:], encoding="utf-8")
        if mp4.exists():
            shutil.copy(mp4, out)
            return out
    return None

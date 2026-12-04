"""Vídeo con IA sin el PC del dueño: modelos abiertos de vídeo (Wan 2.2 y parecidos) en Spaces de Hugging Face con
ZeroGPU, llamados desde GitHub Actions con el token gratuito del dueño (HF_TOKEN). La cuenta gratuita trae unos minutos
de GPU al día: da para unos 3-5 clips de ~5 s. Se anima un fotograma de la galería de Veo (imagen → vídeo), así se
mantienen el mismo simulador, el escenario y la persona.

Los Spaces cambian a menudo: se prueba la lista HF_VIDEO_SPACES en orden y se descubre su API sola."""
import os
import shutil
import subprocess
from pathlib import Path

SPACES = [s.strip() for s in os.environ.get("HF_VIDEO_SPACES", "zerogpu-aoti/wan2-2-fp8da-aoti-faster,"
                                                                   "multimodalart/wan-2-2-first-last-frame,"
                                                                   "Lightricks/ltx-video-distilled").split(",") if s.strip()]
NEG = ("text, watermark, logo, brand, letters, numbers, garbled screen, flickering display, changing digits, glitch, "
       "deformed hands, extra fingers, blurry, low quality, distorted face, car spinning, upside down, stutter")
AGOTADO = {"v": False}  # cupo de GPU del día agotado: no seguir intentando en esta ejecución


def disponible():
    return bool(os.environ.get("HF_TOKEN", "").strip()) and not AGOTADO["v"]


def _mp4(res):
    """Busca la ruta del vídeo en la respuesta de gradio (tupla, dict o ruta)."""
    if isinstance(res, str) and res.lower().endswith((".mp4", ".webm", ".mov")) and Path(res).exists():
        return res
    if isinstance(res, dict):
        for k in ("video", "path", "value", "name"):
            r = _mp4(res.get(k))
            if r:
                return r
    if isinstance(res, (list, tuple)):
        for x in res:
            r = _mp4(x)
            if r:
                return r
    return None


def _kwargs(params, prompt, image, dur):
    from gradio_client import handle_file
    kw = {}
    for p in params:
        n = str(p.get("parameter_name") or p.get("label") or "").lower()
        if not n:
            continue
        if "negative" in n:
            kw[p["parameter_name"]] = NEG
        elif "prompt" in n:
            kw[p["parameter_name"]] = prompt
        elif "image" in n and "last" not in n and "end" not in n:
            if image is None:
                return None
            kw[p["parameter_name"]] = handle_file(str(image))
        elif "duration" in n or n in ("seconds", "length_seconds"):
            kw[p["parameter_name"]] = float(min(5, max(2, dur)))
        elif n in ("height",):
            kw[p["parameter_name"]] = 832
        elif n in ("width",):
            kw[p["parameter_name"]] = 480
        elif "seed" in n and "random" in n:
            kw[p["parameter_name"]] = True
    return kw


def generar(prompt, image, out, dur=5, log=print):
    """Genera un clip (imagen → vídeo si hay imagen; si no, texto → vídeo). Devuelve la ruta o None."""
    if not disponible():
        return None
    from gradio_client import Client
    tok = os.environ["HF_TOKEN"].strip()
    for sp in SPACES:
        try:
            try:
                c = Client(sp, token=tok, verbose=False)  # gradio_client ≥ 1.x
            except TypeError:
                c = Client(sp, hf_token=tok, verbose=False)
            api = c.view_api(return_format="dict", print_info=False)
        except Exception as e:  # noqa: BLE001
            log(f"    · Hugging Face {sp}: no disponible ({str(e)[:90]})")
            continue
        for name, ep in (api.get("named_endpoints") or {}).items():
            kw = _kwargs(ep.get("parameters") or [], prompt, image, dur)
            if not kw or not any("prompt" in k.lower() for k in kw):
                continue
            try:
                res = c.predict(api_name=name, **kw)
            except Exception as e:  # noqa: BLE001
                msg = str(e)
                log(f"    · Hugging Face {sp}{name}: {msg[:140]}")
                if "quota" in msg.lower() or "gpu" in msg.lower() and "exceeded" in msg.lower():
                    AGOTADO["v"] = True
                    return None
                continue
            src = _mp4(res)
            if not src:
                continue
            shutil.copy(src, out)
            log(f"    🤖 Clip con {sp.split('/')[-1]} ({name})")
            return out
    return None


def a_vertical(src, out, dur):
    """Al formato de los clips de Veo: 720x1280, la duración pedida (se ralentiza si el clip es corto) y audio mudo."""
    from daily import probe_duration
    d = probe_duration(src) or dur
    f = max(1.0, min(1.15, dur / d))  # casi sin ralentizar: más lento se nota a saltos
    dur = min(dur, d * f)
    # los modelos abiertos sacan 16-24 fps: se interpolan a 30 para que no vaya «lagueado»
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                    "-filter_complex", f"[0:v]setpts={f:.3f}*PTS,scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,"
                                       f"minterpolate=fps=30:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1[v]",
                    "-map", "[v]", "-map", "1:a:0", "-t", f"{dur:.2f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)], check=True)
    return out

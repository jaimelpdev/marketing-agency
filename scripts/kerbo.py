"""Kerbo, la mascota animada de LAPRIQ (personaje 3D estilizado, no fotorrealista: no hace falta etiqueta de IA).

Se pide escribiendo content/avatar/pedido.json (lo lanza el flujo «Kerbo» al subirlo):
  {"paso": "retratos"}                         → 3 diseños: content/avatar/kerbo-1.jpg … kerbo-3.jpg
  {"paso": "video", "retrato": "kerbo-2.jpg",
   "texto": "¿Sabías que…?"}                   → content/avatar/kerbo-prueba.mp4 (habla con la voz de la agencia)
"""
import base64
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import daily  # noqa: E402

DIR = daily.CONTENT / "avatar"
SPACES = [s.strip() for s in os.environ.get("KERBO_SPACES", "acvlab/FantasyTalking,fffiloni/EchoMimic,"
                                                               ""
                                                               "lulavc/AnimaStudio").split(",") if s.strip()]

# ajustes para que quepa en el tiempo de GPU de la cuenta gratuita (clip corto, menos pasos y menos resolución)
LIGERO = {"max_num_frames": 81, "inference_steps": 18, "image_size": 512, "steps": 12, "length": 100,
          "width": 512, "height": 512, "context_frames": 12, "num_inference_steps": 16, "max_seconds": 4}

BASE = ("stylized 3D animated character render, original cartoon mascot in the style of a modern animated feature film, "
        "clearly not a real person, big expressive eyes, smooth stylized skin, soft studio lighting, "
        "young man around 23 years old named Kerbo, a friendly sim racing coach, wearing a plain red and black hoodie with no logos and no text, "
        "head and shoulders portrait facing the camera, looking straight into the lens, mouth closed with a slight confident smile, "
        "face centered in the upper half of a vertical frame, background: a softly blurred home sim racing setup with a steering wheel and a monitor, "
        "red and dark grey colour palette, no text, no letters, no watermark, no logo")
VARIANTES = [
    "short dark brown messy hair, light stubble, warm brown eyes",
    "short curly black hair, racing headset resting around his neck, hazel eyes",
    "dark hair with a short quiff, a black cap worn backwards, green eyes, small freckles",
]


def _guardar(data_url, out):
    raw = base64.b64decode(data_url.split(",", 1)[1])
    tmp = out.with_suffix(".src")
    tmp.write_bytes(raw)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(tmp), "-q:v", "3", str(out)], check=True)
    tmp.unlink()


def _hf_imagen(prompt, seed, out):
    """FLUX en un Space gratuito de Hugging Face (con el token del dueño)."""
    from gradio_client import Client
    tok = os.environ.get("HF_TOKEN", "").strip() or None
    for sp in [x.strip() for x in os.environ.get("KERBO_IMG_SPACES", "black-forest-labs/FLUX.1-schnell,black-forest-labs/FLUX.1-dev").split(",") if x.strip()]:
        try:
            c = Client(sp, token=tok, verbose=False)
            api = c.view_api(return_format="dict", print_info=False)
        except Exception as e:  # noqa: BLE001
            daily.log(f"· {sp}: no disponible ({str(e)[:120]})")
            continue
        for name, ep in (api.get("named_endpoints") or {}).items():
            ps = [str(x.get("parameter_name") or "") for x in ep.get("parameters") or []]
            if "prompt" not in [x.lower() for x in ps]:
                continue
            kw = {"prompt": prompt}
            for n in ps:
                l = n.lower()
                if l == "seed":
                    kw[n] = seed
                elif "randomize" in l:
                    kw[n] = False
                elif l == "width":
                    kw[n] = 768
                elif l == "height":
                    kw[n] = 1344
            try:
                res = c.predict(api_name=name, **kw)
            except Exception as e:  # noqa: BLE001
                daily.log(f"  ✗ {sp}{name}: {str(e)[:200]}")
                continue
            src = res[0] if isinstance(res, (list, tuple)) else res
            if isinstance(src, dict):
                src = src.get("path") or src.get("value")
            if src and Path(str(src)).exists():
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-q:v", "3", str(out)], check=True)
                daily.log(f"  🖼 con {sp}")
                return True
    return False


def retratos():
    hechos = []
    for i, v in enumerate(VARIANTES, 1):
        prompt = f"{BASE}, {v}"
        for seed in (101 * i, 101 * i + 7, 101 * i + 13):
            out = DIR / f"kerbo-{i}.jpg"
            d = daily.gen_image_worker(prompt, seed, daily.log) or daily.gen_pollinations(prompt, seed, daily.log)
            if d:
                _guardar(d, out)
            if d or _hf_imagen(prompt, seed, out):
                hechos.append(out.name)
                daily.log(f"🎨 {out.name}: {v}")
                break
    return hechos


def _voz(texto, out):
    import voz
    try:
        import re
        frases = [f for f in re.split(r"(?<=[.!?])\s+", texto.strip()) if f] or [texto]
        if len(frases) < 2:
            frases = [texto, "Vamos."]
        r = [x for x in voz.lines(frases, "hombre", "normal", DIR / "_voz", daily.log) if x]
        lst = DIR / "_voz" / "lista.txt"
        lst.write_text("".join(f"file '{Path(m).resolve()}'\n" for m, _ in r), encoding="utf-8")
        src = str(DIR / "_voz" / "todo.mp3")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-af", "apad=pad_dur=0.15", src], check=True)
    except Exception as e:  # noqa: BLE001
        daily.log("  Voz de Gemini no disponible, uso edge-tts:", e)
        src = str(DIR / "_voz" / "edge.mp3")
        (DIR / "_voz").mkdir(exist_ok=True)
        subprocess.run([sys.executable, "-m", "edge_tts", "--voice", "es-ES-AlvaroNeural", "--text", texto,
                        "--write-media", src], check=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-ar", "24000", "-ac", "1", str(out)], check=True)
    return out


def video(retrato, texto):
    from gradio_client import Client, handle_file
    img = DIR / retrato
    wav = _voz(texto, DIR / "kerbo-prueba.wav")
    tok = os.environ.get("HF_TOKEN", "").strip()
    hechos = []
    for sp in SPACES:
        try:
            c = Client(sp, token=tok or None, verbose=False)
            api = c.view_api(return_format="dict", print_info=False)
        except Exception as e:  # noqa: BLE001
            daily.log(f"· {sp}: no disponible ({str(e)[:120]})")
            continue
        eps = api.get("named_endpoints") or {}
        daily.log(f"· {sp}: endpoints {list(eps)}")
        for name, ep in eps.items():
            ps = ep.get("parameters") or []
            nombres = [str(p.get("parameter_name") or "").lower() for p in ps]
            daily.log(f"  {name}: {nombres}")
            IMG = {"uploaded_img", "image_path", "source_image_path", "portrait_image", "image", "portrait", "img", "input_image"}
            AUD = {"uploaded_audio", "audio_path", "driving_audio_path", "speech_audio", "audio", "input_audio", "audio_file"}
            es_img = lambda n: n in IMG  # noqa: E731
            es_aud = lambda n: n in AUD  # noqa: E731
            if not any(es_img(n) for n in nombres) or not any(es_aud(n) for n in nombres):
                continue
            kw = {}
            for p in ps:
                n = str(p.get("parameter_name") or "")
                l = n.lower()
                if es_img(l) and not es_aud(l):
                    kw[n] = handle_file(str(img))
                elif es_aud(l):
                    kw[n] = handle_file(str(wav))
                elif "aspect" in l:
                    kw[n] = "9:16"
                elif l in LIGERO:
                    kw[n] = LIGERO[l]
                elif l == "prompt":
                    kw[n] = ("a stylized 3D animated cartoon young man talking to the camera, natural lip movement, "
                             "friendly expression, subtle head movement, high quality animation")
            daily.log(f"  → {name} con {list(kw)} (parámetros: {nombres})")
            try:
                res = c.predict(api_name=name, **kw)
            except Exception as e:  # noqa: BLE001
                daily.log(f"  ✗ {name}: {str(e)[:300]}")
                continue
            import hf_video
            src = hf_video._mp4(res)
            if src:
                out = DIR / f"kerbo-prueba-{sp.split('/')[-1].lower()}.mp4"
                shutil.copy(src, out)
                daily.log(f"🎬 {out.name} con {sp} ({name})")
                hechos.append(out.name)
                break
            daily.log(f"  ? respuesta sin vídeo: {str(res)[:300]}")
    return hechos


BOCAS = {
    "m": "Make the character close his lips gently together, relaxed neutral mouth.",
    "medio": "Make the character open his mouth slightly, as if in the middle of speaking.",
    "a": "Make the character open his mouth moderately as if saying 'ah' in a calm conversation, relaxed jaw, upper teeth slightly visible. Not shouting, not surprised, natural talking expression.",
    "o": "Make the character round his lips as if saying 'oh'.",
    "e": "Make the character open his mouth in a wide shape as if saying 'eh', teeth visible.",
    "parpadeo": "Make the character close both eyes as if blinking, mouth gently closed.",
}
FIJO = (" Keep everything else exactly the same: same character, same face shape, same hair, same hoodie with the same text, "
        "same pose, same camera framing, same lighting and same background.")


def _editar(img, prompt, out, seed=7):
    from gradio_client import Client, handle_file
    tok = os.environ.get("HF_TOKEN", "").strip() or None
    for sp in [x.strip() for x in os.environ.get("KERBO_EDIT_SPACES", "black-forest-labs/FLUX.1-Kontext-Dev,Qwen/Qwen-Image-Edit").split(",") if x.strip()]:
        try:
            c = Client(sp, token=tok, verbose=False)
            api = c.view_api(return_format="dict", print_info=False)
        except Exception as e:  # noqa: BLE001
            daily.log(f"· {sp}: no disponible ({str(e)[:120]})")
            continue
        for name, ep in (api.get("named_endpoints") or {}).items():
            ps = [str(x.get("parameter_name") or "") for x in ep.get("parameters") or []]
            low = [x.lower() for x in ps]
            if "prompt" not in low or not any("image" in x for x in low):
                continue
            kw = {}
            for n in ps:
                l = n.lower()
                if "image" in l and "num" not in l:
                    kw[n] = handle_file(str(img))
                elif l == "prompt":
                    kw[n] = prompt
                elif l == "seed":
                    kw[n] = seed
                elif "randomize" in l:
                    kw[n] = False
            try:
                res = c.predict(api_name=name, **kw)
            except Exception as e:  # noqa: BLE001
                daily.log(f"  ✗ {sp}{name}: {str(e)[:200]}")
                continue
            src = res[0] if isinstance(res, (list, tuple)) else res
            if isinstance(src, dict):
                src = src.get("path") or src.get("value") or src.get("image")
            if isinstance(src, dict):
                src = src.get("path")
            if src and Path(str(src)).exists():
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-q:v", "2", str(out)], check=True)
                daily.log(f"  🖌 {out.name} con {sp}{name}")
                return True
            daily.log(f"  ? {sp}{name}: {str(res)[:200]}")
    return False


def bocas(retrato):
    img = DIR / retrato
    hechos = []
    for k, p in BOCAS.items():
        out = DIR / f"kerbo-{k}.jpg"
        if out.exists():  # ya hecha y revisada
            continue
        if _editar(img, p + FIJO, out):
            hechos.append(out.name)
    return hechos


def main():
    f = DIR / "pedido.json"
    if not f.exists():
        return
    p = json.loads(f.read_text(encoding="utf-8"))
    DIR.mkdir(parents=True, exist_ok=True)
    try:
        r = _paso(p)
    except Exception as e:  # noqa: BLE001
        import traceback
        daily.log("✗", traceback.format_exc()[-1500:])
        r = None
    (DIR / "resultado.json").write_text(json.dumps({"paso": p.get("paso"), "ok": bool(r), "res": r}, ensure_ascii=False), encoding="utf-8")
    shutil.rmtree(DIR / "_voz", ignore_errors=True)
    f.unlink()


def _paso(p):
    if p.get("paso") == "retratos":
        r = retratos()
    elif p.get("paso") == "bocas":
        r = bocas(p.get("retrato", "kerbo-2.jpg"))
    elif p.get("paso") == "kaggle":
        import kerbo_kaggle
        wav = _voz(p.get("texto", "¡Hola! Soy Kerbo, de LAPRIQ."), DIR / "kerbo-prueba.wav")
        r = kerbo_kaggle.hablar(DIR / p.get("retrato", "kerbo-2.jpg"), wav, DIR / "kerbo-kaggle.mp4", daily.log)
        r = r and r.name
    elif p.get("paso") == "video":
        r = video(p.get("retrato", "kerbo-1.jpg"), p.get("texto", "¡Hola! Soy Kerbo, de LAPRIQ."))
    else:
        r = None
    return r


if __name__ == "__main__":
    main()

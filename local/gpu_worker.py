"""Generador de clips en TU tarjeta gráfica (Windows/Linux con NVIDIA), para cuando el PC está encendido.

Hace lo mismo que Google Flow, pero con Wan 2.2 (modelo abierto) en tu GPU, sin cupo y con más calidad:
  1. Pide a la agencia los guiones de vídeo a los que les faltan clips (los de la bolsa y los que esperan Veo).
  2. Para cada clip: coge de la galería de la agencia un fotograma que encaje (tu simulador, tu escenario) y lo anima
     con Wan 2.2 (imagen → vídeo). Si no hay fotograma, texto → vídeo.
  3. Mejora el clip (vertical 720x1280, interpolado a 30 fps) y lo sube a la agencia como si fuera de Flow:
     la agencia lo revisa con visión, lo monta con la voz y lo programa.

Uso:  python gpu_worker.py            (una pasada: hace los clips que falten y termina)
      python gpu_worker.py --bucle    (se queda vigilando cada 20 min mientras el PC esté encendido)
Configuración: config.json junto a este archivo (copia config.example.json)."""
import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import requests

AQUI = Path(__file__).resolve().parent
CFG = json.loads((AQUI / "config.json").read_text(encoding="utf-8"))
API = CFG.get("api", "https://agencia-marketing.lopezsimrace29.workers.dev").rstrip("/")
KEY = CFG["clave"]
GALERIA = CFG.get("galeria_json", "https://raw.githubusercontent.com/jaimelpdev/marketing-agency/main/content/users/{uid}/galeria.json")
MODELO = CFG.get("modelo", "Wan-AI/Wan2.2-TI2V-5B-Diffusers")
PASOS = int(CFG.get("pasos", 40))  # más pasos = más calidad y más lento (30-50)
MAX_CLIPS = int(CFG.get("max_clips_por_pasada", 12))
NEG = ("texto, subtítulos, marca de agua, logotipo, logo de marca, letras, números en pantallas, pantalla con garabatos, "
       "parpadeo, imagen estática, borroso, baja calidad, JPEG, manos deformes, dedos de más, cara deformada, "
       "coche girando, coche al revés, cortes bruscos, "
       "text, subtitles, watermark, logo, brand badge, garbled screen, flickering digits, static frame, blurry, low quality, "
       "deformed hands, extra fingers, distorted face, car spinning, upside down")
H = {"authorization": "Bearer " + KEY}
LOG = AQUI / "gpu_worker.log"


def log(*a):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(str(x) for x in a)
    print(line)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


# ------------------------------------------------------------------ qué falta
def pendientes():
    me = requests.get(API + "/api/me", headers=H, timeout=60).json()
    u = me.get("user") or me
    st = u.get("status") or {}
    subidos = u.get("veo") or {}
    trabajo = []
    for x in (st.get("queue") or []):  # primero lo que espera Veo en el calendario
        if (x.get("status") == "esperando_veo" or x.get("rehacer")) and (x.get("veo") or {}).get("clips"):
            trabajo.append(x)
    trabajo += [b for b in (st.get("bolsa") or []) if b.get("status") == "pendiente" and (b.get("veo") or {}).get("clips")]
    out = []
    for x in trabajo:
        hechos = set(int(k) for k in (subidos.get(x["id"]) or []))
        rehacer = set(int(k) for k in (x.get("rehacer") or []))
        for k, c in enumerate(x["veo"]["clips"]):
            if k not in hechos or k in rehacer:
                out.append((x, k, c))
    return u.get("id"), out


# ------------------------------------------------------------------ fotograma de partida (galería)
def _words(t):
    return set(re.findall(r"[a-z]{4,}", str(t).lower())) - {"with", "from", "that", "this", "into", "onto", "while", "their"}


def fotograma(uid, prompt, td, usados):
    try:
        g = requests.get(GALERIA.format(uid=uid), timeout=60).json()
    except Exception:  # noqa: BLE001
        return None
    shot = re.split(r"Shot 2 \(|The person is|Setting:", str(prompt))[0]
    w = _words(shot)
    best, score = None, 0
    for p in g.get("planos") or []:
        if p.get("malo") or not p.get("revisado") or p["id"] in usados:
            continue
        s = len(w & _words(p.get("desc", "")))
        if s > score:
            best, score = p, s
    if not best or score < 3:
        return None
    usados.add(best["id"])
    src = Path(td) / "g.mp4"
    with requests.get(best["url"], stream=True, timeout=180) as r:
        r.raise_for_status()
        with open(src, "wb") as fh:
            for ch in r.iter_content(1 << 16):
                fh.write(ch)
    out = Path(td) / "f.png"
    t = (float(best["ini"]) + float(best["fin"])) / 2
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(src), "-frames:v", "1", str(out)], check=True)
    log("   fotograma de la galería:", best["desc"][:80])
    return out


# ------------------------------------------------------------------ modelo
PIPE = {}


def modelo(con_imagen):
    """WanPipeline para texto→vídeo (ejemplo oficial de la ficha del modelo). Para imagen→vídeo se prueba
    WanImageToVideoPipeline; si esta versión de diffusers no lo admite con este modelo, se usa texto→vídeo."""
    import torch
    from diffusers import AutoencoderKLWan
    clave = "i2v" if con_imagen and not PIPE.get("sin_i2v") else "t2v"
    if clave in PIPE:
        return PIPE[clave], clave
    for k in ("i2v", "t2v"):
        PIPE.pop(k, None)
    vae = AutoencoderKLWan.from_pretrained(MODELO, subfolder="vae", torch_dtype=torch.float32)
    if clave == "i2v":
        try:
            from diffusers import WanImageToVideoPipeline
            pipe = WanImageToVideoPipeline.from_pretrained(MODELO, vae=vae, torch_dtype=torch.bfloat16)
        except Exception as e:  # noqa: BLE001
            log("   imagen→vídeo no disponible con este modelo/diffusers; uso texto→vídeo:", repr(e)[:200])
            PIPE["sin_i2v"] = True
            clave = "t2v"
    if clave == "t2v":
        from diffusers import WanPipeline
        pipe = WanPipeline.from_pretrained(MODELO, vae=vae, torch_dtype=torch.bfloat16)
    vram = torch.cuda.get_device_properties(0).total_memory / 2**30 if torch.cuda.is_available() else 0
    if vram >= 30:
        pipe.to("cuda")
    elif vram >= 12:
        pipe.enable_model_cpu_offload()
    else:
        pipe.enable_sequential_cpu_offload()  # muy lento, pero funciona con poca memoria
    log(f"   modelo {MODELO.split('/')[-1]} ({clave}) cargado · GPU {vram:.0f} GB")
    PIPE[clave] = pipe
    return pipe, clave


def generar(prompt, imagen, out):
    import torch
    from diffusers.utils import export_to_video
    from PIL import Image
    w, h = 704, 1280  # vertical
    args = dict(prompt=prompt, negative_prompt=NEG, height=h, width=w, num_frames=121, guidance_scale=5.0,
                num_inference_steps=PASOS, generator=torch.Generator("cpu").manual_seed(int(time.time()) % 100000))
    if imagen:
        img = Image.open(imagen).convert("RGB")
        # recorte vertical centrado al tamaño del vídeo
        r = max(w / img.width, h / img.height)
        img = img.resize((round(img.width * r), round(img.height * r)), Image.LANCZOS)
        left, top = (img.width - w) // 2, (img.height - h) // 2
        args["image"] = img.crop((left, top, left + w, top + h))
    pipe, clave = modelo(bool(imagen))
    if clave != "i2v":
        args.pop("image", None)
    try:
        frames = pipe(**args).frames[0]
    except TypeError as e:  # el pipeline no acepta algún argumento: se prueba sin imagen
        if "image" not in args:
            raise
        log("   imagen→vídeo falló, uso texto→vídeo:", repr(e)[:150])
        PIPE["sin_i2v"] = True
        args.pop("image", None)
        frames = modelo(False)[0](**args).frames[0]
    export_to_video(frames, str(out), fps=24)
    return out


def mejorar(src, out, dur):
    """Vertical 720x1280 a 30 fps interpolados, con un poco de nitidez; al ritmo de un clip de Flow (≤ 1,25 más lento)."""
    f = min(1.15, max(1.0, dur / 5.0))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vf",
                    f"setpts={f:.3f}*PTS,scale=720:1280:flags=lanczos,minterpolate=fps=30:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1,"
                    "unsharp=5:5:0.5", "-t", f"{dur:.2f}", "-an", "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p", str(out)], check=True)
    return out


def planos(c):
    """«Shot 1 (0-4 s): … Shot 2 (4-8 s): … The person is … Setting: …» → [(plano, contexto, segundos), …]."""
    p = str(c.get("prompt", ""))
    m = re.search(r"(The person is.*|Setting:.*)$", p, re.S)
    contexto = m.group(1).strip() if m else ""
    shots = re.findall(r"Shot \d+ \((\d+(?:\.\d+)?)-(\d+(?:\.\d+)?) s\): (.*?)(?=\s*Shot \d+ \(|\s*The person is|\s*Setting:|$)", p, re.S)
    if shots:
        return [(d.strip().rstrip("."), contexto, float(b) - float(a)) for a, b, d in shots]
    return [(p[:len(p) - len(contexto)].strip(), contexto, float(c.get("dur") or 8))]


def unir(partes, out, dur):
    if len(partes) == 1:
        partes[0].replace(out) if partes[0] != out else None
        return out
    lista = Path(out).with_suffix(".txt")
    lista.write_text("".join(f"file '{Path(x).as_posix()}'\n" for x in partes), encoding="utf-8")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lista), "-t", f"{dur:.2f}",
                    "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p", str(out)], check=True)
    return out


def subir(item_id, k, path):
    t = requests.post(f"{API}/api/clips/{item_id}/ticket", headers=H, timeout=60).json()["ticket"]
    r = requests.post(f"{API}/clip-ticket/{t}/{k}", data=Path(path).read_bytes(), headers={"content-type": "video/mp4"}, timeout=300)
    r.raise_for_status()
    return r.json()


def pasada():
    uid, trabajo = pendientes()
    if not trabajo:
        log("Nada pendiente.")
        return 0
    log(f"{len(trabajo)} clip(s) pendientes; hago como mucho {MAX_CLIPS}")
    hechos, usados = 0, set()
    for x, k, c in trabajo[:MAX_CLIPS]:
        log(f"▶ «{x.get('tema', '')}» clip {k + 1}/{len(x['veo']['clips'])}")
        try:
            with tempfile.TemporaryDirectory() as td:
                partes = []
                for j, (desc, contexto, d) in enumerate(planos(c)):  # un vídeo por plano: el modelo no sabe hacer cortes
                    sub = Path(td) / f"p{j}"
                    sub.mkdir()
                    img = fotograma(uid, desc, sub, usados)
                    raw = generar(f"{desc}. {contexto}".strip(), img, sub / "raw.mp4")
                    partes.append(mejorar(raw, sub / "clip.mp4", d))
                fin = unir(partes, Path(td) / "clip.mp4", float(c.get("dur") or 8))
                r = subir(x["id"], k, fin)
                log("   ✓ subido", json.dumps(r)[:120])
                hechos += 1
        except Exception as e:  # noqa: BLE001
            log("   ✗", repr(e)[:300])
    return hechos


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--bucle", action="store_true", help="vigilar cada 20 minutos")
    ap.add_argument("--prueba", action="store_true", help="un clip rápido (pocos pasos) a prueba.mp4, sin subir nada")
    a = ap.parse_args()
    if a.prueba:
        PASOS = 4
        uid, trabajo = pendientes()
        prompt = (trabajo[0][2].get("prompt") if trabajo else "close-up of hands on the steering wheel of a sim racing rig, turning into a corner")
        desc, ctx, d = planos(trabajo[0][2])[0] if trabajo else (prompt, "", 5)
        with tempfile.TemporaryDirectory() as td:
            img = fotograma(uid, desc, td, set()) if uid else None
            raw = generar(f"{desc}. {ctx}".strip(), img, Path(td) / "raw.mp4")
            mejorar(raw, AQUI / "prueba.mp4", 5)
        log("✓ Prueba hecha: abre prueba.mp4 (con 4 pasos la calidad es baja; es solo para ver que todo funciona)")
        sys.exit(0)
    while True:
        try:
            pasada()
        except Exception as e:  # noqa: BLE001
            log("Error:", repr(e)[:300])
        if not a.bucle:
            sys.exit(0)
        time.sleep(20 * 60)

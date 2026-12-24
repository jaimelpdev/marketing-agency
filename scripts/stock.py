"""Vídeo de archivo (Pexels, gratis) en lugar de Veo: para cada frase del guion busca un clip real que encaje y lo deja
listo para veo.compose (misma voz, subtítulos, portada y captura del producto). Funciona sin el PC del dueño.

Se usa en los días que marque ajustes.json → "fuente_video": [{"desde": "AAAA-MM-DD", "hasta": "AAAA-MM-DD", "fuente": "pexels"}]."""
import json
import os
import random
import re
import subprocess
from datetime import date
from pathlib import Path

import requests

API = "https://api.pexels.com/videos/search"
GENERICOS = ["sim racing", "racing simulator", "steering wheel driving", "race car track", "racing driver", "gaming setup monitor"]


def fuente(user, day, ajustes=None):
    """'pexels' si ese día está dentro de un periodo marcado; si no, None (se usa Veo)."""
    if ajustes is None:
        try:
            import daily
            ajustes = daily.load_json(daily.CONTENT / "users" / str(user.get("id", "")) / "ajustes.json", {})
        except Exception:  # noqa: BLE001
            ajustes = {}
    d = day.isoformat() if isinstance(day, date) else str(day)[:10]
    for p in ajustes.get("fuente_video") or []:
        if str(p.get("desde", "")) <= d <= str(p.get("hasta", "")) and p.get("fuente"):
            return str(p["fuente"])
    return None


def _key():
    k = os.environ.get("PEXELS_API_KEY", "").strip()
    if not k:
        raise RuntimeError("falta PEXELS_API_KEY")
    return k


def queries(frases, tema, key, log=print):
    """Una búsqueda en inglés por frase: lo que se VE (2-4 palabras), siempre en el mundo del simracing/motor."""
    import brain
    prompt = f"""Para cada frase de este vídeo corto sobre simracing (tema: {tema}), escribe la búsqueda en INGLÉS (2-4 palabras)
para encontrar en un banco de vídeos de archivo un clip que muestre lo que dice la frase. Piensa en lo que se puede filmar
de verdad: un piloto en un simulador, manos en el volante, pies en los pedales, un monitor con un juego de carreras,
un coche de carreras en un circuito, una curva, unos neumáticos, un box. Nada abstracto.
FRASES:
""" + "\n".join(f"{i + 1}. {f}" for i, f in enumerate(frases)) + f"""
Responde SOLO con JSON: {{"q":["…", …]}} (exactamente {len(frases)} búsquedas, en el mismo orden)."""
    try:
        q = [str(x).strip() for x in brain.writer_json(prompt, key, log).get("q") or [] if str(x).strip()]
        if len(q) == len(frases):
            return q
    except Exception as e:  # noqa: BLE001
        log(f"    ⚠ Búsquedas de vídeo: {e}")
    return [GENERICOS[i % len(GENERICOS)] for i in range(len(frases))]


def search(q, per_page=15):
    r = requests.get(API, params={"query": q, "orientation": "portrait", "size": "medium", "per_page": per_page},
                     headers={"Authorization": _key()}, timeout=30)
    r.raise_for_status()
    return r.json().get("videos") or []


def _file(v):
    """El archivo vertical más ligero que tenga al menos 1080 px de alto (o el mejor que haya)."""
    fs = [f for f in v.get("video_files") or [] if f.get("link") and (f.get("file_type") or "").endswith("mp4")]
    vert = [f for f in fs if (f.get("height") or 0) > (f.get("width") or 0)]
    good = sorted([f for f in vert if (f.get("height") or 0) >= 1280], key=lambda f: f.get("height") or 0)
    return (good or sorted(vert or fs, key=lambda f: -(f.get("height") or 0)) or [None])[0]


def _slug(v):
    m = re.search(r"/video/([a-z0-9-]+?)-\d+/?$", str(v.get("url", "")))
    return (m.group(1) if m else "").replace("-", " ")


MOTOR = re.compile(r"rac(?:e|ing)|track|circuit|pedal|simulat|motorsport|tire|tyre|pit ?stop|speedway|gaming|video ?game|cockpit|helmet|kart|formula|\bf1\b|rally|steering|sports car|supercar", re.I)
FUERA = re.compile(r"ambulance|taxi|\bbus\b|truck|delivery|uber|police|tractor|bicycle|bike|horse|running|runner|athlet|office|kitchen|baby|wedding", re.I)


SIM = re.compile(r"simulat|sim ?rac|gaming|video ?game|gamer|steering wheel|pedal|cockpit|monitor|screen|esport", re.I)  # mejor lo de simulador que un coche real


def pick(cands, q, usados):
    """El candidato que mejor encaja: palabras de la búsqueda en su título, que sea del mundo del motor y no repetido."""
    words = set(re.findall(r"[a-z]{3,}", q.lower()))
    best, score = None, -1
    for v in cands:
        if v.get("id") in usados or not _file(v):
            continue
        slug = _slug(v)
        if FUERA.search(slug) or not MOTOR.search(slug):  # solo clips que se vean del mundo del motor
            continue
        s = len(words & set(slug.split())) * 2 + (1 if 4 <= (v.get("duration") or 0) <= 30 else 0) + (3 if SIM.search(slug) else 0)
        if s > score:
            best, score = v, s
    return best


def _ledger(uid):
    import daily
    p = daily.CONTENT / "users" / uid / "stock.json"
    return p, daily.load_json(p, {"usados": []})


def build(user, frases, tema, td, key, log=print, origen=None, usar_galeria=True):
    """Un plano por frase: primero de la galería de Veo de la agencia (los más recientes, mejores y menos usados) y,
    si ninguno encaja, de Pexels. Devuelve [{"clip": ruta, "t": frase}] o lanza error."""
    uid = str(user.get("id", ""))
    lp, led = _ledger(uid)
    hist = list(led.get("usados", []))
    usados = set(hist)
    try:
        import galeria
        gal = galeria.elegir(user, frases, key, log, origen_evitar=origen) if usar_galeria else [None] * len(frases)
    except Exception as e:  # noqa: BLE001
        log(f"    ⚠ Galería no disponible: {str(e)[:100]}")
        galeria, gal = None, [None] * len(frases)
    falta = [f for f, g in zip(frases, gal) if not g]
    qs_falta = iter(queries(falta, tema, key, log) if falta else [])
    segs, de_gal = [], []
    for k, f in enumerate(frases):
        if gal[k]:
            out = galeria.cortar(gal[k], Path(td) / f"s{k}.mp4", td)
            segs.append({"clip": out, "t": f})
            de_gal.append(gal[k])
            log(f"    🗂 {k + 1}/{len(frases)} galería → {gal[k]['desc'][:60]}")
            continue
        q = next(qs_falta)
        v = None
        for qq in (q, " ".join(q.split()[:2]), "sim racing", "race car"):
            try:
                v = pick(search(qq), qq, usados)
            except requests.HTTPError as e:
                raise RuntimeError(f"Pexels respondió {e.response.status_code}") from e
            if v:
                break
        if not v:
            raise RuntimeError(f"sin clip para «{f[:40]}»")
        usados.add(v["id"])
        hist.append(v["id"])
        raw = Path(td) / f"raw{k}.mp4"
        with requests.get(_file(v)["link"], stream=True, timeout=120) as r:
            r.raise_for_status()
            with open(raw, "wb") as fh:
                for chunk in r.iter_content(1 << 16):
                    fh.write(chunk)
        dur = float(v.get("duration") or 8)
        start = round(random.uniform(0.3, max(0.3, dur - 6.5)), 2) if dur > 7 else 0
        out = Path(td) / f"s{k}.mp4"
        # 6 s como mucho, sin el audio original (lleva una pista muda para que el montaje tenga siempre audio)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(start), "-i", str(raw), "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                        "-t", "6", "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)], check=True)
        raw.unlink(missing_ok=True)
        segs.append({"clip": out, "t": f})
        log(f"    🎞 {k + 1}/{len(frases)} «{q}» → {_slug(v)[:50] or v.get('id')}")
    led["usados"] = hist[-400:]
    lp.write_text(json.dumps(led), encoding="utf-8")
    if de_gal:
        galeria.marcar_usos(uid, de_gal)
    return segs


def frases_de(b):
    """Las frases del guion de una entrada de la bolsa (cada clip de Veo junta 1-2 frases)."""
    out = []
    for c in (b.get("veo") or {}).get("clips") or []:
        t = str(c.get("t", "")).strip()
        out += [x.strip() for x in re.split(r"(?<=[a-záéíóúñ0-9.?!])\s+(?=[A-ZÁÉÍÓÚÑ¿¡])", t) if x.strip()]
    return out

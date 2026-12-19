"""Galería de vídeo de la agencia: cada clip de Veo que pasa la revisión se guarda para siempre (como archivo de una
«release» del repositorio en GitHub, gratis y sin ocupar la web) troceado en sus planos, con lo que se ve en cada uno.
Así la agencia puede volver a usar esos planos en otros vídeos (por ejemplo en los días sin Flow, junto a Pexels).

content/users/<id>/galeria.json → {"planos": [{"id", "url", "ini", "fin", "desc", "t", "origen", "fecha", "usos", "ultimo"}]}"""
import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path

import requests

TAG = "galeria"
EN_USO = {"ids": set(), "descs": set()}  # planos ya usados en esta ejecución: no se repiten en la misma tanda
REPO = os.environ.get("GITHUB_REPOSITORY", "jaimelpdev/marketing-agency")


def _path(uid):
    import daily
    return daily.CONTENT / "users" / uid / "galeria.json"


def load(uid):
    import daily
    return daily.load_json(_path(uid), {"planos": []})


def save(uid, g):
    _path(uid).write_text(json.dumps(g, ensure_ascii=False, indent=1), encoding="utf-8")


def planos_de(prompt, dur):
    """Los planos de un clip según su prompt: «Shot 1 (0-4 s): …» → [(0, 4, '…'), …]; si no hay, uno solo."""
    p = str(prompt or "")
    shots = re.findall(r"Shot \d+ \((\d+(?:\.\d+)?)-(\d+(?:\.\d+)?) s\): (.*?)(?=\s*Shot \d+ \(|\s*The person is|\s*Setting:|$)", p, re.S)
    if shots:
        return [(float(a), float(b), d.strip().rstrip(".")[:300]) for a, b, d in shots]
    first = re.split(r"\.\s+(?:The person|Setting|Avoid)", p)[0]
    return [(0.0, float(dur or 8), first.strip()[:300])]


def _gh():
    tok = os.environ.get("GITHUB_TOKEN", "").strip()
    if not tok:
        raise RuntimeError("falta GITHUB_TOKEN")
    return {"authorization": "Bearer " + tok, "accept": "application/vnd.github+json"}


def _release():
    h = _gh()
    r = requests.get(f"https://api.github.com/repos/{REPO}/releases/tags/{TAG}", headers=h, timeout=30)
    if r.status_code == 404:
        r = requests.post(f"https://api.github.com/repos/{REPO}/releases", headers=h, timeout=30,
                          json={"tag_name": TAG, "name": "🎞 Galería de vídeo de la agencia",
                                "body": "Clips de Veo revisados que la agencia puede volver a usar. No borrar."})
    r.raise_for_status()
    return r.json()


def subir(path, name):
    """Sube un archivo a la release de la galería y devuelve su URL pública de descarga."""
    rel = _release()
    for a in rel.get("assets") or []:
        if a.get("name") == name:
            return a["browser_download_url"]
    up = rel["upload_url"].split("{")[0]
    with open(path, "rb") as fh:
        r = requests.post(up, params={"name": name}, data=fh, timeout=300,
                          headers={**_gh(), "content-type": "video/mp4"})
    r.raise_for_status()
    return r.json()["browser_download_url"]


def guardar(user, item_id, clips, segs, log=print):
    """Guarda en la galería los clips de Veo de una pieza (ya revisados). clips: los de veo.clips (prompt, t, dur);
    segs: [{"clip": ruta}] en el mismo orden."""
    uid = user["id"]
    g = load(uid)
    hechos = {(p["origen"], p.get("k")) for p in g["planos"]}
    nuevos = 0
    for k, (c, s) in enumerate(zip(clips, segs)):
        if (item_id, k) in hechos or not Path(s["clip"]).exists():
            continue
        try:
            url = subir(s["clip"], f"{uid}-{item_id}-{k}.mp4")
        except Exception as e:  # noqa: BLE001
            log(f"    ⚠ Galería: no se pudo guardar el clip {k + 1} ({str(e)[:100]})")
            continue
        for j, (a, b, desc) in enumerate(planos_de(c.get("prompt"), c.get("dur"))):
            g["planos"].append({"id": f"{item_id}-{k}-{j}", "url": url, "ini": a, "fin": b, "desc": desc, "t": str(c.get("t", ""))[:200],
                                "origen": item_id, "k": k, "fecha": datetime.now().date().isoformat(), "usos": 0,
                                **({"estilo": "animado"} if "stylized 3D animation" in str(c.get("prompt", "")) else {})})
            nuevos += 1
    if nuevos:
        save(uid, g)
        log(f"    🗂 Galería: {nuevos} plano(s) nuevos ({len(g['planos'])} en total)")
        try:
            revisar(uid, log)
        except Exception as e:  # noqa: BLE001
            log(f"    ⚠ Galería: revisión no disponible ({str(e)[:80]})")
    return nuevos


def calidad(user):
    """Visualizaciones del vídeo publicado del que sale cada clip, frente a la mediana de la cuenta (1 = normal)."""
    try:
        import rendimiento
        posts = [r for r in rendimiento.load(user).get("posts", {}).values() if r.get("bolsa") and rendimiento._score(r)]
        if not posts:
            return {}
        med = sorted(rendimiento._score(r) for r in posts)[len(posts) // 2] or 1
        return {r["bolsa"]: rendimiento._score(r) / med for r in posts}
    except Exception:  # noqa: BLE001
        return {}


def prioridad(p, cal, hoy=None):
    """Más recientes primero, luego los de vídeos que funcionaron mejor, y castigo a los ya usados (sobre todo hace poco)."""
    import math
    hoy = hoy or datetime.now()
    try:
        dias = max(0, (hoy.date() - datetime.fromisoformat(p.get("fecha", "")).date()).days)
    except Exception:  # noqa: BLE001
        dias = 60
    reciente = math.exp(-dias / 30)  # 1 hoy, ~0,37 al mes
    q = min(2.0, cal.get(p.get("origen"), 1.0))
    usado = 0.6 * p.get("usos", 0)
    try:
        if p.get("ultimo") and (hoy - datetime.fromisoformat(p["ultimo"])).days < 14:
            usado += 2  # usado en las dos últimas semanas: casi nunca
    except Exception:  # noqa: BLE001
        pass
    return 2 * reciente + 0.8 * q - usado


def _animado(user):
    if user.get("estilo_visual"):
        return user["estilo_visual"] == "animado"
    try:
        aj = json.loads((Path(__file__).resolve().parent.parent / "content" / "users" / str(user.get("id", "")) / "ajustes.json").read_text(encoding="utf-8"))
        return aj.get("estilo_visual") == "animado"
    except Exception:  # noqa: BLE001
        return False


def elegir(user, frases, key, log=print, origen_evitar=None):
    """Para cada frase, el plano de la galería que la ilustra bien (o None). No repite plano en el mismo vídeo y
    prefiere los menos usados; nunca usa planos del propio guion que se está montando."""
    import brain
    g = load(user["id"])
    cands = [p for p in g["planos"] if p.get("revisado") and not p.get("malo") and p.get("origen") != origen_evitar and p["id"] not in EN_USO["ids"] and p["desc"] not in EN_USO["descs"]]
    if _animado(user):  # estilo animado: solo planos animados o pantallas reales de la app (nada de personas realistas)
        cands = [p for p in cands if p.get("estilo") == "animado" or p.get("origen") == "lapriq-app"]
    if not cands or not frases:
        return [None] * len(frases)
    cands.sort(key=lambda p: -prioridad(p, calidad(user)))
    cands = cands[:80]
    cat = "\n".join(f"{i}: {p['desc'][:160]}" for i, p in enumerate(cands))
    prompt = f"""Montas un vídeo vertical de simracing con planos ya grabados. Para cada FRASE, elige el número del PLANO que la
ilustre de verdad (que se vea lo que dice la frase o algo muy cercano). Si ninguno encaja bien, pon null: es mejor null
que un plano que no tiene que ver. No repitas un mismo plano.
FRASES:
""" + "\n".join(f"{i + 1}. {f}" for i, f in enumerate(frases)) + f"""
PLANOS (ya ordenados: los primeros son los más recientes, mejores y menos usados; ante dos que encajen igual, elige el de número más bajo):
{cat}
Responde SOLO con JSON: {{"planos":[número o null, …]}} (exactamente {len(frases)} elementos, en orden)."""
    try:
        sel = brain.writer_json(prompt, key, log).get("planos") or []
    except Exception as e:  # noqa: BLE001
        log(f"    ⚠ Galería: {e}")
        return [None] * len(frases)
    out, usados = [], set()
    for i in range(len(frases)):
        x = sel[i] if i < len(sel) else None
        ok = isinstance(x, int) and 0 <= x < len(cands) and x not in usados and cands[x]["desc"] not in {cands[u]["desc"] for u in usados}
        out.append(cands[x] if ok else None)
        if ok:
            usados.add(x)
    return out


def marcar_usos(uid, planos):
    g = load(uid)
    ids = {p["id"] for p in planos if p}
    for p in g["planos"]:
        if p["id"] in ids:
            p["usos"] = p.get("usos", 0) + 1
            p["ultimo"] = datetime.now().isoformat(timespec="minutes")
    save(uid, g)


def cortar(plano, out, td):
    """Descarga el clip (una vez por ejecución) y corta el plano, con pista de audio muda."""
    src = Path(td) / ("g_" + re.sub(r"\W", "_", plano["url"].rsplit("/", 1)[-1]))
    if not src.exists():
        with requests.get(plano["url"], stream=True, timeout=120) as r:
            r.raise_for_status()
            with open(src, "wb") as fh:
                for ch in r.iter_content(1 << 16):
                    fh.write(ch)
    dur = max(1.0, float(plano["fin"]) - float(plano["ini"]))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(plano["ini"]), "-i", str(src), "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                    "-t", f"{dur:.2f}", "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)], check=True)
    return out


def fotograma_archivo(user, desc, key, log=print, out=None, minimo=10):
    """Fotograma (JPEG vertical) de un plano de la galería que muestre `desc`; devuelve la ruta o None."""
    import tempfile
    g = load(user["id"])
    if len(g["planos"]) < minimo:
        return None
    plano = elegir(user, [str(desc)[:300]], key, log)[0]
    if not plano:
        return None
    out = Path(out or Path(tempfile.mkdtemp()) / "f.jpg")
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "c.mp4"
        with requests.get(plano["url"], stream=True, timeout=120) as r:
            r.raise_for_status()
            with open(src, "wb") as fh:
                for ch in r.iter_content(1 << 16):
                    fh.write(ch)
        t = (float(plano["ini"]) + float(plano["fin"])) / 2
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(src), "-frames:v", "1",
                        "-vf", "scale=1080:-2:flags=lanczos,unsharp=5:5:0.6", "-q:v", "2", str(out)], check=True)
    marcar_usos(user["id"], [plano])
    EN_USO["ids"].add(plano["id"])
    EN_USO["descs"].add(plano["desc"])
    log(f"    🗂 Fotograma de la galería: {plano['desc'][:70]}")
    return out


def fotograma(user, prompt, key, log=print, minimo=10):
    """Para las imágenes de carruseles y posts: un fotograma de un plano de la galería que muestre lo que pide
    el prompt (data URI JPEG), o "" si no hay ninguno que encaje."""
    import base64
    desc = re.split(r";\s*the person is|\.\s*Setting:|Setting:", str(prompt))[0][:300]
    f = fotograma_archivo(user, desc, key, log, minimo=minimo)
    return ("data:image/jpeg;base64," + base64.b64encode(Path(f).read_bytes()).decode()) if f else ""

def _frame_uri(src, t):
    import base64
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "f.jpg"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(src), "-frames:v", "1", "-vf", "scale=540:-2", "-q:v", "4", str(out)], check=True)
        return "data:image/jpeg;base64," + base64.b64encode(out.read_bytes()).decode()


def revisar(uid, log=print, todos=False):
    """Revisión con visión de los planos de la galería que aún no se han revisado (logos de marcas, manos deformes,
    coche en posición imposible…). Los que fallan se marcan como malos y no se vuelven a usar."""
    import tempfile
    import brain
    g = load(uid)
    pend = [p for p in g["planos"] if todos or "revisado" not in p]
    if not pend:
        return 0
    malos = 0
    with tempfile.TemporaryDirectory() as td:
        for p in pend:
            src = Path(td) / ("g_" + re.sub(r"\W", "_", p["url"].rsplit("/", 1)[-1]))
            try:
                if not src.exists():
                    with requests.get(p["url"], stream=True, timeout=120) as r:
                        r.raise_for_status()
                        with open(src, "wb") as fh:
                            for ch in r.iter_content(1 << 16):
                                fh.write(ch)
                a, b = float(p["ini"]), float(p["fin"])
                frames = [_frame_uri(src, a + (b - a) * x) for x in (0.25, 0.75)]
            except Exception as e:  # noqa: BLE001
                log(f"    ⚠ Galería: no pude revisar {p['id']} ({str(e)[:80]})")
                continue
            ok, fallos = brain.vision_check(frames, "Plano de vídeo para Instagram. Debería mostrar: «" + p["desc"][:300] + "».\n\n" + brain.FALLOS_GRAVES, log, max_calls=400)
            p["revisado"] = True
            if not ok:
                p["malo"] = "; ".join(fallos)[:200]
                malos += 1
                log(f"    ✗ Galería: plano descartado {p['id']}: {p['malo'][:120]}")
    save(uid, g)
    log(f"    🔍 Galería: {len(pend)} plano(s) revisados, {malos} descartados")
    return malos

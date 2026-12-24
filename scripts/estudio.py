"""Insertos animados por código (motor de la skill de edición estilo Apple, en estudio/).

No hace vídeos enteros: en algunos reels cambia UNA frase del medio por una escena animada que enseña lo que dice
(un dato que sube, verbos que hacen lo que dicen, una frase corta letra a letra). Así cada vídeo se ve distinto:
- solo en parte de los reels (y en menos historias), según el id de la pieza;
- la escena sale del propio guion (el número o los verbos que dice la voz; nunca se inventa nada);
- tres estilos (noche, papel, grafito) y no se repite la combinación escena+estilo del último vídeo.
Si algo falla, el vídeo sale como siempre con su clip."""
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent / "estudio"
ESTILOS = {
    "noche": {"fondo": "#0B0B0D", "negro": "#F5F5F7", "entrada": "#ff6a5c", "colores": ["#ff2a1f", "#ff6a3d", "#ffd0c8", "#ff2a1f"]},
    "papel": {},  # el estilo original: blanco, negro y el arcoíris en la palabra que importa
    "grafito": {"fondo": "#15171c", "negro": "#ECEEF2", "entrada": "#8DB4F5", "colores": ["#5b8cff", "#9a6bff", "#4fd1ff", "#5b8cff"]},
}
UNIDADES = r"%|por ciento|segundos?|s\b|metros|m\b|km/h|grados|º|°|clics?|vueltas|décimas|milisegundos|ms\b|psi|bar\b|mm\b|hz\b"
VERBOS = ["frena", "suelta", "gira", "acelera", "mira", "corrige", "pisa", "levanta", "baja", "sube", "espera", "abre", "cierra",
          "repite", "aprieta", "aguanta", "cambia", "ajusta", "prueba", "respira", "apunta", "dosifica"]
EFECTO = {"gira": "gira", "frena": "corta", "suelta": "estira", "acelera": "estira", "sube": "bota", "baja": "corta", "abre": "estira"}
NUMS = {"uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10,
        "veinte": 20, "treinta": 30, "cincuenta": 50, "cien": 100}


def _h(s):
    return int(hashlib.sha1(str(s).encode()).hexdigest(), 16)


def _limpio(t):
    return re.sub(r"\s+", " ", re.sub(r"[«»\"“”]", "", str(t or ""))).strip()


def _dato(t):
    """«Baja la presión un 30 % al girar» → {hasta: 30, despues: ' %', texto: 'al girar'}; None si no hay número claro."""
    m = re.search(rf"(\d+(?:[.,]\d+)?|\b(?:{'|'.join(NUMS)})\b)\s*({UNIDADES})", t, re.I)
    if not m:
        return None
    n = m.group(1).lower()
    v = NUMS.get(n) if n in NUMS else float(n.replace(",", "."))
    if not v or v >= 10000:
        return None
    u = m.group(2).lower()
    u = {"por ciento": "%", "segundo": "s", "segundos": "s", "metros": "m", "grados": "º", "°": "º", "clic": "clics"}.get(u, u)
    resto = [w for w in re.split(r"\s+", t[m.end():].strip(" ,.;:!?")) if w][:4] or [w for w in t[:m.start()].split()][-4:]
    texto = " ".join(resto).strip(" ,.;:!?")
    if not texto or len(texto) > 32:
        return None
    dec = isinstance(v, float) and not v.is_integer()
    return {"tipo": "dato", "desde": 0, "hasta": v if dec else int(v), "antes": "", "despues": ("" if u in ("º",) else " ") + u, "texto": texto}


def _verbos(t):
    ws = [w for w in re.findall(r"\w+", t.lower()) if w in VERBOS]
    vistos = list(dict.fromkeys(ws))
    if len(vistos) < 2:
        return None
    ciclo = ["corta", "estira", "gira", "bota"]
    return {"tipo": "verbos", "palabras": [[w, EFECTO.get(w, ciclo[i % 4])] for i, w in enumerate(vistos[:4])]}


def _frase(t):
    ws = t.strip(" .!?¡¿").split()
    if not 2 <= len(ws) <= 6 or len(t) > 38:
        return None
    k = max(1, min(len(ws) - 1, round(len(ws) / 2)))
    return {"tipo": "frase", "lineas": [" ".join(ws[:k]).strip(" ,;:"), " ".join(ws[k:]).strip(" ,;:")], "color": 1}


def elegir(user, pieza_id, tipo, segs, log=print):
    """Marca, como mucho, un segmento del medio con «inserto»: la escena a dibujar. Devuelve True si marcó alguno."""
    ajustes = {}
    try:
        import daily
        ajustes = daily.load_json(daily.CONTENT / "users" / user["id"] / "ajustes.json", {})
    except Exception:  # noqa: BLE001
        pass
    if ajustes.get("insertos") is False or os.environ.get("SIN_INSERTOS") or not shutil.which("node"):
        return False
    prob = {"reel": 45, "historia": 20}.get(tipo, 0)
    h = _h(pieza_id)
    if h % 100 >= prob or len(segs) < 3:
        return False
    estado_f = None
    ultimo = {}
    try:
        import daily
        estado_f = daily.CONTENT / "users" / user["id"] / "estudio.json"
        ultimo = daily.load_json(estado_f, {})
    except Exception:  # noqa: BLE001
        pass
    cands = []
    for i in range(1, len(segs) - 1):  # ni el gancho (puede llevar a Kerbo) ni la llamada final
        if segs[i].get("fijo") or segs[i].get("sello") or segs[i + 1].get("fijo"):  # ni la app ni la frase que la presenta
            continue
        t = _limpio(segs[i].get("t"))
        for f in (_dato, _verbos, _frase):
            e = f(t)
            if e:
                cands.append((i, e))
                break
    if not cands:
        return False
    # primero lo que más enseña (un dato o unos verbos), luego la frase; sin repetir la escena del último vídeo
    orden = {"dato": 0, "verbos": 1, "frase": 2}
    cands.sort(key=lambda c: (c[1]["tipo"] == ultimo.get("tipo"), orden[c[1]["tipo"]], _h(f"{pieza_id}{c[0]}") % 7))
    i, e = cands[0]
    estilos = [s for s in ESTILOS if s != ultimo.get("estilo")]
    e["estilo"] = estilos[h // 100 % len(estilos)]
    segs[i]["inserto"] = e
    if estado_f:
        try:
            estado_f.write_text(json.dumps({"tipo": e["tipo"], "estilo": e["estilo"], "pieza": pieza_id}, ensure_ascii=False), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    log(f"    ✨ Inserto animado ({e['tipo']}, estilo {e['estilo']}) en la frase {i + 1}")
    return True


def _npm(log):
    if (RAIZ / "node_modules" / "puppeteer-core").exists():
        return True
    r = subprocess.run(["npm", "install", "--no-audit", "--no-fund", "--loglevel=error"], cwd=RAIZ, capture_output=True, text=True, timeout=600)
    if r.returncode:
        log(f"    ⚠ Estudio: npm install falló ({r.stderr[-160:]})")
    return r.returncode == 0


def render(escena, dura, out, log=print, tomas=8):
    """Dibuja la escena (vertical, 30 fps, sin sonido propio) y la deja en `out`. Devuelve la ruta o None."""
    if not _npm(log):
        return None
    e = dict(escena)
    estilo = ESTILOS.get(e.pop("estilo", "papel"), {})
    e["dura"] = round(float(dura), 2)
    guion = {"formato": "vertical", "fps": 30, "marca": "", **estilo, "escenas": [e]}
    (RAIZ / "material").mkdir(exist_ok=True)
    fuente = RAIZ / "fuentes" / "Inter-SemiBold.otf"  # Inter (licencia OFL): la misma letra en cualquier servidor
    if fuente.exists():
        shutil.copy(fuente, RAIZ / "material" / fuente.name)
        guion["fuente"] = fuente.name
    (RAIZ / "guion.js").write_text("window.GUION=" + json.dumps(guion, ensure_ascii=False) + ";\n", encoding="utf-8")
    env = {**os.environ, **({"FONDO_OSCURO": "1"} if estilo.get("fondo") else {}),
           **({"SIN_GPU": "1"} if os.environ.get("CI") else {})}  # los servidores de GitHub no tienen tarjeta gráfica: WebGL por software
    if os.environ.get("CHROME_PATH") and not env.get("CHROME"):
        env["CHROME"] = os.environ["CHROME_PATH"]
    tmp = RAIZ / "_cache" / "inserto.mp4"
    tmp.unlink(missing_ok=True)
    try:
        (RAIZ / "_cache" / "mezcla.wav").unlink(missing_ok=True)
        for paso in (["node", "prepara.cjs"], ["node", "sonido.cjs"], ["node", "exporta.cjs", str(tmp), str(tomas), "2"]):
            r = subprocess.run(paso, cwd=RAIZ, env=env, capture_output=True, text=True, timeout=900)
            if r.returncode and not tmp.exists():
                log(f"    ⚠ Estudio: {' '.join(paso[:2])} falló ({(r.stderr or r.stdout)[-200:]})")
                return None
    except Exception as ex:  # noqa: BLE001
        log(f"    ⚠ Estudio: {str(ex)[:150]}")
        return None
    if not tmp.exists():
        return None
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(tmp), str(out))
    return Path(out)

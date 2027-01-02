"""Vigila la app del negocio: si sale una versión nueva, estudia lo nuevo y vuelve a comprobar todo lo que ya sabía.

Lo que la agencia sabe de la app está en content/users/<id>/app.json. Nada sale de una IA:
- «funciones»: lo que hace la app, cada una con las frases de su web que lo demuestran. En cada revisión se vuelven a
  buscar; si una ya no está, la función queda «vigente: false» y deja de usarse en guiones y anuncios.
- «novedades»: las noticias de cada versión, copiadas tal cual de la página de novedades (título, texto e imagen).
Con eso se reescribe el texto de producto.md, que es lo único que leen los guiones. Si la web no responde, no se toca nada."""
import html
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

sys.path.insert(0, str(Path(__file__).parent))
import confianza  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def ruta(uid):
    return ROOT / "content" / "users" / str(uid) / "app.json"


def load(uid):
    try:
        return json.loads(ruta(uid).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _html(url):
    import requests
    r = requests.get(url, timeout=30, headers={"user-agent": "Mozilla/5.0 agencia"})
    r.raise_for_status()
    r.encoding = "utf-8"
    return r.text


def _txt(t):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t or ""))).strip()


def leer_novedades(pagina, url):
    """(última versión, [{version, fecha, resumen, piezas: [{tema, titulo, texto, imagen}]}]) de la página de novedades."""
    m = re.search(r"data-latest[^>]*>\s*([\d.]+)", pagina)
    grupos = []
    trozos = re.split(r'<div class="vgroup[^"]*"[^>]*>', pagina)[1:]
    for g in trozos:
        v = re.search(r"Versión\s+([\d.]+)", g)
        if not v:
            continue
        fecha = re.search(r'<time datetime="([\d-]+)"', g)
        piezas = []
        for a in re.findall(r"<article\b[\s\S]*?</article>", g):
            tit = _txt((re.search(r"<h3[^>]*>([\s\S]*?)</h3>", a) or ["", ""])[1])
            img = re.search(r'<img\s[^>]*src="([^"]+)"', a)
            if tit:
                piezas.append({"tema": _txt((re.search(r'post__kicker">([\s\S]*?)</span>', a) or ["", ""])[1]), "titulo": tit,
                               "texto": " ".join(_txt(p) for p in re.findall(r"<p(?:\s[^>]*)?>([\s\S]*?)</p>", a)),
                               **({"imagen": urljoin(url, img[1])} if img else {})})
        grupos.append({"version": v[1], "fecha": fecha[1] if fecha else "",
                       "resumen": _txt((re.search(r'vgroup__sum">([\s\S]*?)</p>', g) or ["", ""])[1]), "piezas": piezas})
    return (m[1] if m else (grupos[0]["version"] if grupos else "")), grupos


def vigentes(app):
    return [f for f in app.get("funciones", []) if f.get("vigente", True)]


def texto_producto(app):
    """El texto de producto.md: solo lo que hoy se puede demostrar."""
    out = [f"LAPRIQ (se dice «{app.get('se_dice', 'Lápric')}»), versión {app.get('version')}. Todo lo de aquí está comprobado en su web el "
           f"{app.get('comprobado', '')[:10]}. Si algo no está en esta lista, no se dice."]
    for f in vigentes(app):
        plan = {"gratis": " [gratis]", None: ""}.get(f.get("plan"), f" [de pago, plan {f.get('plan')}: dilo si lo nombras]")
        out.append(f"- {f['nombre']}{plan}: {f['texto']}")
    for n in app.get("novedades", [])[:2]:
        out.append(f"\nNovedades de la versión {n['version']} ({n['fecha']}), con las palabras de la web:")
        out += [f"- {p['titulo']}: {p['texto']}" for p in n["piezas"]]
    out.append("\nNunca digas:")
    out += [f"- {x}" for x in app.get("no_decir", [])]
    return "\n".join(out) + "\n"


def escribir_producto(uid, app):
    f = ruta(uid).with_name("producto.md")
    t = f.read_text(encoding="utf-8")
    m = re.match(r"---\n[\s\S]*?\n---\n", t)
    nuevo = (m[0] if m else "") + texto_producto(app)
    if nuevo != t:
        f.write_text(nuevo, encoding="utf-8")


def revisar(uid, log=print):
    """Mira la web. Devuelve {"version_nueva": "1.5.0" o "", "apartadas": [...], "recuperadas": [...]} o None si no se pudo leer."""
    app = load(uid)
    if not app:
        return None
    try:
        paginas = {k: _html(u) for k, u in app["webs"].items()}
        for k, t in paginas.items():
            confianza.WEBS[app["webs"][k]] = confianza._plano(t)
        version, grupos = leer_novedades(paginas["novedades"], app["webs"]["novedades"])
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ App: no se pudo leer la web ({str(e)[:100]}); se sigue con lo comprobado el {app.get('comprobado', '?')[:10]}")
        return None
    if not version or not grupos or len(confianza.WEBS[app["webs"]["inicio"]]) < 1500:
        log("  ⚠ App: la web ha cambiado de forma y no se entiende; no se toca nada")
        return None
    apartadas, recuperadas = [], []
    for f in app["funciones"]:
        mal = confianza.faltan(app, f.get("exige"))
        antes = f.get("vigente", True)
        f["vigente"] = not mal
        f.pop("falta", None)
        if mal:
            f["falta"] = mal[0]
            if antes:
                apartadas.append(f["nombre"])
                log(f"  ✂ App: «{f['nombre']}» se aparta: la web ya no dice «{mal[0]}»")
        elif not antes:
            recuperadas.append(f["nombre"])
    anterior = app.get("version", "")
    nueva = version if version != anterior else ""
    app["version"], app["novedades"] = version, grupos
    if nueva and anterior:
        app.setdefault("historial", []).append({"version": version, "vista": datetime.now().isoformat(timespec="minutes"), "apartadas": apartadas})
        log(f"  🆕 App: ha salido la {version} (antes {anterior}): {len(grupos[0]['piezas'])} novedades leídas y {len(app['funciones'])} funciones comprobadas otra vez")
    app["comprobado"] = datetime.now().isoformat(timespec="minutes")
    ruta(uid).write_text(json.dumps(app, ensure_ascii=False, indent=1), encoding="utf-8")
    escribir_producto(uid, app)
    log(f"  🔎 App {version}: {len(vigentes(app))} de {len(app['funciones'])} funciones comprobadas en la web")
    return {"version_nueva": nueva if anterior else "", "apartadas": apartadas, "recuperadas": recuperadas}


if __name__ == "__main__":
    for u in sys.argv[1:] or [p.parent.name for p in (ROOT / "content" / "users").glob("*/app.json")]:
        print(u, revisar(u))

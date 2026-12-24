"""Piezas y mensajes de confianza: lo que le quita las dudas a alguien antes de descargarse el producto.

Los textos están escritos en content/users/<id>/confianza.json, no los inventa la IA, y las imágenes son capturas reales.
Antes de usar un texto se lee la web del producto y se comprueba que lo que afirma sigue ahí («exige»). Si la web
cambia (precio, garantía…) o no responde, ese texto no se usa: mejor no decir nada que decir algo que ya no es verdad."""
import html
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEBS = {}  # páginas ya leídas en esta ejecución
VIVAS = ("pending", "scheduled", "published", "prueba")


def load(user):
    try:
        return json.loads((ROOT / "content" / "users" / str(user.get("id", "")) / "confianza.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _plano(t):
    t = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", str(t), flags=re.I)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    return re.sub(r"\s+([.,;:])", r"\1", re.sub(r"\s+", " ", t)).lower()


def _leer(url):
    if url not in WEBS:
        try:
            import requests
            r = requests.get(url, timeout=25, headers={"user-agent": "Mozilla/5.0 agencia"})
            r.raise_for_status()
            r.encoding = "utf-8"
            WEBS[url] = _plano(r.text)
        except Exception:  # noqa: BLE001
            WEBS[url] = ""
    return WEBS[url]


def faltan(conf, exige):
    """Frases que ya no están en la web del producto (vacío = todo sigue siendo verdad)."""
    out = []
    for web, frases in (exige or {}).items():
        txt = _leer((conf.get("webs") or {}).get(web, ""))
        out += [f for f in frases if _plano(f).strip() not in txt]
    return out


def _uso(user, queue):
    """Última fecha de cada pieza de confianza, publicada o programada."""
    import rendimiento
    ult = {}
    filas = [(q.get("confianza"), q.get("publishAt")) for q in queue if q.get("status") in VIVAS]
    filas += [(r.get("confianza"), r.get("fecha")) for r in rendimiento.load(user).get("posts", {}).values() if not r.get("anulada")]
    for pid, f in filas:
        if pid and f:
            d = datetime.fromisoformat(f)
            if pid not in ult or d > ult[pid]:
                ult[pid] = d
    return ult


def siguiente(user, queue, now, log=print):
    """La pieza de confianza que toca (la que hace más que no sale), o None si ha salido una hace poco."""
    conf = load(user)
    piezas = conf.get("piezas") or []
    if not piezas:
        return None
    ult = _uso(user, queue)
    if ult and now - max(ult.values()) < timedelta(days=int(conf.get("cada_dias", 8))):
        return None
    orden = sorted(enumerate(piezas), key=lambda kp: (ult[kp[1]["id"]].timestamp() if kp[1]["id"] in ult else 0, kp[0]))
    for _, p in orden:
        mal = faltan(conf, p.get("exige"))
        if not mal:
            return p
        log(f"    🛡 «{p['id']}» no se usa: la web ya no dice «{mal[0]}» (o no responde)")
    return None


def url_captura(user, nombre):
    """La dirección de una captura por su nombre de archivo, de las que hay en producto.md."""
    import brain
    prod = brain.producto(user) or {}
    return next((u for u, _ in prod.get("capturas", []) if u.rsplit("/", 1)[-1] == nombre), "")


def aplicar(user, piece, pieza):
    """Convierte una pieza del plan (carrusel o post) en la pieza de confianza que toca."""
    esc = []
    for e in pieza["escenas"]:
        u = url_captura(user, e.get("captura", ""))
        esc.append({"titulo": e["titulo"], "texto": e["texto"], "emoji": "", "visual": "CAPTURA " + u if u else "", "visuales": [], "foto": "", "grafico": None})
    port = url_captura(user, pieza.get("portada", ""))
    piece.update({"tipo": "carrusel", "tema": pieza["tema"], "gancho": pieza["gancho"], "escenas": esc, "caption": pieza["caption"],
                  "hashtags": pieza.get("hashtags", ""), "cta": "Enlace en el perfil", "objetivo": "confianza", "serie": "", "episodio": 0,
                  "confianza": pieza["id"], "visual": "CAPTURA " + port if port else "", "foto": "", "fondo": "ia", "layout": "cine", "stickers": []})
    return piece


def frase_app(user, tema):
    """(frase, captura) con lo que hace la app para ese tema. Está escrita y comprobada: la IA se inventaba funciones."""
    import brain
    conf = load(user)
    fam = brain.familia(tema)
    filas = conf.get("frases_app") or []
    for x in [x for x in filas if fam in x["familias"]] + [x for x in filas if "otros" in x["familias"]]:
        if not faltan(conf, x.get("exige")):
            return x["texto"], url_captura(user, x["captura"])
    return "", ""


def poner_frase(user, piece, prod):
    """Cambia la frase del producto de un guion por la comprobada, con la captura que la enseña."""
    texto, url = frase_app(user, piece.get("tema"))
    bs = piece.get("beats") or []
    if not texto or not url or len(bs) < 4:
        return False
    es_cta = lambda t: prod["cta"].lower()[:20] in t.lower()  # noqa: E731
    cuerpo = [b for k, b in enumerate(bs) if not (k >= len(bs) - 3 and (es_cta(b["t"]) or prod["nombre"].lower() in b["t"].lower()))]
    piece["beats"] = cuerpo + [{"t": texto, "img": ""}, {"t": prod["cta"].rstrip(".") + ".", "img": ""}]
    piece["guion"] = [b["t"] for b in piece["beats"]]
    piece["captura_url"] = url
    return True


def frase_en_pie(user, cap, tema, prod):
    """Lo mismo en el pie de foto: la línea que habla de la app, por la comprobada."""
    texto, _ = frase_app(user, tema)
    lineas = str(cap).split("\n")
    for k, x in enumerate(lineas[1:], 1):
        if texto and re.match(re.escape(prod["nombre"]) + r"\b", x.strip(), re.I) and prod["cta"].lower()[:20] not in x.lower():
            lineas[k] = texto
            break
    return "\n".join(lineas)


def linea(user, n=0):
    """Una línea verificada para el pie de las piezas de producto (rota entre las que siguen siendo verdad)."""
    conf = load(user)
    ok = [x["texto"] for x in conf.get("lineas") or [] if not faltan(conf, x.get("exige"))]
    return ok[n % len(ok)] if ok else ""


def sello(user):
    """El rótulo que acompaña a la captura de la app al final de un reel de producto."""
    conf = load(user)
    s = conf.get("sello") or {}
    return s.get("texto", "") if s and not faltan(conf, s.get("exige")) else ""

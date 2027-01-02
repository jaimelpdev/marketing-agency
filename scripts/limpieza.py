"""Limpieza de reglas: la agencia acumula normas de tres sitios y, con las semanas, unas repiten o contradicen a otras.

Quién manda, de más a menos:
  1. las reglas fijas que el código hace cumplir (reglas.py),
  2. las notas del dueño,
  3. lo que la agencia ha ido aprendiendo (memoria: aprendizajes, que_evitar y promesas_pendientes).
Solo se retiran reglas del tercer grupo. Las notas del dueño no se tocan nunca: si dos chocan, se le avisa en la app.
Lo retirado queda en mem["reglas"] con su motivo, para que se vea en la app y el estratega no lo vuelva a escribir."""
import hashlib
import json
import re
import unicodedata
from datetime import date

import reglas

LISTAS = ("aprendizajes", "que_evitar", "promesas_pendientes")
FIJAS = [
    f"Los reels tienen {reglas.MAX_PALABRAS} palabras como mucho (unos 22 segundos)",
    "Como mucho un reel al día",
    "El simulador solo se nombra dentro de un error y lo que cuesta («En ACC, si haces X, pierdes Y»)",
    "Los reels sin producto cierran con «Sígueme para…» y un motivo; no anuncian qué vídeo saldrá mañana",
    "Nada de premios, sorteos, regalos, guías por privado, cifras de usuarios ni resultados garantizados",
]
VACIAS = set("los las del que con por para una uno unos unas como mas muy sus son este esta cada solo sin".split())
NEGACION = re.compile(r"\b(?:no|nunca|jam[aá]s|sin|evita\w*|deja de|prohibid\w*)\b", re.I)
PALABRAS = re.compile(r"(?<!\d)(\d{2,3})\s*(?:(?:[-\u2010-\u2015]|a|y)\s*(\d{2,3}))?\s*palabras", re.I)
TEASER = re.compile(r"\bma[ñn]ana\b[^.]{0,20}\b(?:ver|veremos|vemos|toca|hablamos|te cuento)\b", re.I)


def texto(x):
    return str(x.get("t", "") if isinstance(x, dict) else x).strip()


def _plano(t):
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if not unicodedata.combining(c))


def _raices(t):
    return {w[:6] for w in re.findall(r"[a-z]{3,}", _plano(t)) if w not in VACIAS}


def repetida(a, b):
    """Dicen lo mismo con palabras parecidas. Con cifras distintas, o si solo una niega, no son la misma regla."""
    if sorted(re.findall(r"\d+", a)) != sorted(re.findall(r"\d+", b)) or bool(NEGACION.search(a)) != bool(NEGACION.search(b)):
        return False
    x, y = _raices(a), _raices(b)
    return bool(x and y) and len(x & y) / len(x | y) >= 0.6


def choca_fija(t, lista):
    """La regla fija a la que contradice una norma aprendida, o ""."""
    if lista == "que_evitar":  # ahí lo escrito es justo lo que NO se hace
        return ""
    for m in PALABRAS.finditer(t):
        antes = t[max(0, m.start() - 10):m.start()].lower()
        if int(m.group(2) or m.group(1)) > reglas.MAX_PALABRAS and not re.search(r"m[aá]s de|>", antes):
            return FIJAS[0]
    return FIJAS[3] if TEASER.search(t) else ""


def huella(mem, notas):
    return hashlib.sha1(json.dumps([[texto(n) for n in notas], [mem.get(k) or [] for k in LISTAS], FIJAS], ensure_ascii=False).encode()).hexdigest()[:12]


def sin_ia(mem):
    """Lo evidente, sin gastar cupo: repetidas dentro de la misma lista y choques con las reglas fijas."""
    fuera = []
    for k in LISTAS:
        quedan = []
        for t in mem.get(k) or []:
            fija = choca_fija(str(t), k)
            igual = next((x for x in quedan if repetida(str(t), str(x))), "")
            if fija or igual:
                fuera.append({"t": str(t), "motivo": "choca" if fija else "repetida", "con": fija or str(igual)})
            else:
                quedan.append(t)
        mem[k] = quedan
    return fuera


def con_ia(mem, notas, key, log=print):
    """Las contradicciones de significado. Devuelve (retiradas, avisos) o None si la IA no ha contestado bien."""
    import brain
    filas = [("fija", t, None) for t in FIJAS] + [("nota", texto(n), None) for n in notas if texto(n)]
    filas += [("aprendida", str(t), k) for k in LISTAS for t in mem.get(k) or []]
    total = sum(1 for f in filas if f[0] == "aprendida")
    if total + sum(1 for f in filas if f[0] == "nota") < 2:
        return [], []
    nombre = {"aprendizajes": "HAZLO", "que_evitar": "EVÍTALO", "promesas_pendientes": "PENDIENTE"}
    prompt = """Revisas las reglas que sigue una agencia de contenido. Con el tiempo se han acumulado y algunas se repiten o se contradicen.

REGLAS (número · quién la puso · regla). EVÍTALO significa que lo escrito es lo que NO hay que hacer.
""" + "\n".join(f"{i}. [{q}{' · ' + nombre[k] if k else ''}] {t}" for i, (q, t, k) in enumerate(filas, 1)) + """

Busca SOLO parejas claras:
- "choca": no se pueden cumplir las dos a la vez.
- "repetida": las dos piden exactamente lo mismo.
No son pareja dos reglas que se complementan, que hablan de formatos distintos, o un HAZLO y un EVÍTALO que piden lo mismo desde los dos lados. Si dudas, no la pongas.
En cada pareja, "quitar" es la que sobra y "queda" la que manda: fija manda sobre nota, y nota sobre aprendida. Entre dos aprendidas, queda la más concreta.

Responde SOLO con JSON: {"parejas":[{"quitar":0,"queda":0,"tipo":"choca|repetida"}]} (lista vacía si no hay ninguna)"""
    try:
        j = brain.writer_json(prompt, key, log)
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ Limpieza de reglas: {str(e)[:120]}")
        return None
    if not isinstance(j, dict) or not isinstance(j.get("parejas"), list):
        return None
    rango = {"fija": 0, "nota": 1, "aprendida": 2}
    fuera, avisos, idos = [], [], set()
    for p in j["parejas"]:
        try:
            a, b, tipo = int(p["quitar"]), int(p["queda"]), str(p["tipo"])
        except (KeyError, TypeError, ValueError):
            continue
        if a == b or not (1 <= a <= len(filas) and 1 <= b <= len(filas)) or tipo not in ("choca", "repetida"):
            continue
        if rango[filas[a - 1][0]] < rango[filas[b - 1][0]]:  # la IA se ha equivocado de lado: manda quien manda
            a, b = b, a
        if a in idos or b in idos:
            continue
        quien, t, k = filas[a - 1]
        dato = {"t": t, "motivo": tipo, "con": filas[b - 1][1]}
        if quien == "nota":
            avisos.append(dato)
        elif quien == "aprendida" and len(fuera) < max(1, total // 2):  # una mala respuesta no puede vaciar la memoria
            fuera.append(dato)
            idos.add(a)
            mem[k] = [x for x in mem[k] if str(x) != t]
    return fuera, avisos


def pasar(mem, notas, key, log=print, hoy=None):
    """Limpia las reglas si han cambiado desde la última vez. Devuelve True si la memoria ha cambiado."""
    hoy = hoy or date.today().isoformat()
    r = mem.get("reglas") or {}
    if r.get("huella") == huella(mem, notas):
        return False
    fuera = sin_ia(mem)
    avisos = r.get("avisos") or []
    if r.get("intento") == hoy and not fuera:  # una revisión al día: si la IA no contesta, se reintenta mañana
        return False
    ia = con_ia(mem, notas, key, log)
    if ia is not None:
        fuera, avisos = fuera + ia[0], ia[1]
    vistos, quitadas = set(), []
    for x in [{**f, "fecha": hoy} for f in fuera] + (r.get("quitadas") or []):
        if x["t"] not in vistos:
            vistos.add(x["t"])
            quitadas.append({**x, "t": x["t"][:220], "con": x["con"][:220]})
    mem["reglas"] = {"revisado": hoy if ia is not None else r.get("revisado"), "intento": hoy, "quitadas": quitadas[:12], "avisos": avisos[:6],
                     "huella": huella(mem, notas) if ia is not None else ""}
    for f in fuera:
        log(f"  🧹 Regla retirada ({f['motivo']}): «{f['t'][:90]}» ← manda «{f['con'][:70]}»")
    for a in avisos:
        log(f"  🙋 Nota del dueño por aclarar ({a['motivo']}): «{a['t'][:90]}» / «{a['con'][:70]}»")
    return True


def retiradas(mem):
    """Para el estratega: lo que ya se quitó y no debe volver a escribir."""
    q = (mem.get("reglas") or {}).get("quitadas") or []
    return "\n".join(f"- {x['t']}" for x in q if x.get("motivo") == "choca") or "(ninguna)"

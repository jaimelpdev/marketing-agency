"""Reglas que el código hace cumplir, diga lo que diga la IA. Salen de los datos de la cuenta
(content/users/<id>/aprendizajes_agencia.md): duración del guion, ganchos, cierre y nada de pruebas inventadas."""
import re

MAX_PALABRAS = 65  # unos 22 s de voz
TOPE = 72  # a partir de aquí el guion no entra en la bolsa (margen para la corrección técnica del revisor)

SIMS = re.compile(r"iracing|\bacc\b|assetto|\blmu\b|le mans ultimate|\bf1 ?2\d|gran turismo|\bgt7\b|rfactor|\brf2\b|ams ?2|automobilista|raceroom|forza|beamng|\bwrc\b", re.I)
PERDIDA = re.compile(r"pierd|perder|arruin|regala|tirando|destroz|bloque|trompe|error|fallo|fallando|\bmal\b|te cuesta", re.I)
SEGUIR = re.compile(r"s[ií]gue(?:me|nos)\b|\bsigue (?:a |esta |nuestra |la |mi )?(?:cuenta|perfil|canal|para m[aá]s)"
                    r"|\bseguir (?:esta |la |nuestra |mi )?(?:cuenta|perfil)|dale a seguir|hazte seguidor", re.I)
# opiniones, usuarios, notas o avales que nadie ha comprobado: hunden la confianza si alguien pregunta por ellos
INVENTADO = re.compile(r"(?:miles|cientos|millones|decenas) de (?:pilotos|usuarios|personas|simracers|descargas)|\d[\d.,]* ?(?:pilotos|usuarios|descargas|opiniones|rese[ñn]as)"
                       r"|(?:nuestros|los) (?:usuarios|clientes) (?:dicen|opinan|mejoran|ya)|(?:cinco|5|4[.,]\d) estrellas|recomendad[oa] por|la mejor app|n[uú]mero (?:uno|1)\b"
                       r"|garantizad|te garantiz|resultados asegurados|oferta limitada|[uú]ltimas plazas|solo hoy", re.I)
# promesas que la agencia no puede cumplir sola
PROMESA = re.compile(r"\bpremi(?:o|os|a|amos|ar|aremos)\b|sorteo|regal(?:o|amos)|te (?:paso|mando|env[ií]o) (?:la|el|una|un) (?:gu[ií]a|pdf|plantilla|setup)"
                     r"|(?:m[aá]s|otros) (?:consejos|trucos|v[ií]deos)[^.]{0,40}\b(?:enlace|bio)\b", re.I)  # el enlace lleva a la app, no a más consejos

MOTIVOS = {"neumáticos": "aprender a cuidar los neumáticos", "telemetría": "entender lo que dicen tus vueltas", "frenada": "frenar mejor en cada curva",
           "acelerador": "salir mejor de cada curva", "trazada": "trazar mejor cada curva", "equipo": "ajustar bien tu equipo",
           "setup": "entender el setup sin líos", "práctica": "entrenar con cabeza"}


def palabras(piece):
    return sum(len(str(b.get("t", "")).split()) for b in piece.get("beats") or [])


def gancho_malo(g):
    """Motivo por el que un gancho no vale, o "". Nombrar el simulador solo funciona dentro de un «si haces X, pierdes Y»."""
    g = str(g or "")
    if SIMS.search(g) and not (re.search(r"\bsi\b", g, re.I) and PERDIDA.search(g)):
        return "nombra el simulador sin decir el error y lo que cuesta"
    if INVENTADO.search(g):
        return "promete algo que no se puede demostrar"
    return ""


def cierre_seguir(tema):
    import brain
    return f"Sígueme para {MOTIVOS.get(brain.familia(tema), 'mejorar vuelta a vuelta')}."


def cierre_ok(frase):
    """El cierre de un reel sin producto: pide seguir y dice para qué."""
    return bool(SEGUIR.search(str(frase)) and re.search(r"\bpara\b\s+\w+", str(frase), re.I))


def fallos_guion(piece, prod=None):
    """Lo que incumple un guion ya escrito (vacío = se puede grabar)."""
    fr = [str(b.get("t", "")) for b in piece.get("beats") or []]
    if not fr:
        return []
    out, todo = [], " ".join(fr)
    if INVENTADO.search(todo):
        out.append(f"afirma algo sin pruebas («{INVENTADO.search(todo).group(0)}»)")
    if PROMESA.search(todo):
        out.append(f"promete algo que no se va a cumplir («{PROMESA.search(todo).group(0)}»)")
    if piece.get("tipo") != "reel":
        return out
    n = palabras(piece)
    if n > TOPE:
        out.append(f"{n} palabras (máximo {MAX_PALABRAS})")
    g = gancho_malo(fr[0])
    if g:
        out.append("el gancho " + g)
    if prod:
        if not any(prod["nombre"].lower() in x.lower() for x in fr[-3:]):
            out.append(f"no nombra {prod['nombre']} al final")
    elif not cierre_ok(fr[-1]):
        out.append("no cierra con «sígueme para…»")
    return out


def cerrar(piece, prod=None, previas=None):
    """Arregla sin IA el final del guion si una corrección se lo ha cargado: el producto y su llamada, o el «sígueme para…»."""
    bs = piece.get("beats") or []
    if len(bs) < 3 or piece.get("tipo") == "historia":
        return
    if prod:
        cta = prod["cta"].rstrip(".") + "."
        if not any(prod["nombre"].lower() in b["t"].lower() for b in bs[-3:]):
            antes = next((x for x in reversed(previas or []) if prod["nombre"].lower() in x.lower()), "")
            if antes:
                k = -2 if prod["cta"].lower()[:20] in bs[-1]["t"].lower() else -1
                bs[k]["t"] = antes
        if prod["cta"].lower()[:20] not in bs[-1]["t"].lower():
            bs.append({"t": cta, "img": ""})
    elif not cierre_ok(bs[-1]["t"]):
        if SEGUIR.search(bs[-1]["t"]) or re.search(r"enlace|perfil|bio\b|comenta|gu[aá]rda", bs[-1]["t"], re.I):
            bs[-1]["t"] = cierre_seguir(piece.get("tema"))
        else:
            bs.append({"t": cierre_seguir(piece.get("tema")), "img": ""})
    piece["guion"] = [b["t"] for b in bs]

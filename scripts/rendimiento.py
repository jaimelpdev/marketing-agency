"""Rendimiento real de lo publicado por la agencia: visualizaciones, alcance e interacción de cada pieza (vía Zernio),
con su gancho y su tipo de gancho. De aquí sale qué ganchos retienen a la gente en ESTA cuenta, y el planificador,
el estratega y el elector de ganchos lo usan.

Se guarda en content/users/<id>/rendimiento.json (se conserva aunque la pieza salga de la cola)."""
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_FETCH = 25  # consultas a Zernio por ejecución, como mucho

SIMS = r"iracing|\bacc\b|assetto|lmu|le mans ultimate|\bf1 ?2\d|gran turismo|\bgt7\b|rfactor|\brf2\b|ams ?2|automobilista|raceroom"
FORMULAS = [  # (tipo, patrón): gana el primero que coincide
    ("nadie te cuenta", r"nadie te|nadie (?:lo )?cuenta|nadie habla|el secreto|truco que"),
    ("mito", r"\bmito\b|no es verdad|mentira|crees que|te han dicho|aunque parezca|en realidad"),
    ("error común", r"\berror\b|\bfallo\b|\bmal\b|equivoc|pierdes|perder|deja de|no hagas|evita|cuidado|\bsi\b.*(?:regalando|tirando|arruina|destroza)"),
    ("pregunta", r"\?"),
    ("nombra el simulador", SIMS),
    ("resultado concreto", r"\d|más rápido|décima|segundo|gana|mejora|consigue|vuelta"),
]
NOMBRES = {"pregunta": "pregunta directa", "directo": "afirmación directa"}


def formula(hook):
    h = str(hook or "").lower()
    for name, pat in FORMULAS:
        if re.search(pat, h):
            return name
    return "directo"


def _path(user):
    return ROOT / "content" / "users" / str(user.get("id", "")) / "rendimiento.json"


def load(user):
    try:
        return json.loads(_path(user).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"posts": {}}


def _num(d, *keys):
    for k in keys:
        v = d.get(k)
        if isinstance(v, (int, float)) and v >= 0:
            return v
    return None


def parse(r):
    """De la respuesta de Zernio (/analytics?postId= o /posts/:id) a cifras propias. None si aún no hay datos."""
    if not isinstance(r, dict):
        return None
    a = r.get("analytics") if isinstance(r.get("analytics"), dict) else None
    if not a:
        post = r.get("post") if isinstance(r.get("post"), dict) else r
        for p in post.get("platformAnalytics") or post.get("platforms") or []:
            if isinstance(p, dict) and isinstance(p.get("analytics"), dict) and (p.get("platform") in (None, "instagram")):
                a = p["analytics"]
                break
    if not a:
        return None
    m = {
        "views": _num(a, "views", "plays", "videoViews", "totalViews"),
        "reach": _num(a, "reach"),
        "impressions": _num(a, "impressions"),
        "likes": _num(a, "likes", "totalLikes") or 0,
        "comments": _num(a, "comments", "totalComments") or 0,
        "shares": _num(a, "shares") or 0,
        "saves": _num(a, "saves") or 0,
        "follows": _num(a, "follows") or 0,
    }
    for k, v in a.items():  # tiempo medio de visionado (Reels/TikTok), si la red lo da
        if isinstance(v, (int, float)) and re.search(r"avg|average", k, re.I) and re.search(r"watch|view", k, re.I):
            m["avg_watch"] = round(v / 1000, 2) if v > 600 else v  # a veces viene en milisegundos
            break
    dur = _num(a, "videoDurationSeconds")
    if dur and m.get("avg_watch"):
        m["retencion"] = round(min(1.0, m["avg_watch"] / dur), 2)
    if not any(m.get(k) for k in ("views", "reach", "impressions", "likes")):
        return None
    return m


def fetch(zid, api):
    for path in (f"/analytics?postId={zid}", f"/posts/{zid}"):
        try:
            m = parse(api("POST", "/admin/zernio", {"method": "GET", "path": path}))
            if m:
                return m
        except Exception:  # noqa: BLE001
            continue
    return None


def update(user, queue, api, log=print, now=None):
    """Mide lo que la agencia publicó hace más de un día y menos de un mes. Cada pieza se vuelve a medir
    a los ~3 y ~7 días (las visualizaciones siguen subiendo) y luego queda fija."""
    now = now or datetime.now(timezone.utc)
    led = load(user)
    posts = led.setdefault("posts", {})
    for it in queue:
        zid = it.get("zernioPostId")
        if not zid or zid == "ok" or it.get("status") not in ("scheduled", "published"):
            continue
        try:
            when = datetime.fromisoformat(it["publishAt"])
        except Exception:  # noqa: BLE001
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        rec = posts.setdefault(zid, {})
        hook = str(it.get("gancho") or "").strip()
        rec.update({"fecha": when.isoformat(), "tipo": it.get("tipo"), "tema": str(it.get("tema") or "")[:140],
                    **({"gancho": hook[:160]} if hook else {}), **({"producto": True} if it.get("producto") else {}), **({"confianza": it["confianza"]} if it.get("confianza") else {}),
                    **({"media": it["media"][:1]} if it.get("media") else {}),
                    **({"bolsa": it["bolsa"]} if it.get("bolsa") else {})})
    vivos = {it.get(k) for it in queue for k in ("zernioPostId", "zernioPostIdExtra") if it.get("status") in ("scheduled", "published")}
    for zid, rec in posts.items():
        rec["formula"] = formula(rec.get("gancho") or rec.get("tema"))
        if rec.get("m") or zid in vivos:
            rec.pop("anulada", None)
        else:  # se sustituyó o se quitó antes de salir: ni cuenta como publicada ni gasta consultas
            rec["anulada"] = True
    hechas = 0
    for zid, rec in sorted(posts.items(), key=lambda kv: kv[1].get("fecha", ""), reverse=True):
        try:
            when = datetime.fromisoformat(rec["fecha"])
        except Exception:  # noqa: BLE001
            continue
        age = now - when
        if age < timedelta(hours=24) or age > timedelta(days=30) or rec.get("fija") or rec.get("anulada"):
            continue
        last = rec.get("medido")
        if last:
            prev = datetime.fromisoformat(last)
            due = (prev - when < timedelta(days=3) <= age) or (prev - when < timedelta(days=7) <= age)
            if not due:
                continue
        if hechas >= MAX_FETCH:
            break
        m = fetch(zid, api)
        hechas += 1
        if not m:
            continue
        rec["m"] = m
        rec["medido"] = now.isoformat()
        if age >= timedelta(days=7):
            rec["fija"] = True
    led["actualizado"] = now.isoformat()
    _path(user).parent.mkdir(parents=True, exist_ok=True)
    _path(user).write_text(json.dumps(led, ensure_ascii=False, indent=1), encoding="utf-8")
    medidas = sum(1 for r in posts.values() if r.get("m"))
    if hechas:
        log(f"  📈 Rendimiento: {hechas} publicación(es) medidas ahora; {medidas} con datos en total")
    return led


def _score(r):
    m = r.get("m") or {}
    return m.get("views") or m.get("reach") or m.get("impressions") or 0


def _eng(r):
    m = r.get("m") or {}
    return m.get("likes", 0) + 3 * (m.get("comments", 0) + m.get("shares", 0) + m.get("saves", 0)) + 10 * m.get("follows", 0)


def stats(user):
    """Resumen por tipo de gancho y los mejores/peores ganchos, solo de vídeos (reels) con datos."""
    posts = [r for r in load(user).get("posts", {}).values() if r.get("m") and r.get("tipo") == "reel" and _score(r)]
    if len(posts) < 4:
        return {}
    med = sorted(_score(r) for r in posts)[len(posts) // 2]
    by = {}
    for r in posts:
        by.setdefault(r.get("formula") or "directo", []).append(r)
    formulas = sorted(({"formula": NOMBRES.get(k, k), "n": len(v), "vistas_media": round(sum(map(_score, v)) / len(v)),
                        "frente_a_la_mediana": round(sum(map(_score, v)) / len(v) / med, 2) if med else None,
                        **({"retencion_media": round(sum(x["m"]["retencion"] for x in v if x["m"].get("retencion")) / max(1, sum(1 for x in v if x["m"].get("retencion"))), 2)}
                           if any(x["m"].get("retencion") for x in v) else {})}
                       for k, v in by.items()), key=lambda x: -x["vistas_media"])
    ranked = sorted(posts, key=_score, reverse=True)
    fmt = lambda r: {"gancho": r.get("gancho") or r.get("tema"), "vistas": _score(r), "interaccion": _eng(r), "formula": NOMBRES.get(r.get("formula"), r.get("formula"))}
    prod = [r for r in posts if r.get("producto")]
    resto = [r for r in posts if not r.get("producto")]
    mediana = lambda v: sorted(map(_score, v))[len(v) // 2]  # noqa: E731
    return {"reels_medidos": len(posts), "mediana_vistas": med, "por_formula": formulas,
            "mejores": [fmt(r) for r in ranked[:3]], "peores": [fmt(r) for r in ranked[-3:]] if len(ranked) >= 6 else [],
            **({"producto": {"n": len(prod), "mediana": mediana(prod), "resto_n": len(resto), "resto_mediana": mediana(resto)}} if len(prod) >= 3 and len(resto) >= 3 else {})}


def confianza_stats(user):
    """Cómo van las piezas de confianza (dudas sobre el producto) frente al resto de carruseles: alcance y guardados."""
    filas = [r for r in load(user).get("posts", {}).values() if r.get("m") and r.get("tipo") == "carrusel"]
    media = lambda v, k: round(sum(x["m"].get(k) or 0 for x in v) / len(v))  # noqa: E731
    out = {}
    for k, v in (("confianza", [r for r in filas if r.get("confianza")]), ("resto", [r for r in filas if not r.get("confianza")])):
        if v:
            out[k] = {"n": len(v), "alcance": media(v, "reach"), "guardados": media(v, "saves")}
    return out


def hooks_text(user):
    """Para los prompts: qué ganchos funcionan aquí, en pocas líneas y con la cautela que piden los datos."""
    s = stats(user)
    if not s:
        return ""
    pocos = s["reels_medidos"] < 12
    lines = [f"\n- QUÉ GANCHOS FUNCIONAN EN ESTA CUENTA (visualizaciones reales de {s['reels_medidos']} reels; mediana {s['mediana_vistas']}"
             + ("; aún son pocos datos: tómalo como pista, no como ley" if pocos else "") + "):"]
    for f in s["por_formula"]:
        if f["n"] >= 2:
            ret = f" · retención {int(f['retencion_media'] * 100)} %" if f.get("retencion_media") else ""
            lines.append(f"  · {f['formula']}: {f['vistas_media']} vistas de media ({f['n']} reels, ×{f['frente_a_la_mediana']} la mediana){ret}")
    for r in s["mejores"]:
        lines.append(f"  · ✅ «{str(r['gancho'])[:110]}» → {r['vistas']} vistas")
    for r in s["peores"]:
        lines.append(f"  · ❌ «{str(r['gancho'])[:110]}» → {r['vistas']} vistas")
    p = s.get("producto")
    if p:
        lines.append(f"  · Reels que terminan con el producto: mediana de {p['mediana']} vistas ({p['n']}); el resto, {p['resto_mediana']} ({p['resto_n']})")
    c = confianza_stats(user)
    if c.get("confianza"):
        lines.append("  · Carruseles de dudas sobre el producto: " + "; ".join(f"{k}, {v['alcance']} de alcance y {v['guardados']} guardados de media ({v['n']})" for k, v in c.items()))
    lines.append("  Usa más los tipos de gancho que están por encima de la mediana y varía el resto; nunca copies un gancho entero.")
    return "\n".join(lines)


# ---------------------------------------------------------------- horario de los reels
# La prueba de 14:00 contra 20:30 acabó el 21/12/2026: ganaron las 14:00. Para probar otra vez, "horas_prueba": ["14:00", "18:00"] en ajustes.json.
HORAS_PRUEBA = ["14:00"]
ASIGNADAS = {}  # reels a los que ya se ha puesto hora en esta ejecución


def _horas(user):
    try:
        aj = json.loads((_path(user).parent / "ajustes.json").read_text(encoding="utf-8"))
        h = [x for x in aj.get("horas_prueba") or [] if re.match(r"^\d{1,2}:\d{2}$", str(x))]
        return h or HORAS_PRUEBA
    except Exception:  # noqa: BLE001
        return HORAS_PRUEBA


def _franja(dt, cands):
    mins = dt.hour * 60 + dt.minute
    best = min(cands, key=lambda c: abs(int(c.split(":")[0]) * 60 + int(c.split(":")[1]) - mins))
    d = abs(int(best.split(":")[0]) * 60 + int(best.split(":")[1]) - mins)
    return best if d <= 120 else None


def por_hora(user, tz):
    cands = _horas(user)
    out = {c: [] for c in cands}
    for r in load(user).get("posts", {}).values():
        if r.get("tipo") == "reel" and _score(r):
            c = _franja(datetime.fromisoformat(r["fecha"]).astimezone(tz), cands)
            if c:
                out[c].append(_score(r))
    return out


def hora_reel(user, tz, queue=(), now=None):
    """A qué hora sale el próximo reel: primero se prueban las franjas por igual (3 reels medidos en cada una);
    luego gana la de más visualizaciones (mediana), y 1 de cada 4 reels sigue probando la otra."""
    cands = _horas(user)
    if len(cands) == 1:
        return cands[0]
    now = now or datetime.now(tz)
    medidos = por_hora(user, tz)
    futuros = {c: 0 for c in cands}
    for q in queue:
        if q.get("tipo") == "reel" and q.get("publishAt") and q.get("status") in ("pending", "scheduled", "esperando_veo", "hueco"):
            dt = datetime.fromisoformat(q["publishAt"]).astimezone(tz)
            c = _franja(dt, cands) if dt > now else None
            if c:
                futuros[c] += 1
    if min(len(v) for v in medidos.values()) < 3:
        pick = min(cands, key=lambda c: (len(medidos[c]) + futuros[c], cands.index(c)))
    else:
        med = {c: sorted(v)[len(v) // 2] for c, v in medidos.items()}
        ranked = sorted(cands, key=lambda c: -med[c])
        total = sum(len(v) for v in medidos.values()) + sum(futuros.values())
        pick = ranked[1] if total % 4 == 3 else ranked[0]
    return pick


def horas_text(user, tz):
    m = por_hora(user, tz)
    if sum(len(v) for v in m.values()) < 2:
        return ""
    parts = [f"{c} → {round(sum(v) / len(v))} vistas de media ({len(v)} reels)" for c, v in m.items() if v]
    return "\n- HORA DE LOS REELS" + (" (prueba en curso)" if len(m) > 1 else " (fija)") + ": " + " · ".join(parts)


# ---------------------------------------------------------------- reciclar el mejor reel como historia
def reciclar(user, queue, tz, docs, now=None):
    """Si un reel de hace 3-21 días va por encima de la mediana, lo vuelve a sacar como historia (como mucho uno
    cada 3 días y en un día sin otra historia). Devuelve la pieza nueva de la cola o None."""
    now = now or datetime.now(tz)
    try:  # "reciclar": false en ajustes.json → nunca se vuelve a sacar un reel (el dueño no quiere consejos repetidos)
        if json.loads((Path(docs).parent / "content" / "users" / str(user.get("id", "")) / "ajustes.json").read_text(encoding="utf-8")).get("reciclar") is False:
            return None
    except Exception:  # noqa: BLE001
        pass
    led = load(user)
    posts = led.get("posts", {})
    reels = [r for r in posts.values() if r.get("tipo") == "reel" and _score(r)]
    if len(reels) < 3:
        return None
    ult = led.get("ultimo_reciclado")
    if ult and now.date() < (datetime.fromisoformat(ult).date() + timedelta(days=3)):
        return None
    med = sorted(_score(r) for r in reels)[len(reels) // 2]
    cands = []
    for zid, r in posts.items():
        if r.get("tipo") != "reel" or r.get("reciclado") or not r.get("media") or _score(r) < med:
            continue
        age = now - datetime.fromisoformat(r["fecha"])
        if timedelta(days=3) <= age <= timedelta(days=21) and (Path(docs) / r["media"][0]).exists():
            cands.append((zid, r))
    if not cands:
        return None
    zid, r = max(cands, key=lambda x: _score(x[1]))
    historias = {datetime.fromisoformat(q["publishAt"]).astimezone(tz).date() for q in queue
                 if q.get("tipo") == "historia" and q.get("status") in ("pending", "scheduled", "esperando_veo", "hueco")}
    for d in range(1, 4):
        day = (now + timedelta(days=d)).date()
        if day not in historias:
            when = datetime(day.year, day.month, day.day, 19, 0, tzinfo=tz)
            break
    else:
        return None
    item = {"id": f"rc-{now.strftime('%Y%m%d')}-{zid[-6:]}", "date": now.date().isoformat(), "source": "reciclado",
            "tipo": "historia", "tema": "De nuevo: " + str(r.get("tema") or ""), "publishAt": when.isoformat(),
            "caption": "", "media": list(r["media"]), "status": "pending", "attempts": 0}
    r["reciclado"] = when.isoformat()
    led["ultimo_reciclado"] = now.isoformat()
    _path(user).write_text(json.dumps(led, ensure_ascii=False, indent=1), encoding="utf-8")
    return item

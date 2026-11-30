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
    ("error común", r"\berror\b|\bfallo\b|\bmal\b|equivoc|pierdes|perder|deja de|no hagas|evita|cuidado"),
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
                    **({"gancho": hook[:160]} if hook else {}), **({"producto": True} if it.get("producto") else {})})
        rec["formula"] = formula(rec.get("gancho") or rec.get("tema"))
    hechas = 0
    for zid, rec in sorted(posts.items(), key=lambda kv: kv[1].get("fecha", ""), reverse=True):
        try:
            when = datetime.fromisoformat(rec["fecha"])
        except Exception:  # noqa: BLE001
            continue
        age = now - when
        if age < timedelta(hours=24) or age > timedelta(days=30) or rec.get("fija"):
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
    return {"reels_medidos": len(posts), "mediana_vistas": med, "por_formula": formulas,
            "mejores": [fmt(r) for r in ranked[:3]], "peores": [fmt(r) for r in ranked[-3:]] if len(ranked) >= 6 else [],
            **({"producto_vs_resto": round((sum(map(_score, prod)) / len(prod)) / med, 2)} if prod and med else {})}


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
    lines.append("  Usa más los tipos de gancho que están por encima de la mediana y varía el resto; nunca copies un gancho entero.")
    return "\n".join(lines)

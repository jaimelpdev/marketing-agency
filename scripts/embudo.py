"""Embudo hasta la descarga, día a día: comentarios con la palabra clave → mensajes privados enviados → conversaciones del
flujo → descargas del instalador en GitHub. Se guarda en content/users/<id>/embudo.json: {"dias": {"AAAA-MM-DD": {...}}}.

- Zernio: GET /comment-automations/{id} (configuración, estadísticas y últimos disparos) y GET /workflows/{id} (estadísticas
  de las conversaciones). Los nombres exactos de los campos no están documentados, así que se guardan todas las cifras
  que vengan en «stats» y se cuentan los disparos de los últimos registros.
- GitHub: la API pública de releases del repositorio del instalador (mensajes.json → "releases"); la cifra incluye las
  descargas de las actualizaciones automáticas, no solo las nuevas instalaciones.
Lo lee el análisis semanal (brain.reflect) para saber qué piezas acaban en descargas, no solo en visualizaciones."""
import json
import os
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RELEASES = "jaimelpdev/lapriq-releases"


def _path(uid):
    return ROOT / "content" / "users" / str(uid) / "embudo.json"


def load(uid):
    try:
        return json.loads(_path(uid).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"dias": {}}


def _cifras(d, pre="", out=None, prof=0):
    """Todas las cifras de un diccionario de estadísticas, aplanadas («runs.completed»: 3)."""
    out = {} if out is None else out
    if isinstance(d, dict) and prof < 3:
        for k, v in d.items():
            if isinstance(v, bool):
                continue
            if isinstance(v, (int, float)):
                out[f"{pre}{k}"] = v
            elif isinstance(v, dict):
                _cifras(v, f"{pre}{k}.", out, prof + 1)
    return out


def _datos(r):
    if isinstance(r, dict):
        for k in ("automation", "workflow", "data"):
            if isinstance(r.get(k), dict):
                return {**r, **r[k]}
    return r if isinstance(r, dict) else {}


def _fecha(x):
    for k in ("createdAt", "triggeredAt", "timestamp", "date", "sentAt"):
        v = x.get(k) if isinstance(x, dict) else None
        if v:
            try:
                return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
            except Exception:  # noqa: BLE001
                pass
    return None


def zernio(api, aid, wid, now, log=print):
    out = {}
    if aid:
        try:
            r = _datos(api("POST", "/admin/zernio", {"method": "GET", "path": f"/comment-automations/{aid}"}))
            out["automatizacion"] = _cifras(r.get("stats") or {})
            logs = next((r[k] for k in ("logs", "recentLogs", "triggerLogs", "recent_logs") if isinstance(r.get(k), list)), [])
            ult = [x for x in logs if (_fecha(x) or now) >= now - timedelta(days=1)]
            out["disparos_24h"] = len(ult)
            out["dm_enviados_24h"] = sum(1 for x in ult if str(x.get("status") or x.get("sendStatus") or "").lower() in ("sent", "success", "delivered", "ok"))
            out["clics_24h"] = sum(1 for x in ult if x.get("clicked") or x.get("linkClicked") or x.get("clickedAt"))
        except Exception as e:  # noqa: BLE001
            log(f"  ⚠ Embudo: no se pudo leer la automatización de comentarios: {str(e)[:120]}")
    if wid:
        try:
            r = _datos(api("POST", "/admin/zernio", {"method": "GET", "path": f"/workflows/{wid}"}))
            out["conversaciones"] = _cifras(r.get("stats") or r.get("runStats") or r.get("executionStats") or {})
        except Exception as e:  # noqa: BLE001
            log(f"  ⚠ Embudo: no se pudo leer el flujo de mensajes: {str(e)[:120]}")
    return out


def descargas(repo=RELEASES, log=print):
    """Descargas acumuladas del instalador (.exe) por versión, de la API pública de GitHub."""
    try:
        h = {"Accept": "application/vnd.github+json", "User-Agent": "agencia-marketing"}
        if os.environ.get("GITHUB_TOKEN"):
            h["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
        req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases?per_page=100", headers=h)
        with urllib.request.urlopen(req, timeout=30) as f:
            rels = json.loads(f.read().decode())
        por = {}
        for rel in rels:
            n = sum(int(a.get("download_count") or 0) for a in rel.get("assets") or [] if str(a.get("name", "")).lower().endswith(".exe"))
            por[rel.get("tag_name") or rel.get("name") or "?"] = n
        return {"total": sum(por.values()), "por_version": por}
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ Embudo: no se pudieron leer las descargas de GitHub: {str(e)[:120]}")
        return {}


def update(user, api, log=print, now=None):
    uid = user.get("id", "")
    cfg = {}
    try:
        cfg = json.loads((ROOT / "content" / "users" / str(uid) / "mensajes.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    if cfg.get("estado") != "activo":
        return None
    now = now or datetime.now(timezone.utc)
    dia = {"hora": now.isoformat(timespec="minutes"), **zernio(api, cfg.get("automatizacion"), cfg.get("workflow"), now, log)}
    dl = descargas(cfg.get("releases") or RELEASES, log)
    if dl:
        dia["descargas"] = dl
    led = load(uid)
    dias = led.setdefault("dias", {})
    dias[now.date().isoformat()] = dia
    led["dias"] = dict(sorted(dias.items())[-400:])
    _path(uid).parent.mkdir(parents=True, exist_ok=True)
    _path(uid).write_text(json.dumps(led, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"  🔻 Embudo: {dia.get('disparos_24h', '?')} comentarios con la palabra en 24 h · descargas totales {dl.get('total', '?')}")
    return led


def _semana(dias, campo, hoy):
    """Diferencia de una cifra acumulada entre hoy y hace ~7 días (None si no hay dos medidas)."""
    def val(d):
        cur = d
        for p in campo.split("/"):
            cur = cur.get(p) if isinstance(cur, dict) else None
        return cur if isinstance(cur, (int, float)) else None
    claves = sorted(k for k in dias if k <= hoy)
    if not claves:
        return None
    fin = val(dias[claves[-1]])
    ini_k = [k for k in claves if k <= (datetime.fromisoformat(hoy) - timedelta(days=7)).date().isoformat()]
    ini = val(dias[ini_k[-1]]) if ini_k else val(dias[claves[0]]) if claves[0] != claves[-1] else None
    return None if fin is None or ini is None else fin - ini


def texto(user, now=None):
    led = load(user.get("id", ""))
    dias = led.get("dias") or {}
    if not dias:
        return ""
    now = now or datetime.now(timezone.utc)
    hoy = now.date().isoformat()
    semana = [v for k, v in dias.items() if k > (now - timedelta(days=7)).date().isoformat()]
    com = sum(int(v.get("disparos_24h") or 0) for v in semana)
    dms = sum(int(v.get("dm_enviados_24h") or 0) for v in semana)
    clics = sum(int(v.get("clics_24h") or 0) for v in semana)
    dl = _semana(dias, "descargas/total", hoy)
    ult = dias[max(dias)]
    conv = ult.get("conversaciones") or {}
    auto = ult.get("automatizacion") or {}
    partes = [f"{com} comentarios con la palabra clave", f"{dms} mensajes privados enviados"]
    if clics:
        partes.append(f"{clics} clics en el enlace")
    partes.append(f"{dl} descargas nuevas del instalador (incluye actualizaciones automáticas)" if dl is not None else "descargas: aún sin dos medidas para comparar")
    extra = ""
    if auto or conv:
        extra = f"\n  Acumulado en Zernio: automatización {json.dumps(auto, ensure_ascii=False)[:300]}; conversaciones {json.dumps(conv, ensure_ascii=False)[:300]}"
    return ("\n- EMBUDO HASTA LA DESCARGA, ÚLTIMOS 7 DÍAS: " + " → ".join(partes) + extra +
            "\n  Úsalo para saber qué semana y qué piezas llevan a descargar (no solo a ver). Si los comentarios suben pero las descargas no, "
            "falla la confianza o la instalación: más piezas que enseñen a instalar y que es gratis y seguro.")

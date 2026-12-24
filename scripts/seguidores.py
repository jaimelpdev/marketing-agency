"""Seguidores de la cuenta, día a día (vía Zernio). El dato de «follows» que da cada publicación sale casi siempre a 0,
así que lo que gana la cuenta se mide aquí. Se guarda en content/users/<id>/seguidores.json: {"dias": {"AAAA-MM-DD": n}}."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CUENTA = ("followers", "followerCount", "followersCount", "follower_count", "currentFollowers", "count", "value")


def _path(user):
    return ROOT / "content" / "users" / str(user.get("id", "")) / "seguidores.json"


def load(user):
    try:
        return json.loads(_path(user).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"dias": {}}


def _n(d):
    for k in CUENTA:
        v = d.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            return int(v)
    return None


def parse(r, acc_id):
    """De la respuesta de Zernio a {día: seguidores}. Acepta la serie por cuenta (diccionario) o una lista de filas."""
    if not isinstance(r, dict):
        return {}
    st = r.get("stats")
    filas = st.get(acc_id) if isinstance(st, dict) else st if isinstance(st, list) else None
    out = {}
    for f in filas or []:
        if not isinstance(f, dict) or str(f.get("accountId") or acc_id) != str(acc_id):
            continue
        dia, n = str(f.get("date") or f.get("day") or "")[:10], _n(f)
        if len(dia) == 10 and n:
            out[dia] = n
    return out


def update(user, api, log=print, now=None):
    now = now or datetime.now(timezone.utc)
    acc = next((a for a in user.get("social") or [] if a.get("platform") == "instagram"), None)
    if not acc:
        return None
    led = load(user)
    dias = led.setdefault("dias", {})
    nuevos = {}
    try:
        desde = (now - timedelta(days=35)).date().isoformat()
        r = api("POST", "/admin/zernio", {"method": "GET", "path": f"/accounts/follower-stats?accountIds={acc['id']}&fromDate={desde}"})
        nuevos = parse(r, acc["id"])
        if not nuevos:  # sin serie: al menos, los que hay hoy
            for a in (r or {}).get("accounts") or []:
                if isinstance(a, dict) and str(a.get("_id") or a.get("id") or a.get("accountId")) == str(acc["id"]) and _n(a):
                    nuevos[now.date().isoformat()] = _n(a)
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ No se pudieron leer los seguidores: {str(e)[:120]}")
    if not nuevos:
        return led
    dias.update(nuevos)
    led["dias"] = dict(sorted(dias.items())[-400:])
    led["actualizado"] = now.isoformat()
    _path(user).parent.mkdir(parents=True, exist_ok=True)
    _path(user).write_text(json.dumps(led, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"  👥 Seguidores: {list(led['dias'].values())[-1]} ({len(nuevos)} día(s) leídos)")
    return led


def ganados(user, dias=7, hasta=None):
    """(total, ganados netos en los últimos N días) o None si no hay datos para compararlo."""
    serie = {datetime.fromisoformat(k).date(): v for k, v in load(user).get("dias", {}).items()}
    if hasta:
        serie = {k: v for k, v in serie.items() if k <= hasta}
    if not serie:
        return None
    ult = max(serie)
    antes = [k for k in serie if k <= ult - timedelta(days=dias)]
    if not antes or (ult - max(antes)).days > dias + 2:
        return None
    return serie[ult], serie[ult] - serie[max(antes)]


def texto(user):
    a = ganados(user)
    if not a:
        return ""
    fin = max(datetime.fromisoformat(k).date() for k in load(user)["dias"])
    b = ganados(user, hasta=fin - timedelta(days=7))
    return (f"\n- SEGUIDORES REALES DE LA CUENTA: {a[0]} (netos en los últimos 7 días: {a[1]:+d}" + (f"; en los 7 anteriores: {b[1]:+d}" if b else "")
            + "). Los hitos de seguidores tienen que partir de esta cifra.")

"""YouTube Shorts gratis a través de bundle.social (plan Free: 20 publicaciones al mes).

En Zernio solo hay 2 cuentas gratis (Instagram + TikTok), así que YouTube va por bundle.social con la clave del secreto
BUNDLE_SOCIAL_KEY. Cada reel que se programa en Zernio se programa también aquí, a la misma hora, mientras quede cupo:
como mucho MAX_MES al mes, repartidos a lo largo del mes (no se gastan todos la primera semana) y uno al día.
La cuenta se lleva en content/users/<id>/youtube.json: {"meses": {"AAAA-MM": n}, "dias": {"AAAA-MM-DD": n}}."""
import calendar
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://api.bundle.social/api/v1"
MAX_MES = 18  # el plan gratis da 20: se dejan 2 de margen por si hay que rehacer alguno
_team = {}


def activo(user=None):
    """Hay clave y el dueño no lo ha pausado ("youtube": false en ajustes.json)."""
    if not os.environ.get("BUNDLE_SOCIAL_KEY"):
        return False
    if user and user.get("id"):
        try:
            aj = json.loads((ROOT / "content" / "users" / str(user["id"]) / "ajustes.json").read_text(encoding="utf-8"))
            if aj.get("youtube") is False:
                return False
        except Exception:  # noqa: BLE001
            pass
    return True


def _req(method, path, body=None):
    import requests
    r = requests.request(method, BASE + path, json=body, timeout=120,
                         headers={"x-api-key": os.environ["BUNDLE_SOCIAL_KEY"], "Content-Type": "application/json"})
    if r.status_code >= 300:
        raise RuntimeError(f"bundle.social {method} {path} → {r.status_code}: {r.text[:200]}")
    return r.json() if r.text else {}


def team_id():
    if "id" not in _team:
        r = _req("GET", "/team?offset=0&limit=50")
        items = r.get("items") or []
        con_yt = [t for t in items if any(str(a.get("type", "")).upper() == "YOUTUBE" for a in t.get("socialAccounts") or [])]
        t = (con_yt or items or [None])[0]
        if not t:
            raise RuntimeError("bundle.social no tiene ningún equipo")
        _team["id"] = t["id"]
        if not t.get("socialAccounts"):
            try:  # el listado puede no traer las cuentas: se pide el equipo entero
                t = {**t, **_req("GET", f"/team/{t['id']}")}
            except Exception:  # noqa: BLE001
                pass
        yt = next((a for a in t.get("socialAccounts") or [] if str(a.get("type", "")).upper() == "YOUTUBE"), None)
        _team["yt"] = (yt or {}).get("displayName") or (yt or {}).get("username") or (yt or {}).get("name") or ""
        _team["hay_yt"] = bool(yt)
    return _team["id"]


def publicar_estado(user, docs, log=print):
    """Deja en la web (docs/media/<id>/redes.json) que YouTube está vinculado gratis por bundle.social y el cupo del mes."""
    f = Path(docs) / "media" / str(user.get("id", "")) / "redes.json"
    if not activo(user):
        if f.exists():
            f.write_text("{}", encoding="utf-8")  # pausado: la web deja de mostrarlo como vinculado
        return
    from datetime import datetime
    try:
        team_id()
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ YouTube (bundle.social): {str(e)[:150]}")
        return
    uid = user.get("id", "")
    mes = datetime.now().strftime("%Y-%m")
    est = {"youtube": {"via": "bundle.social", "conectado": _team.get("hay_yt", False), "username": _team.get("yt", ""),
                       "este_mes": int(_cuenta(uid).get("meses", {}).get(mes, 0)), "max_mes": MAX_MES}}
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(est, ensure_ascii=False), encoding="utf-8")


def _cuenta_path(uid):
    return ROOT / "content" / "users" / str(uid) / "youtube.json"


def _cuenta(uid):
    try:
        return json.loads(_cuenta_path(uid).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"meses": {}, "dias": {}}


def hay_cupo(uid, when):
    c = _cuenta(uid)
    mes, dia = when.strftime("%Y-%m"), when.date().isoformat()
    n = int(c.get("meses", {}).get(mes, 0))
    if n >= MAX_MES or int(c.get("dias", {}).get(dia, 0)) >= 1:
        return False
    dias_mes = calendar.monthrange(when.year, when.month)[1]
    return n < MAX_MES * when.day / dias_mes + 1  # reparto a lo largo del mes


def _apuntar(uid, when, delta=1):
    c = _cuenta(uid)
    mes, dia = when.strftime("%Y-%m"), when.date().isoformat()
    c.setdefault("meses", {})[mes] = max(0, int(c["meses"].get(mes, 0)) + delta)
    c.setdefault("dias", {})[dia] = max(0, int(c["dias"].get(dia, 0)) + delta)
    c["dias"] = dict(sorted(c["dias"].items())[-120:])
    _cuenta_path(uid).parent.mkdir(parents=True, exist_ok=True)
    _cuenta_path(uid).write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")


def programar(user, item, video_url, titulo, descripcion, when, ia=True, log=print):
    """Programa el Short en YouTube a la hora `when`. Devuelve el id del post de bundle.social o None."""
    uid = user.get("id", "")
    if not activo(user) or not hay_cupo(uid, when):
        return None
    try:
        tid = team_id()
        up = _req("POST", "/upload/from-url", {"url": video_url, "teamId": tid})
        titulo = (titulo or "Consejo de simracing").strip()[:95]
        body = {"teamId": tid, "title": titulo, "postDate": when.isoformat(), "status": "SCHEDULED",
                "socialAccountTypes": ["YOUTUBE"],
                "data": {"YOUTUBE": {"type": "SHORT", "uploadIds": [up["id"]], "text": titulo,
                                     "description": (descripcion or "")[:4900], "privacy": "PUBLIC", "madeForKids": False,
                                     "containsSyntheticMedia": bool(ia), "defaultLanguage": "es", "defaultAudioLanguage": "es"}}}
        r = _req("POST", "/post/", body)
        pid = r.get("id") or (r.get("post") or {}).get("id")
        _apuntar(uid, when)
        item["ytBundleId"], item["ytUid"] = pid, uid
        log(f"    ▶ YouTube Shorts (bundle.social) programado: «{titulo[:60]}»")
        return pid
    except Exception as e:  # noqa: BLE001
        log(f"    ⚠ YouTube (bundle.social): {str(e)[:200]}")
        return None


def anular(user, item, log=print):
    pid = item.pop("ytBundleId", None)
    if not pid or not activo():
        return
    try:
        _req("DELETE", f"/post/{pid}")
        from datetime import datetime
        _apuntar(user.get("id") or item.get("ytUid", ""), datetime.fromisoformat(item["publishAt"]), -1)
    except Exception as e:  # noqa: BLE001
        if "404" not in str(e):
            log(f"  ⚠ No se pudo anular en YouTube (bundle.social): {str(e)[:120]}")

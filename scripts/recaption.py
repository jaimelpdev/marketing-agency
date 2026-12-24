"""Reescribe con las reglas actuales los pies de foto de lo que aún no se ha publicado: lo programado en el calendario
(y en Zernio, donde se actualiza el texto) y los vídeos de la bolsa. Uso: python scripts/recaption.py [id_usuario]"""
import glob
import json
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))
import bolsa  # noqa: E402
import brain  # noqa: E402
import daily  # noqa: E402
from common import api, summarize  # noqa: E402


def _norm(t):
    return re.sub(r"\W+", " ", str(t or "").lower()).strip()


def plan_pieces(udir):
    out = {}
    for f in sorted(glob.glob(str(udir / "plans" / "*.json"))):
        try:
            for p in json.loads(Path(f).read_text(encoding="utf-8")).get("piezas") or []:
                if p.get("tema"):
                    out[_norm(p["tema"])] = p
        except Exception:  # noqa: BLE001
            continue
    return out


def piece_for(it, plans, byid):
    """Lo que dice la publicación (guion o diapositivas), para que el pie resuma eso y nada más."""
    b = byid.get(it.get("bolsa") or it.get("id"))
    base = {"tipo": it.get("tipo"), "tema": it.get("tema", ""), "gancho": it.get("gancho", ""), "producto": it.get("producto")}
    if b and (b.get("veo") or {}).get("clips"):
        base.update({"beats": [{"t": c.get("t", "")} for c in b["veo"]["clips"] if c.get("t")],
                     "gancho": base["gancho"] or b.get("gancho", ""), "producto": base["producto"] or b.get("producto")})
        return base
    p = plans.get(_norm(it.get("tema")))
    if not p:  # sin el plan: el pie anterior resume lo que dice la pieza (sin hashtags, créditos ni la llamada a la acción)
        lines = [x.strip("→ ").strip() for x in str(it.get("caption") or "").split("\n")
                 if x.strip() and not x.startswith(("#", "🎵")) and not re.search(r"descárga|enlace de la bio|guarda", x, re.I)]
        lines = [x for x in lines if not (it.get("producto") and re.search(r"lapriq", x, re.I))]
        if len(lines) < 2:
            return None
        base["escenas"] = [{"titulo": "", "texto": x} for x in lines]
        return base
    for k in ("escenas", "beats"):
        v = p.get(k)
        if isinstance(v, str):
            try:
                import ast
                v = ast.literal_eval(v)
            except Exception:  # noqa: BLE001
                v = None
        if v:
            base[k] = v
    base["gancho"] = base["gancho"] or p.get("gancho", "")
    return base if (base.get("escenas") or base.get("beats")) else None


def nuevo_texto(old, piece):
    extra = "\n".join(line for line in str(old or "").split("\n") if line.startswith("🎵"))  # crédito de la música
    return "\n\n".join(x for x in (piece["caption"], piece.get("hashtags", ""), extra) if x).strip()[:2200]


def main():
    only = sys.argv[1] if len(sys.argv) > 1 else ""
    key = os.environ.get("GROQ_API_KEY", "")
    for user in api("GET", "/admin/users").get("users", []):
        if only and user["id"] != only:
            continue
        uid = user["id"]
        udir = daily.CONTENT / "users" / uid
        tz = ZoneInfo(((user.get("config") or {}).get("plan") or {}).get("zona_horaria", "Europe/Madrid"))
        now = datetime.now(tz)
        queue = daily.load_json(udir / "queue.json", [])
        bol = bolsa.load(uid) if (udir / "bolsa.json").exists() else []
        byid = {b["id"]: b for b in bol}
        plans = plan_pieces(udir)
        print(f"▶ {user.get('name')}: reescribiendo pies de foto")
        hechos = 0
        for it in queue:
            if it.get("tipo") == "historia" or it.get("confianza") or it.get("status") not in ("pending", "scheduled") or not it.get("caption"):
                continue
            if datetime.fromisoformat(it["publishAt"]) <= now + timedelta(minutes=40):
                continue
            piece = piece_for(it, plans, byid)
            if not piece:
                print(f"  · {it['publishAt'][:16]} «{it.get('tema', '')}»: no encuentro su contenido; se queda como está")
                continue
            if not brain.write_caption(piece, user, key, print):
                continue
            texto = nuevo_texto(it["caption"], piece)
            if it.get("status") == "scheduled" and it.get("zernioPostId"):
                try:
                    api("POST", "/admin/zernio", {"method": "PUT", "path": "/posts/" + it["zernioPostId"], "body": {"content": texto}})
                except Exception as e:  # noqa: BLE001
                    print(f"  ⚠ Zernio no dejó cambiar el texto ({str(e)[:120]}); se vuelve a programar")
                    try:
                        daily.zernio_cancel(it)
                        it["caption"] = texto
                        it["zernioPostId"] = daily.zernio_schedule(user, it, it, tz) or it.get("zernioPostId")
                    except Exception as e2:  # noqa: BLE001
                        print(f"  ✗ No se pudo reprogramar: {str(e2)[:150]}")
                        continue
            it["caption"] = texto
            if it.get("bolsa") in byid:
                byid[it["bolsa"]]["caption"] = texto
            hechos += 1
            print(f"  ✓ {it['publishAt'][:16]} {it.get('tipo')} «{it.get('tema', '')}»\n" + "\n".join("      " + x for x in texto.split("\n")))
        for b in bol:  # vídeos de la bolsa que aún no tienen fecha
            if b.get("tipo") == "historia" or b.get("status") not in ("pendiente", "lista") or not (b.get("veo") or {}).get("clips"):
                continue
            piece = piece_for({"id": b["id"], "tipo": b["tipo"], "tema": b.get("tema"), "gancho": b.get("gancho"), "producto": b.get("producto")}, plans, byid)
            if piece and brain.write_caption(piece, user, key, print):
                b["caption"] = nuevo_texto(b.get("caption"), piece)
                hechos += 1
        daily.save_json(udir / "queue.json", queue)
        if bol:
            bolsa.save(uid, bol)
        try:
            api("PUT", f"/admin/status/{uid}", {"queue": summarize(queue), **({"bolsa": bolsa.summary(uid)} if bol else {})})
        except Exception as e:  # noqa: BLE001
            print("  ⚠ No se pudo avisar a la app:", e)
        print(f"  {hechos} pies de foto reescritos")


if __name__ == "__main__":
    main()

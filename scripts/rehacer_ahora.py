"""Rehace ya piezas concretas del calendario (aunque la app no lo permita para huecos o vídeos de la bolsa):
anula lo programado, descarta su vídeo, deja el hueco y lo rellena con otro vídeo montado al momento
(Flow si hay clips, si no IA de Hugging Face + galería + Pexels). Uso: python scripts/rehacer_ahora.py ID [ID…]"""
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))
import bolsa  # noqa: E402
import daily  # noqa: E402
from common import api, summarize  # noqa: E402


def main(ids):
    for user in api("GET", "/admin/users").get("users", []):
        uid = user["id"]
        qp = daily.CONTENT / "users" / uid / "queue.json"
        queue = daily.load_json(qp, [])
        tz = ZoneInfo(((user.get("config") or {}).get("plan") or {}).get("zona_horaria") or "Europe/Madrid")
        now = datetime.now(tz)
        bol = bolsa.load(uid)
        byid = {b["id"]: b for b in bol}
        tipos = set()
        for it in queue:
            if it["id"] not in ids:
                continue
            tipos.add(it["tipo"])
            print(f"▶ Rehacer {it['publishAt'][:16]} {it['tipo']} «{it.get('tema', '')}» ({it['status']})")
            daily.zernio_cancel(it)
            b = byid.get(it.get("bolsa"))
            if b:
                b["status"], b["motivo"] = "descartada", "Rehecho a petición del dueño"
            for k in ("bolsa", "media", "cover", "zernioPostId", "caption", "hashtags", "tema", "gancho", "producto", "revisada"):
                it.pop(k, None)
            it.update({"status": "hueco", "tema": ""})
        # si no quedan guiones de historia, se recupera el mejor descartado solo por repetir tema
        if "historia" in tipos and not any(b["tipo"] == "historia" and b["status"] in ("pendiente", "lista") for b in bol):
            usados = {q.get("tema", "").lower() for q in queue}
            for b in bol:
                if b["tipo"] == "historia" and b["status"] == "descartada" and "repetido" in str(b.get("motivo", "")).lower() \
                        and not any(w in b.get("tema", "").lower() for w in ("neumáticos",)) and b.get("tema", "").lower() not in usados:
                    b["status"] = "pendiente"
                    b.pop("motivo", None)
                    print(f"  ↺ Guion de historia recuperado: «{b.get('tema')}»")
                    break
        bolsa.save(uid, bol)
        bolsa.carruseles_vacios(queue, now, print)
        # montar ya lo que haga falta para los huecos de las próximas 48 h
        for h in sorted([q for q in queue if q.get("status") == "hueco"], key=lambda q: q["publishAt"]):
            when = datetime.fromisoformat(h["publishAt"]).astimezone(tz)
            if not (now < when <= now + timedelta(hours=48)):
                continue
            if any(b["status"] == "lista" and b["tipo"] == h["tipo"] for b in bolsa.load(uid)):
                continue
            import brain
            cerca = {brain.familia(q.get("tema")) for q in queue if q is not h and q.get("tema")
                     and abs((datetime.fromisoformat(q["publishAt"]) - when).total_seconds()) < 2 * 86400}
            pend = [e for e in bolsa.summary(uid) if e.get("tipo") == h["tipo"] and e.get("status") == "pendiente" and not bolsa.en_marcha(user, e["id"])]
            pend.sort(key=lambda e: brain.familia(e.get("tema")) in cerca)  # primero temas distintos a lo de alrededor
            for e in pend:
                if bolsa.assemble_sin_pc(user, e["id"], print):
                    break
        bolsa.fill(user, queue, tz, print)
        daily.save_json(qp, queue)
        api("PUT", f"/admin/status/{uid}", {"queue": summarize(queue), "bolsa": bolsa.summary(uid)})
        for q in queue:
            if q["publishAt"] >= now.isoformat()[:10]:
                print(f"  {q['publishAt'][:16]} {q['tipo']:9} {q['status']:10} {q.get('tema', '')[:50]}")


if __name__ == "__main__":
    main(set(sys.argv[1:]))

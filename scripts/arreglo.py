"""Arreglos puntuales en lo ya programado en Zernio, pedidos en content/users/<id>/arreglo.json:
  [{"id": "<id de la cola>", "publishAt": "2026-12-20T13:00:00+01:00"},   → mover
   {"id": "<id de la cola>", "anular": true, "motivo": "…"}]               → anular
Se aplica, se apunta en queue.json y se borra el pedido."""
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import daily  # noqa: E402


def main():
    for f in sorted((daily.CONTENT / "users").glob("*/arreglo.json")):
        uid = f.parent.name
        qf = f.parent / "queue.json"
        queue = json.loads(qf.read_text(encoding="utf-8"))
        por_id = {x["id"]: x for x in queue}
        for a in json.loads(f.read_text(encoding="utf-8")):
            it = por_id.get(a.get("id"))
            if not it or not it.get("zernioPostId") or it.get("status") != "scheduled":
                daily.log(f"· {uid} {a.get('id')}: no está programada, nada que hacer")
                continue
            try:
                if a.get("anular"):
                    daily.zernio_cancel(it)
                    it["status"], it["motivo"] = "removed", a.get("motivo", "anulada a mano")
                    daily.log(f"✂ {it['id']} anulada ({it['motivo']})")
                elif a.get("publishAt"):
                    when = datetime.fromisoformat(a["publishAt"])
                    daily.api("POST", "/admin/zernio", {"method": "PUT", "path": "/posts/" + it["zernioPostId"],
                                                        "body": {"scheduledFor": when.isoformat()}})
                    it["publishAt"] = when.isoformat()
                    daily.log(f"🕒 {it['id']} → {when.isoformat()}")
            except Exception as e:  # noqa: BLE001
                daily.log(f"⚠ {a.get('id')}: {e}")
        qf.write_text(json.dumps(queue, ensure_ascii=False, indent=1), encoding="utf-8")
        f.unlink()


if __name__ == "__main__":
    main()

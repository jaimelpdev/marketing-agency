"""Pasa a la galería los clips de Veo que ya estaban en el servidor (los de los últimos 30 días)."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import bolsa  # noqa: E402
import daily  # noqa: E402
import galeria  # noqa: E402
from common import api  # noqa: E402


def main():
    for user in api("GET", "/admin/users").get("users", []):
        uid = user["id"]
        udir = daily.CONTENT / "users" / uid
        items = [(b["id"], b["veo"]["clips"]) for b in (bolsa.load(uid) if (udir / "bolsa.json").exists() else [])
                 if b.get("status") in ("lista", "usada") and (b.get("veo") or {}).get("clips")]
        items += [(q["id"], q["veo"]["clips"]) for q in daily.load_json(udir / "queue.json", [])
                  if (q.get("veo") or {}).get("clips") and q.get("status") in ("scheduled", "published", "pending")]
        print(f"▶ {user.get('name')}: {len(items)} vídeo(s) de Veo con clips")
        for iid, clips in items:
            with tempfile.TemporaryDirectory() as td:
                segs = []
                for k in range(len(clips)):
                    p = Path(td) / f"c{k}.mp4"
                    try:
                        daily.fetch_clip(uid, iid, k, p)
                    except Exception as e:  # noqa: BLE001
                        print(f"  · {iid} clip {k + 1}: ya no está en el servidor ({str(e)[:60]})")
                    segs.append({"clip": p})
                galeria.guardar(user, iid, clips, segs, print)
        galeria.revisar(uid, print)
        print(f"  Galería: {len(galeria.load(uid)['planos'])} planos")


if __name__ == "__main__":
    main()

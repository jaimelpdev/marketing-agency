"""Diagnóstico: estado en Zernio de los posts indicados (IDS="id1 id2"), con el error de cada red si lo hay."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import daily  # noqa: E402

for pid in os.environ.get("IDS", "").split():
    try:
        r = daily.api("POST", "/admin/zernio", {"method": "GET", "path": f"/posts/{pid}"})
        p = r.get("post") or r
        out = {"id": pid, "status": p.get("status"), "scheduledFor": p.get("scheduledFor"),
               "platforms": [{k: v for k, v in (x or {}).items() if k in ("platform", "status", "error", "errorMessage", "platformPostUrl", "publishedAt", "failureReason")}
                             for x in p.get("platforms") or []]}
        print(json.dumps(out, ensure_ascii=False, indent=1))
    except Exception as e:  # noqa: BLE001
        print(pid, "ERROR", str(e)[:300])

# lo que la app enseña en el calendario de cada cuenta (solo fechas y estados)
for u in daily.api("GET", "/admin/users").get("users", []):
    st = u.get("status") or {}
    q = sorted(st.get("queue") or [], key=lambda x: x.get("publishAt", ""))
    print("CALENDARIO", u.get("id"), "actualizado", st.get("updated") or st.get("at"), "piezas", len(q), "redes", [a.get("platform") for a in u.get("social") or []],
          "acceso a los vídeos", bool((st.get("memoria") or {}).get("visor")), "claves", sorted(st), "peticiones", sorted((u.get("requests") or {})))
    for x in q[-12:]:
        print("  ", x.get("publishAt", "")[:16], x.get("tipo"), x.get("status"))

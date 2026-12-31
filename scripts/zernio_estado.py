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

"""Vuelve a hacer las imágenes de un carrusel/post ya programado a partir de content/users/<id>/rehacer/<pieza>.json
({"item": id de la cola, "pieza": {...como en el plan...}}), las sustituye y lo vuelve a programar en Zernio
a la misma hora. Uso: python scripts/rerender.py <id_pieza>"""
import base64
import json
import os
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))
from playwright.sync_api import sync_playwright  # noqa: E402

import daily  # noqa: E402
from common import api, summarize  # noqa: E402


def main(pid):
    key = os.environ.get("GROQ_API_KEY", "")
    for user in api("GET", "/admin/users").get("users", []):
        uid = user["id"]
        spec_p = daily.CONTENT / "users" / uid / "rehacer" / f"{pid}.json"
        if not spec_p.exists():
            continue
        spec = json.loads(spec_p.read_text(encoding="utf-8"))
        qp = daily.CONTENT / "users" / uid / "queue.json"
        queue = daily.load_json(qp, [])
        it = next((q for q in queue if q["id"] == spec["item"]), None)
        if not it:
            print("No está en la cola:", spec["item"])
            return
        conf = user.get("config") or {}
        cfg = dict(conf.get("marca", {}))
        cfg["v"] = dict(conf.get("visual", {}))
        if cfg["v"].get("bgMode") in ("stock", "media"):
            cfg["v"]["bgMode"] = "ai"
        init = {"ma_cfg": json.dumps(cfg), "ma_groq_key": json.dumps(key), "ma_poll_token": json.dumps(os.environ.get("POLLINATIONS_TOKEN", "")),
                "ma_pexels_key": json.dumps(os.environ.get("PEXELS_API_KEY", ""))}
        init_js = "window.__AGENCIA_SERVER=true;try{localStorage.clear();" + "".join(
            f"localStorage.setItem({json.dumps(k)},{json.dumps(v)});" for k, v in init.items()) + "}catch(e){};window.__brandPhotos=[];window.__faceless=true;"
        daily.CUR.update({"user": user, "key": key})
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 480, "height": 900})
            page.expose_function("__genImage", lambda prompt, seed=0: daily.gen_image(prompt, seed, print))
            page.on("pageerror", lambda e: print("  Error en la página:", e))
            daily.install_routes(page)
            page.add_init_script(init_js)
            page.goto((daily.DOCS / "index.html").as_uri())
            page.wait_for_function("typeof S!=='undefined' && typeof buildScenes==='function'")
            page.evaluate("ensureFonts()")
            page.wait_for_timeout(1500)
            page.evaluate("()=>{ delete FONDOS.stock; delete FONDOS.mis; }")
            page.evaluate("p=>{S.today={videos:[p],estrategia:''};}", spec["pieza"])
            page.evaluate("prefetchAll()")
            page.wait_for_function("typeof pendingA==='undefined' || pendingA.size===0", timeout=1_200_000, polling=2000)
            page.wait_for_timeout(1000)
            page.evaluate(daily.RENDER_JS)
            info = page.evaluate("i=>__agRender.info(i)", 0)
            folder = daily.DOCS / Path(it["media"][0]).parent
            for f in folder.glob("*.jpg"):
                f.unlink()
            media = []
            for k in range(int(info["slides"])):
                url = page.evaluate("a=>__agRender.slide(a[0],a[1])", [0, k])
                path = folder / f"{k + 1:02d}.jpg"
                path.write_bytes(base64.b64decode(url.split(",", 1)[1]))
                media.append(str(path.relative_to(daily.DOCS)))
            browser.close()
        it["media"] = media
        tz = ZoneInfo(((conf.get("plan") or {}).get("zona_horaria")) or "Europe/Madrid")
        if it.get("status") == "scheduled" and it.get("zernioPostId"):
            daily.zernio_cancel(it)
            nid = daily.zernio_schedule(user, it, it, tz)
            if nid:
                it["zernioPostId"] = nid
                print("  ✓ Reprogramado en Zernio a la misma hora:", it["publishAt"])
        daily.save_json(qp, queue)
        spec_p.unlink()
        api("PUT", f"/admin/status/{uid}", {"queue": summarize(queue)})
        print(f"  ✓ {len(media)} imágenes nuevas")


if __name__ == "__main__":
    main(sys.argv[1])

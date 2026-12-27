"""Revisión de las imágenes de carruseles y posts antes de publicarse (lo hacía la tarea de Flow en el PC; ahora en la nube).

Gemini mira todas las diapositivas de cada pieza que sale en los próximos 2 días y comprueba que las fotos tengan que ver
con el simracing y con su texto, que vayan en el estilo de la cuenta (dibujo 3D si es «animado»), sin personas reales,
coches reales por dentro, texto deformado ni la misma foto repetida. Si una pieza falla, se rehace sola (una vez);
si vuelve a fallar, se queda como está y se apunta el motivo. Imprime los ids a rehacer (los recoge el workflow)."""
import base64
import io
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

sys.path.insert(0, str(Path(__file__).parent))
import daily  # noqa: E402
import predictor  # noqa: E402
import voz  # noqa: E402


def _jpg(p, ancho=360):
    from PIL import Image
    im = Image.open(p).convert("RGB")
    im.thumbnail((ancho, ancho * 2))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=70)
    return base64.b64encode(b.getvalue()).decode()


def revisar(item, animado):
    fotos = [daily.DOCS / m for m in item.get("media", []) if str(m).lower().endswith((".jpg", ".jpeg", ".png"))]
    fotos = [f for f in fotos if f.exists()]
    if not fotos:
        return None
    estilo = ("Las imágenes deben ir en dibujo 3D estilizado (como una película de animación): una foto realista de una persona "
              "o una cara fotorrealista es un fallo. " if animado else "")
    prompt = (f"Son las {len(fotos)} diapositivas (en orden) de un {item['tipo']} de Instagram de una cuenta española de simracing "
              f"sobre «{item.get('tema', '')}». Revisa cada una con criterio exigente pero justo:\n"
              "- la imagen tiene que ver con el simracing y con el texto de su diapositiva (simulador, volante, pedales, monitor, "
              "telemetría, circuito, la app);\n- no salen personas o lugares sin relación, ni coches reales por dentro;\n"
              f"- el texto se lee bien y no está deformado;\n- no se repite la misma foto en varias diapositivas (salvo portada y cierre).\n{estilo}\n"
              'Responde SOLO con JSON: {"ok": true|false, "fallos": [{"n": número de diapositiva (1 = primera), "motivo": "una frase"}]}. '
              "Marca como fallo solo lo que de verdad se notaría al publicarlo.")
    partes = [{"text": prompt}] + [{"inlineData": {"mimeType": "image/jpeg", "data": _jpg(f)}} for f in fotos]
    for model in predictor._modelos()[:4]:
        r = requests.post(f"{voz.API}/models/{model}:generateContent", timeout=180,
                          headers={"x-goog-api-key": voz._key(), "content-type": "application/json"},
                          json={"contents": [{"parts": partes}], "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"}})
        if r.status_code != 200:
            continue
        try:
            txt = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
            return json.loads(re.search(r"\{.*\}", txt, re.S).group(0))
        except Exception:  # noqa: BLE001
            continue
    return None


def main():
    rehacer = []
    for qf in sorted((daily.CONTENT / "users").glob("*/queue.json")):
        ud = qf.parent
        ajustes = daily.load_json(ud / "ajustes.json", {})
        tz = ZoneInfo("Europe/Madrid")
        now = datetime.now(tz)
        queue = json.loads(qf.read_text(encoding="utf-8"))
        hechos_f = ud / "revision_imagenes.json"  # huecos ya rehechos una vez (la pieza nueva tiene otro id)
        hechos = daily.load_json(hechos_f, {})
        cambio = False
        for it in queue:
            if it.get("tipo") not in ("carrusel", "post") or it.get("status") not in ("scheduled", "pending") or it.get("img_ok"):
                continue
            try:
                when = datetime.fromisoformat(it["publishAt"])
            except (KeyError, ValueError):
                continue
            if not (now + timedelta(hours=2) < when <= now + timedelta(hours=60)):
                continue
            res = revisar(it, ajustes.get("estilo_visual") == "animado")
            if res is None:
                daily.log(f"· {it['id']}: no se pudo revisar (Gemini no respondió)")
                continue
            fallos = res.get("fallos") or []
            if res.get("ok") or not fallos:
                it["img_ok"] = True
                daily.log(f"✓ {it['id']} «{it.get('tema', '')}»: imágenes bien")
            elif not it.get("img_rehecha") and it["publishAt"] not in hechos:
                it["img_rehecha"] = [f"{f.get('n')}: {f.get('motivo')}" for f in fallos][:6]
                rehacer.append(it["id"])
                hechos[it["publishAt"]] = it["id"]
                daily.log(f"↺ {it['id']} «{it.get('tema', '')}»: se rehace — " + "; ".join(it["img_rehecha"])[:300])
            else:
                it["img_ok"] = "con avisos"
                it["img_avisos"] = [f"{f.get('n')}: {f.get('motivo')}" for f in fallos][:6]
                daily.log(f"⚠ {it['id']} «{it.get('tema', '')}»: ya se rehízo una vez; se deja — " + "; ".join(it["img_avisos"])[:300])
            cambio = True
        if cambio:
            qf.write_text(json.dumps(queue, ensure_ascii=False, indent=1), encoding="utf-8")
            hechos_f.write_text(json.dumps(hechos, ensure_ascii=False, indent=1), encoding="utf-8")
    Path("rehacer.txt").write_text(" ".join(rehacer), encoding="utf-8")


if __name__ == "__main__":
    main()

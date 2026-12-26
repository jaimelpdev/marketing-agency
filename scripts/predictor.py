"""Predictor de viralidad propio y gratis (idea del Virality Predictor de Higgsfield, pero automático y con los datos
de la propia cuenta): Gemini ve los primeros 15 s de cada reel ya montado y le pone nota al gancho, a la retención y
al potencial viral. Se calibra con lo que de verdad ha funcionado en la cuenta (visualizaciones de cada gancho).
La bolsa usa la nota para publicar primero el mejor vídeo, no el más antiguo. Si algo falla, no bloquea nada."""
import base64
import json
import re
import subprocess
import tempfile
from pathlib import Path

import requests

import voz

API = voz.API
VERSION = 1


def _modelos():
    r = requests.get(f"{API}/models", params={"pageSize": 200}, headers={"x-goog-api-key": voz._key()}, timeout=30)
    ids = [m["name"].split("/")[-1] for m in r.json().get("models", [])
           if "flash" in m["name"] and "generateContent" in m.get("supportedGenerationMethods", ["generateContent"])
           and not any(b in m["name"] for b in ("tts", "image", "live", "audio", "embedding"))]
    ids.sort(key=lambda m: ("lite" in m, "preview" in m, m))
    return ids


def _historial(user):
    """Los ganchos reales de la cuenta con sus visualizaciones: así la nota no es genérica."""
    try:
        import daily
        ud = daily.CONTENT / "users" / user["id"]
        r = daily.load_json(ud / "rendimiento.json", {}).get("posts", {})
        cola = {q["id"]: q for q in daily.load_json(ud / "queue.json", [])}
        filas = []
        for k, v in r.items():
            m = v.get("m") or {}
            vistas = m.get("views") or m.get("plays") or m.get("reach")
            q = cola.get(k) or next((x for x in cola.values() if x.get("zernioPostId") == k), {})
            g = q.get("gancho") or v.get("tema")
            if v.get("formula"):
                g = f"{g} (fórmula: {v['formula']})"
            if v.get("tipo") == "reel" and vistas and g:
                filas.append((int(vistas), str(g)[:110]))
        filas.sort(reverse=True)
        if len(filas) < 4:
            return ""
        sel = filas[:4] + filas[-4:]
        return "\n".join(f"- {n} visualizaciones: «{g}»" for n, g in sel)
    except Exception:  # noqa: BLE001
        return ""


def puntuar(user, video, tema="", log=print):
    """{"viral", "gancho", "retencion", "motivo", "mejora"} (0–100) o None si no se pudo."""
    video = Path(video)
    if not video.exists():
        return None
    with tempfile.TemporaryDirectory() as td:
        clip = Path(td) / "p.mp4"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-t", "15", "-i", str(video), "-vf", "scale=-2:640", "-r", "15",
                        "-c:v", "libx264", "-crf", "32", "-preset", "veryfast", "-c:a", "aac", "-b:a", "48k", "-ac", "1", str(clip)], check=True)
        data = base64.b64encode(clip.read_bytes()).decode()
    hist = _historial(user)
    prompt = (
        "Eres un analista de Instagram Reels muy exigente. Mira estos primeros 15 segundos de un reel de una cuenta "
        f"española de simracing (tema: {tema or 'consejo de pilotaje'}). Predice cómo funcionará con gente que NO sigue la cuenta.\n"
        "Puntúa de 0 a 100, sin regalar nota (70+ solo si de verdad engancha):\n"
        "- gancho: ¿los 2 primeros segundos (imagen + voz + texto) hacen que alguien deje de deslizar?\n"
        "- retencion: ¿el ritmo, los cambios de plano y la promesa hacen que siga mirando hasta el final?\n"
        "- viral: potencial global de alcance, guardados y compartidos.\n"
        + (f"\nCalibra con lo que de verdad ha pasado en esta cuenta (ganchos con más y con menos visualizaciones):\n{hist}\n" if hist else "")
        + '\nResponde SOLO con JSON: {"gancho": n, "retencion": n, "viral": n, "motivo": "una frase", "mejora": "una frase concreta"}'
    )
    try:
        for model in _modelos()[:3]:
            r = requests.post(f"{API}/models/{model}:generateContent", timeout=180,
                              headers={"x-goog-api-key": voz._key(), "content-type": "application/json"},
                              json={"contents": [{"parts": [{"text": prompt}, {"inlineData": {"mimeType": "video/mp4", "data": data}}]}],
                                    "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"}})
            if r.status_code != 200:
                continue
            txt = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
            j = json.loads(re.search(r"\{.*\}", txt, re.S).group(0))
            res = {k: max(0, min(100, int(float(j.get(k, 0))))) for k in ("gancho", "retencion", "viral")}
            res.update({"motivo": str(j.get("motivo", ""))[:200], "mejora": str(j.get("mejora", ""))[:200], "v": VERSION, "modelo": model})
            return res
        log("    (predictor: ningún modelo de Gemini respondió)")
    except Exception as e:  # noqa: BLE001
        log(f"    (predictor: {str(e)[:100]})")
    return None


def nota(b):
    """Nota para ordenar: la del predictor si la hay; si no, la del guion (0–10) pasada a 0–100."""
    p = b.get("prediccion") or {}
    if p.get("viral") is not None:
        return 0.5 * p["viral"] + 0.35 * p.get("gancho", 0) + 0.15 * p.get("retencion", 0)
    return float(b.get("nota") or 6) * 10


def puntuar_bolsa(user, bolsa, log=print, maximo=3):
    """Pone nota a los vídeos montados que aún no la tienen (pocos por vuelta, para no gastar el cupo gratis)."""
    import daily
    hechos = 0
    for b in bolsa:
        if hechos >= maximo:
            break
        if b.get("status") != "lista" or b.get("tipo") != "reel" or (b.get("prediccion") or {}).get("v") == VERSION:
            continue
        v = daily.DOCS / "media" / user["id"] / "bolsa" / b["id"] / "video.mp4"
        p = puntuar(user, v, b.get("tema", ""), log)
        hechos += 1
        if p:
            b["prediccion"] = p
            log(f"    🔮 «{b.get('tema', '')}»: viral {p['viral']} · gancho {p['gancho']} · retención {p['retencion']} — {p['mejora']}")
    return hechos


def calibrar(uid, n=8, log=print):
    """Puntúa reels ya publicados y los compara con sus visualizaciones reales (para ver si el predictor acierta)."""
    import daily
    ud = daily.CONTENT / "users" / uid
    r = daily.load_json(ud / "rendimiento.json", {}).get("posts", {})
    filas = sorted([v for v in r.values() if v.get("tipo") == "reel" and (v.get("m") or {}).get("views") and v.get("media")],
                   key=lambda v: v["fecha"], reverse=True)[:n]
    res = []
    for v in filas:
        p = puntuar({"id": uid}, daily.DOCS / v["media"][0], v.get("tema", ""), log)
        if p:
            res.append((v["m"]["views"], nota({"prediccion": p}), v.get("tema", "")))
            log(f"  {v['m']['views']:>6} visualizaciones · nota {nota({'prediccion': p}):.0f} · {v.get('tema', '')[:60]}")
    if len(res) >= 4:
        import statistics
        xs, ys = [x[1] for x in res], [x[0] for x in res]
        rx = {v: i for i, v in enumerate(sorted(xs))}
        ry = {v: i for i, v in enumerate(sorted(ys))}
        try:
            log(f"  Correlación (orden) nota↔visualizaciones: {statistics.correlation([rx[x] for x in xs], [ry[y] for y in ys]):.2f}")
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    import sys
    calibrar(sys.argv[1] if len(sys.argv) > 1 else "u_4163e9db06d1", int(sys.argv[2]) if len(sys.argv) > 2 else 8)


def revisar_voz(user, bolsa, log=print, maximo=4):
    """Escucha los vídeos ya montados antes de ponerlos en el calendario: si la voz dice algo que no está en el guion
    (Gemini a veces lee las instrucciones en voz alta o se inventa una frase), el vídeo se vuelve a montar."""
    import daily
    import voz
    import transcribir
    hechos = cambio = 0
    for b in bolsa:
        if hechos >= maximo:
            break
        if b.get("status") != "lista" or b.get("voz_ok") or b.get("tipo") not in ("reel", "historia"):
            continue
        guion = " ".join([str(c.get("t", "")) for c in (b.get("veo") or {}).get("clips", [])] + [str(((b.get("veo") or {}).get("captura") or {}).get("t", ""))])
        v = daily.DOCS / "media" / user["id"] / "bolsa" / b["id"] / "video.mp4"
        if not guion.strip() or not v.exists():
            continue
        hechos += 1
        oido = transcribir.transcribir(v)
        if oido.startswith("(sin"):
            log(f"    (no se pudo escuchar «{b.get('tema', '')}»; se queda esperando)")
            continue
        oido = re.sub(r"\d{1,2}:\d{2}(?:\s*-\s*\d{1,2}:\d{2})?", " ", oido)  # tiempos que a veces añade
        raro = re.findall(r"\[([^\]]{1,80})\]", oido)  # sílabas o palabras sin sentido que ha oído
        oido = re.sub(r"\[[^\]]*\]", " ", oido)
        if raro:
            log(f"    👂 «{b.get('tema', '')}»: se oye algo raro ({'; '.join(raro)[:90]}); se vuelve a montar")
            b["status"] = "pendiente"
            for k in ("listo", "media", "fuente", "prediccion"):
                b.pop(k, None)
            cambio += 1
            continue
        esperado, lista = voz._norm(guion), voz._norm(oido)
        ok = sum(1 for w in esperado if w in set(lista)) / max(1, len(esperado))
        sobran = [w for w in lista if w not in set(esperado)]
        delante = next((k for k, w in enumerate(lista) if w in set(esperado[:3])), len(lista))
        if ok >= 0.75 and len(sobran) <= max(4, 0.15 * len(esperado)) and delante == 0:
            b["voz_ok"] = True
            continue
        log(f"    👂 «{b.get('tema', '')}»: la voz no dice el guion ({ok:.0%}, {len(sobran)} palabras de más: «{oido[:90]}»); se vuelve a montar")
        b["status"] = "pendiente"
        for k in ("listo", "media", "fuente", "prediccion"):
            b.pop(k, None)
        cambio += 1
    return hechos

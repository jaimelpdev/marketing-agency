"""Reels publicitarios de la app, 1 o 2 por semana, con acabado de anuncio.

- El banco (guiones, escenas, pantallas y clips reales de la app) va CIFRADO en content/users/<id>/anuncios.sellado: el
  repositorio es público y nadie debe poder descargárselo (sellado.py). Se abre en una carpeta temporal del servidor.
- Cada anuncio dice qué funciones nombra («usa») y solo sale si app.json las da por comprobadas en la web.
- Antes de nada se vigila la app (app_vigila): si ha salido una versión nueva, se hace solo su anuncio, con los títulos
  y las imágenes de la página de novedades (nada inventado), y pasa el primero.
- El vídeo se monta el día que toca, se escucha para comprobar que la voz dice el guion y va directo a las redes: ni el
  vídeo ni su portada se guardan en el repositorio ni en la web de la agencia. Queda su huella (sha256) con la fecha.
El estado (cuándo salió cada uno) va en anuncios_estado.json."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))
import app_vigila  # noqa: E402
import daily  # noqa: E402
import sellado  # noqa: E402

ESTUDIO = Path(__file__).resolve().parent.parent / "estudio"
VIVAS = ("pending", "scheduled", "published", "prueba")
NOTA = "Hay funciones de pago · Windows 10 y 11"


def _ud(uid):
    return daily.CONTENT / "users" / uid


def _partir(t, largo=17):
    """Un título en líneas cortas, para que salga grande."""
    out = [""]
    for w in t.split():
        if out[-1] and len(out[-1]) + 1 + len(w) > largo:
            out.append(w)
        else:
            out[-1] = (out[-1] + " " + w).strip()
    return out


def de_version(app):
    """El anuncio de la última versión, hecho solo con lo que dice su página de novedades. None si solo trae arreglos."""
    if not app.get("novedades"):
        return None
    n = app["novedades"][0]
    ps = [p for p in n["piezas"] if not re.match(r"(arreglo|y más|noticia|marca|beta)", p.get("tema", ""), re.I) and len(p["titulo"]) <= 48]
    ps = sorted(ps, key=lambda p: not p.get("imagen"))[:3]
    if len(ps) < 2:
        return None
    clips = ["chase", "tv", "cockpit"]
    esc = [{"tipo": "golpes", "dura": 2.8, "frases": ["LAPRIQ", n["version"], "ya está aquí."], "invierte": True}]
    for i, p in enumerate(ps):
        tit = _partir(p["titulo"].rstrip("."))
        if p.get("imagen"):
            esc.append({"tipo": "tarjeta", "dura": 3.6, "imagen": p["imagen"], "etiqueta": p["tema"].upper()[:28], "titulo": tit, "lado": 1 if i % 2 else -1})
        else:
            esc.append({"tipo": "cine", "dura": 3.4, "clip": clips[i % 3], "pos": "arriba", "y": 0.175, "titulo": tit})
    esc.append({"tipo": "cierre", "dura": 4.4, "frase": "Se actualiza sola"})
    pie = [f"LAPRIQ {n['version']} ya está aquí 🏁", "", *[f"→ {p['titulo']}." for p in ps], "", n["resumen"], "",
           "Si ya la tienes, la app te avisa de la actualización. Si no, comenta LAPRIQ y te paso el enlace, o entra desde el perfil. ¿Qué probarías primero?"]
    return {"id": "version-" + n["version"].replace(".", "-"), "tema": f"LAPRIQ {n['version']}", "gancho": f"LAPRIQ {n['version']} ya está aquí", "usa": [],
            "musica": "epica", "version": n["version"], "escenas": esc, "caption": "\n".join(pie),
            "lineas": [f"LAPRIQ {n['version']} ya está aquí.", *[p["titulo"].rstrip(".") + "." for p in ps], "Empieza gratis. Comenta LAPRIQ y te paso el enlace."]}


def sirve(p, app):
    """Un anuncio solo vale si todo lo que nombra sigue comprobado en la web de la app."""
    ok = {f["id"] for f in app_vigila.vigentes(app)}
    return [u for u in p.get("usa", []) if u not in ok]


def dibujar(p, out, priv, log=print, tomas=8):
    """Dibuja el anuncio sin voz (con sus efectos de sonido). Tarda unos minutos: no necesita tarjeta gráfica."""
    import estudio
    if not estudio._npm(log):
        raise RuntimeError("no se pudo preparar el estudio")
    mat = ESTUDIO / "material"
    shutil.rmtree(mat, ignore_errors=True)
    shutil.rmtree(ESTUDIO / "_cache" / "v", ignore_errors=True)
    shutil.copytree(Path(priv) / "material", mat)
    shutil.copy(Path(priv) / "anuncio.js", ESTUDIO / "anuncio.js")
    pagina = ESTUDIO / "index.html"
    original = pagina.read_text(encoding="utf-8")
    pagina.write_text(original.replace('src="escenas.js"></script>', 'src="escenas.js"></script><script src="anuncio.js"></script>'), encoding="utf-8")
    escenas = json.loads(json.dumps(p["escenas"]))
    for i, e in enumerate(escenas):
        if e.get("imagen"):  # imagen de la página de novedades
            import requests
            r = requests.get(e.pop("imagen"), timeout=60)
            r.raise_for_status()
            (mat / f"novedad{i}.jpg").write_bytes(r.content)
            e["foto"] = f"novedad{i}"
        if e["tipo"] == "cierre":
            e.setdefault("nota", NOTA)
    usadas = {e.get("foto") for e in escenas} | {e.get("clip") for e in escenas} | {"logo", "Saira"}
    for f in mat.iterdir():  # solo lo que sale en este anuncio: carga antes
        if f.stem not in usadas:
            f.unlink()
    guion = {"formato": "vertical", "fps": 30, "marca": "LAPRIQ", "fuente": "Saira.woff2", "fondo": "#0b0e13", "negro": "#F4F5F7",
             "acento": "#e10600", "colores": ["#e10600"] * 4, "escenas": escenas}
    (ESTUDIO / "guion.js").write_text("window.GUION=" + json.dumps(guion, ensure_ascii=False) + ";\n", encoding="utf-8")
    env = {**os.environ, "FONDO_OSCURO": "1", "SIN_GPU": "1"}
    if os.environ.get("CHROME_PATH") and not env.get("CHROME"):
        env["CHROME"] = os.environ["CHROME_PATH"]
    tmp = ESTUDIO / "_cache" / "anuncio.mp4"
    tmp.unlink(missing_ok=True)
    (ESTUDIO / "_cache" / "mezcla.wav").unlink(missing_ok=True)
    try:
        for paso in (["node", "prepara.cjs"], ["node", "sonido.cjs"], ["node", "exporta.cjs", str(tmp), str(tomas), str(min(4, os.cpu_count() or 2))]):
            r = subprocess.run(paso, cwd=ESTUDIO, env=env, capture_output=True, text=True, timeout=5400)
            if r.returncode:
                raise RuntimeError(f"{paso[1]}: {(r.stderr or r.stdout)[-300:]}")
    finally:
        pagina.write_text(original, encoding="utf-8")
        (ESTUDIO / "anuncio.js").unlink(missing_ok=True)
        shutil.rmtree(mat, ignore_errors=True)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(tmp), "-c:v", "libx264", "-preset", "slow", "-crf", "19", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)], check=True)
    tmp.unlink(missing_ok=True)


class SinOido(Exception):
    """No se ha podido escuchar el vídeo (cuota del día): probar con otro anuncio no serviría de nada."""


def _dur(f):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)],
                                capture_output=True, text=True).stdout.strip() or 0)


def sonorizar(p, base, out, conf, log=print):
    """Voz (cada frase al empezar su escena) + música que baja cuando habla + los efectos del vídeo. Devuelve si la voz dice el guion."""
    import transcribir
    import voz
    total, t, tiempos = _dur(base), 0.0, []
    for e in p["escenas"]:
        tiempos.append((t, t + e["dura"]))
        t += e["dura"]
    with tempfile.TemporaryDirectory() as td:
        res = voz.lines(p["lineas"], conf.get("voz", "hombre"), conf.get("ritmo", "energico"), td, log)
        entradas, filtros, et = ["-i", str(base)], [], []
        for k, (r, (a, b)) in enumerate(zip(res, tiempos)):
            d, hueco = _dur(r[0]), b - a - 0.3
            tempo = min(1.18, max(1.0, d / hueco))
            if d / tempo > hueco + 0.45:
                log(f"    ⚠ La frase {k + 1} no cabe en su escena ({d:.1f} s para {hueco:.1f} s)")
                return False
            entradas += ["-i", str(r[0])]
            ms = int((a + 0.18) * 1000)
            filtros.append(f"[{k + 1}:a]aresample=48000,aformat=channel_layouts=stereo,{daily.VOICE_FX},atempo={tempo:.3f},adelay={ms}:all=1[v{k}]")
            et.append(f"[v{k}]")
        n = len(et)
        musica = None
        try:
            musica, _ = daily.pick_music(p.get("musica", "epica"), td, free_only=True)
        except Exception as e:  # noqa: BLE001
            log(f"    ⚠ Sin música: {str(e)[:80]}")
        entradas += ["-stream_loop", "-1", "-i", str(musica)] if musica else ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        norm = "loudnorm=I=-17:TP=-2:LRA=9,aresample=48000," if musica else ""
        mezcla = ";".join(filtros) + (
            f";{''.join(et)}amix=inputs={n}:normalize=0:duration=longest,volume=1.25,asplit=2[voz][sc];"
            f"[{n + 1}:a]aresample=48000,aformat=channel_layouts=stereo,{norm}volume=0.55,afade=t=in:d=0.25,afade=t=out:st={max(0, total - 1.4):.2f}:d=1.4[mu];"
            f"[mu][sc]sidechaincompress=threshold=0.03:ratio=6:attack=12:release=320[mud];"
            f"[0:a]aresample=48000,aformat=channel_layouts=stereo,volume=0.7[fx];"
            f"[voz][mud][fx]amix=inputs=3:normalize=0:duration=longest,apad,atrim=0:{total:.3f},loudnorm=I=-14:TP=-1.2:LRA=9,aresample=48000[a]")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *entradas, "-filter_complex", mezcla, "-map", "0:v", "-map", "[a]", "-c:v", "copy",
                        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-t", f"{total:.3f}", str(out)], check=True)
    oido = transcribir.transcribir(out)
    if oido.startswith("(sin"):
        raise SinOido("no se ha podido escuchar el anuncio: se repite mañana")
    raro = re.findall(r"\[([^\]]{1,80})\]", oido)
    dicho = voz._norm(re.sub(r"\[[^\]]*\]|\d{1,2}:\d{2}", " ", oido))
    guion = voz._norm(" ".join(p["lineas"]))
    ok = sum(w in set(dicho) for w in guion) / max(1, len(guion))
    sobran = [w for w in dicho if w not in set(guion)]
    log(f"    👂 Voz comprobada: {ok:.0%} del guion, {len(sobran)} palabras de más")
    palabras_raras = [r for r in raro if not re.search(r"m[uú]sica|sonido|ruido|efecto|silencio|golpe", r, re.I)]
    return ok >= 0.75 and len(sobran) <= max(4, 0.15 * len(guion)) and not palabras_raras


def montar(p, conf, priv, log=print, uid=None):
    """Devuelve (vídeo, portada) en la carpeta temporal, o None si la voz no ha salido bien."""
    d = Path(priv) / "montado" / p["id"]
    d.mkdir(parents=True, exist_ok=True)
    out, cover = d / "video.mp4", d / "cover.jpg"
    hecho = _ud(uid) / f"montado-{p['id']}.sellado" if uid else None
    if hecho and hecho.exists():  # ya montado, escuchado y revisado: sale tal cual
        sellado.abrir_en(hecho, d)
        log(f"  🎬 Anuncio «{p['id']}»: ya estaba montado y revisado")
        return out, cover
    base = Path(priv) / "base" / f"{p['id']}.mp4"
    log(f"  🎬 Montando el anuncio «{p['id']}»")
    if not base.exists():
        dibujar(p, base, priv, log)
    e = p["escenas"]  # la portada lleva un título entero: si abre con palabras sueltas, se usa la escena siguiente
    portada = e[0]["dura"] + e[1]["dura"] * 0.5 if e[0]["tipo"] == "golpes" else e[0]["dura"] * 0.62
    for intento in range(2):
        if sonorizar(p, base, out, conf, log):
            break
    else:
        return None
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{portada:.2f}", "-i", str(base), "-frames:v", "1", "-q:v", "2", str(cover)], check=True)
    return out, cover


def hueco(queue, desde, ahora, hora, tz):
    """(elemento de la cola o None, fecha) del primer sitio libre: un hueco de reel, o un día sin nada en el feed."""
    f = lambda q: datetime.fromisoformat(q["publishAt"]).astimezone(tz)  # noqa: E731
    ini = max(desde, ahora + timedelta(hours=6))
    opciones = [(f(q), q) for q in queue if q.get("tipo") == "reel" and q.get("status") == "hueco" and f(q) >= ini]
    ocupados = {f(q).date() for q in queue if q.get("tipo") in ("reel", "carrusel", "post") and q.get("status") in (*VIVAS, "hueco", "esperando_veo")}
    h, m = (int(x) for x in hora.split(":"))
    for k in range(0, 8):
        c = (ini + timedelta(days=k)).replace(hour=h, minute=m, second=0, microsecond=0)
        if c >= ini and c.date() not in ocupados:
            opciones.append((c, None))
            break
    if not opciones:
        return None, None
    cuando, q = min(opciones, key=lambda x: x[0])
    return q, cuando


def banco(uid, priv):
    sellado.abrir_en(_ud(uid) / "anuncios.sellado", priv)
    return json.loads((Path(priv) / "anuncios.json").read_text(encoding="utf-8"))


def trabajar(user, log=print):
    uid = user["id"]
    app_vigila.revisar(uid, log)
    app = app_vigila.load(uid)
    ef = _ud(uid) / "anuncios_estado.json"
    est = daily.load_json(ef, {})
    usados, tz = est.setdefault("usados", {}), ZoneInfo(((user.get("config") or {}).get("plan") or {}).get("zona_horaria", "Europe/Madrid"))
    ahora = datetime.now(tz)
    if est.get("version_vista") and est["version_vista"] != app.get("version"):  # una versión que no estaba en el estudio: su anuncio va el primero
        nueva = de_version(app)
        if nueva:
            est["novedad"] = nueva
            log(f"  🆕 Toca anunciar la versión {nueva['version']}, con las novedades de la web")
    est["version_vista"] = app.get("version") or est.get("version_vista")
    daily.save_json(ef, est)
    novedad = est.get("novedad") if (est.get("novedad") or {}).get("id") not in usados else None

    qf = _ud(uid) / "queue.json"
    queue = daily.load_json(qf, [])
    fechas = [datetime.fromisoformat(q["publishAt"]).astimezone(tz) for q in queue if q.get("anuncio") and q.get("status") in VIVAS]
    if any(f > ahora for f in fechas):
        log("  Ya hay un anuncio programado")
        return
    with tempfile.TemporaryDirectory() as priv:
        conf = banco(uid, priv)
        if conf.get("activo") is False:
            return
        desde = max(fechas) + timedelta(days=2 if novedad else conf.get("cada_dias", 4)) - timedelta(hours=1) if fechas else ahora
        q, cuando = hueco(queue, desde, ahora, conf.get("hora", "14:00"), tz)
        if not cuando or cuando > ahora + timedelta(days=4):
            log("  Aún no toca anuncio")
            return
        lista = ([novedad] if novedad else []) + sorted(
            [p for p in conf["piezas"] if p["id"] not in usados or ahora - datetime.fromisoformat(usados[p["id"]]) > timedelta(days=conf.get("repetir_dias", 45))],
            key=lambda p: usados.get(p["id"], ""))
        for p in lista:
            mal = sirve(p, app)
            if mal:
                log(f"  ✋ Anuncio «{p['id']}» apartado: la web ya no demuestra «{mal[0]}»")
                continue
            try:
                hecho = montar(p, conf, priv, log, uid)
            except SinOido as e:
                log(f"    ⚠ {e}")
                return
            except Exception as e:  # noqa: BLE001
                log(f"    ⚠ Anuncio «{p['id']}»: {str(e)[:220]}")
                continue
            if hecho:
                break
        else:
            log("  Ningún anuncio listo hoy; se vuelve a intentar mañana")
            return
        video, cover = hecho
        linea = ""
        try:
            import confianza
            c = confianza.load(user)
            linea = next((x["texto"] for x in (c.get("lineas") or []) if not confianza.faltan(c, x.get("exige"))), "")
        except Exception:  # noqa: BLE001
            pass
        item = q if q is not None else {"id": f"anuncio-{p['id']}-{cuando:%Y%m%d}", "date": ahora.date().isoformat(), "source": "anuncio", "attempts": 0}
        item.update({"tipo": "reel", "tema": p["tema"], "gancho": p["gancho"], "publishAt": cuando.isoformat(), "producto": True, "anuncio": p["id"],
                     "caption": (p["caption"] + (f"\n\n{linea}" if linea else "") + "\n\n" + conf.get("hashtags", "#simracing #simracer #telemetria #lapriq"))[:2200]})
        envio = {**item, "media": [str(video)], "cover": str(cover)}  # rutas temporales: no quedan en la cola ni en la web
        pid = daily.zernio_schedule(user, envio, {"tema": p["tema"], "hashtags": ""}, tz) if user.get("social") else None
        if not pid:
            log("  Sin redes conectadas: no se programa")
            return
        item.update({"media": [], "publishAt": envio["publishAt"], "redes": envio.get("redes"), "status": "scheduled", "zernioPostId": pid})
        item.pop("cover", None)
        if q is None:
            queue.append(item)
        usados[p["id"]] = item["publishAt"]
        est.setdefault("huellas", {})[p["id"]] = {"sha256": hashlib.sha256(video.read_bytes()).hexdigest(), "fecha": ahora.isoformat(timespec="minutes")}
        daily.save_json(qf, queue)
        daily.save_json(ef, est)
        log(f"  📣 Anuncio «{p['id']}» programado en {', '.join(item.get('redes') or [])}: {cuando:%d/%m %H:%M}")


def muestra(uid, ids, para, log=print):
    """Monta anuncios sin publicarlos y los deja cifrados para quien tenga la clave `para` (revisión antes de estrenar)."""
    with tempfile.TemporaryDirectory() as priv:
        conf = banco(uid, priv)
        for p in conf["piezas"]:
            if p["id"] in ids:
                try:
                    montar(p, conf, priv, log)
                except Exception as e:  # noqa: BLE001
                    log(f"    ⚠ {p['id']}: {str(e)[:220]}")
        Path("muestra.sellado").write_bytes(sellado.cerrar(sellado.carpeta_a_zip(Path(priv) / "montado"), para))


def main():
    if os.environ.get("MUESTRA_PARA"):
        uid = next((daily.CONTENT / "users").glob("*/anuncios.sellado")).parent.name
        return muestra(uid, os.environ.get("MUESTRA_IDS", "").split(), os.environ["MUESTRA_PARA"], daily.log)
    for u in daily.api("GET", "/admin/users").get("users", []):
        if (_ud(u["id"]) / "anuncios.sellado").exists():
            daily.log(f"📣 {u['id']}")
            trabajar(u, daily.log)


if __name__ == "__main__":
    main()

"""Kerbo presenta el reel: una vez al día se coge un reel ya montado de la bolsa y sus primeros segundos (el gancho)
se cambian por Kerbo diciéndolo, animado con InfiniteTalk en la GPU gratuita de Kaggle a partir de la MISMA voz del
reel (labios sincronizados). Los subtítulos se vuelven a poner encima y el resto del reel no cambia.

Solo para las cuentas que tienen content/users/<id>/kerbo.json (ahí se apunta el estado de cada vídeo)."""
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import bolsa as bz  # noqa: E402
import daily  # noqa: E402
import kerbo_kaggle  # noqa: E402

MAX_GANCHO = 9.2  # s: un tramo de InfiniteTalk (161 fotogramas a 25 fps) + uno de alargue de 81 (72 nuevos)
RETRATO = daily.CONTENT / "avatar" / "kerbo-2.jpg"


def _git_guardar(msg):
    for c in (["git", "add", "-A", "content", "docs/media"], ["git", "commit", "-q", "-m", msg]):
        subprocess.run(c, check=False)
    for _ in range(5):
        if subprocess.run(["git", "pull", "-q", "--rebase", "-X", "theirs"]).returncode == 0 and subprocess.run(["git", "push", "-q"]).returncode == 0:
            return
        subprocess.run(["sleep", "8"])


def _dur(p):
    return daily.probe_duration(p)


def _montar(video, clip, ass, fin, out, log):
    """Sustituye 0..fin del reel por el clip de Kerbo (con los subtítulos del reel encima); el audio es el del reel."""
    import veo
    with tempfile.TemporaryDirectory() as td:
        fonts, _f, _b = veo._font(Path(td))
        sub = str(ass).replace(":", "\\:")
        W, H, FPS = veo.W, veo.H, veo.FPS
        fc = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},setsar=1,fps={FPS},"
              f"unsharp=5:5:0.6,trim=0:{fin:.3f},setpts=PTS-STARTPTS,subtitles='{sub}':fontsdir='{fonts}'[k];"
              f"[1:v]trim=start={fin:.3f},setpts=PTS-STARTPTS,fps={FPS},setsar=1[r];[k][r]concat=n=2:v=1:a=0[v]")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(clip), "-i", str(video), "-filter_complex", fc,
                        "-map", "[v]", "-map", "1:a", "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
                        "-profile:v", "high", "-c:a", "copy", "-movflags", "+faststart", str(out)], check=True)
    log(f"    🎬 Kerbo puesto en los primeros {fin:.1f} s")


TIPOS = ("reel", "historia")  # Kerbo presenta un reel y una historia al día (cada uno ~1,5 h de la GPU de Kaggle)


def _tipo_de(v):
    return v.get("tipo") or "reel"


def procesar(uid, log=print):
    ef = daily.CONTENT / "users" / uid / "kerbo.json"
    estado = daily.load_json(ef, {})
    hoy = datetime.now().date().isoformat()
    if any(v.get("fecha") == hoy and v.get("estado") == "pendiente" for v in estado.values()):
        log(f"· {uid}: Kerbo ya está grabando")
        return
    queue = daily.load_json(daily.CONTENT / "users" / uid / "queue.json", [])
    tz = daily.ZoneInfo("Europe/Madrid") if hasattr(daily, "ZoneInfo") else None
    now = datetime.now(tz) if tz else datetime.now().astimezone()
    bolsa = bz.load(uid)
    for tipo in TIPOS:
        if any(v.get("fecha") == hoy and v.get("estado") == "hecho" and _tipo_de(v) == tipo for v in estado.values()):
            log(f"· {uid}: Kerbo ya ha presentado hoy un(a) {tipo}")
            continue
        huecos = sorted(datetime.fromisoformat(q["publishAt"]) for q in queue if q.get("tipo") == tipo and q.get("status") == "hueco")
        if huecos and huecos[0] - now < timedelta(hours=3, minutes=30):
            log(f"· {uid}: el próximo hueco de {tipo} es en menos de 3 h 30: no se bloquea ningún vídeo")
            continue
        cands = []
        for b in sorted((b for b in bolsa if b.get("status") == "lista" and b.get("tipo") == tipo and b["id"] not in estado),
                        key=lambda b: b.get("listo", "")):
            d = daily.DOCS / "media" / uid / "bolsa" / b["id"]
            m = daily.load_json(d / "montaje.json", {})
            if not ((d / "video.mp4").exists() and (d / "voz0.mp3").exists() and (d / "subs.ass").exists() and len(m.get("cortes", [])) > 1):
                continue
            fin = float(m["cortes"][1])
            if fin > MAX_GANCHO:
                estado[b["id"]] = {"estado": "largo", "fecha": hoy, "gancho_s": fin, "tipo": tipo}
                continue
            cands.append((b, d, m, fin))
        if cands:
            break
        log(f"· {uid}: no hay ningún(a) {tipo} listo con un gancho corto para Kerbo")
    else:
        daily.save_json(ef, estado)
        return
    b, d, m, fin = cands[0]
    estado[b["id"]] = {"estado": "pendiente", "fecha": hoy, "gancho_s": fin, "tipo": tipo}
    daily.save_json(ef, estado)
    _git_guardar(f"🏎 Kerbo graba el gancho de «{b.get('tema', '')}»")
    log(f"🏎 Kerbo presenta «{b.get('tema', '')}»: gancho de {fin:.1f} s")
    ok = False
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        wav = td / "gancho.wav"
        ms = int(float(m.get("voz0_retraso", 0.15)) * 1000)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(d / "voz0.mp3"), "-af", f"adelay={ms}:all=1,apad",
                        "-t", f"{fin:.3f}", "-ar", "16000", "-ac", "1", str(wav)], check=True)
        clip = kerbo_kaggle.hablar(RETRATO, wav, td / "kerbo.mp4", log,
                                   prompt="A stylized 3D cartoon young man in a red hoodie talks to the camera with natural lip movement, friendly and confident.")
        if clip and _dur(clip) >= fin - 0.2:
            out = td / "video_kerbo.mp4"
            try:
                _montar(d / "video.mp4", clip, d / "subs.ass", fin, out, log)
                shutil.copy(out, d / "video.mp4")
                ok = True
            except Exception as e:  # noqa: BLE001
                log(f"    ⚠ No se pudo montar a Kerbo: {e}")
    estado = daily.load_json(ef, {})
    estado[b["id"]] = {"estado": "hecho" if ok else "fallo", "fecha": hoy, "gancho_s": fin, "tipo": tipo}
    daily.save_json(ef, estado)
    if not ok:
        log("    ✗ Kerbo no ha salido: el reel se publica tal cual")


def main():
    for f in sorted((daily.CONTENT / "users").glob("*/kerbo.json")):
        try:
            procesar(f.parent.name, daily.log)
        except Exception as e:  # noqa: BLE001
            daily.log(f"⚠ Kerbo ({f.parent.name}): {e}")


def hay_trabajo():
    """¿Tiene Kerbo algo que hacer ya? (un reel montado que aún no ha presentado, y hoy no ha grabado ninguno)."""
    hoy = datetime.now().date().isoformat()
    for f in sorted((daily.CONTENT / "users").glob("*/kerbo.json")):
        uid, estado = f.parent.name, daily.load_json(f, {})
        if any(v.get("fecha") == hoy and v.get("estado") == "pendiente" for v in estado.values()):
            continue
        hechos = {_tipo_de(v) for v in estado.values() if v.get("fecha") == hoy and v.get("estado") == "hecho"}
        if any(b.get("status") == "lista" and b.get("tipo") in TIPOS and b["tipo"] not in hechos and b["id"] not in estado
               for b in bz.load(uid)):
            return True
    return False


if __name__ == "__main__":
    if "--hay" in sys.argv:
        sys.exit(0 if hay_trabajo() else 1)
    main()

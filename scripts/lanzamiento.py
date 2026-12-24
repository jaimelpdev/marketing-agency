"""Vídeos de lanzamiento ya montados (p. ej. estilo Apple) a los que se les pone voz y se programan.

Pedido en content/users/<id>/lanzamiento/<nombre>.json:
  {"video": "media/<id>/lanzamiento/<nombre>/base.mp4",     (relativo a docs/)
   "voz": "hombre", "ritmo": "energico",
   "lineas": [{"t": 0.1, "hasta": 2.0, "texto": "…"}, …],     (segundo en que empieza cada frase y hasta cuándo puede durar)
   "publishAt": "2026-12-24T19:30:00+01:00", "tema": "…", "caption": "…"}
Se monta docs/media/<id>/lanzamiento/<nombre>/video.mp4, se programa en las redes y el pedido pasa a «hecho»."""
import json
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))
import daily  # noqa: E402
import voz  # noqa: E402


def _dur(p):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                                capture_output=True, text=True).stdout.strip() or 0)


def montar(base, lineas, genero, ritmo, out, log=print):
    """Pone cada frase de voz en su segundo; si una frase no cabe en su hueco, se acelera un poco (máx. ×1,25)."""
    with tempfile.TemporaryDirectory() as td:
        res = voz.lines([x["texto"] for x in lineas], genero, ritmo, td, log)
        entradas, filtros, etiquetas = ["-i", str(base)], [], []
        total = _dur(base)
        for k, (x, r) in enumerate(zip(lineas, res)):
            if not r:
                continue
            d = _dur(r[0])
            hueco = float(x.get("hasta") or total) - float(x["t"])
            tempo = min(1.25, d / hueco) if d > hueco else 1.0
            if d / tempo > hueco + 0.05:
                log(f"    ⚠ La frase {k + 1} dura {d:.1f} s y su hueco {hueco:.1f} s: se solapará un poco")
            entradas += ["-i", str(r[0])]
            ms = int(float(x["t"]) * 1000)
            filtros.append(f"[{len(etiquetas) + 1}:a]atempo={tempo:.3f},adelay={ms}|{ms},apad[v{k}]")
            etiquetas.append(f"[v{k}]")
        n = len(etiquetas)
        # la voz manda: los efectos del vídeo bajan cuando habla (sidechain)
        mezcla = ";".join(filtros) + f";{''.join(etiquetas)}amix=inputs={n}:normalize=0,volume=1.6[voz];[voz]asplit[vz][sc];" \
                 f"[0:a]volume=0.8[fx];[fx][sc]sidechaincompress=threshold=0.03:ratio=5:release=300[fxd];" \
                 f"[vz][fxd]amix=inputs=2:normalize=0,alimiter=limit=0.95,atrim=0:{total:.3f}[a]"
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *entradas, "-filter_complex", mezcla, "-map", "0:v", "-map", "[a]",
                        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)], check=True)
    log(f"    🎙 Voz puesta: {n} frases sobre {total:.1f} s")


def main():
    usuarios = None
    for f in sorted((daily.CONTENT / "users").glob("*/lanzamiento/*.json")):
        uid, pedido = f.parent.parent.name, json.loads(f.read_text(encoding="utf-8"))
        if pedido.get("estado") == "hecho":
            continue
        if usuarios is None:
            usuarios = {u["id"]: u for u in daily.api("GET", "/admin/users").get("users", [])}
        user = usuarios.get(uid)
        if not user:
            daily.log(f"· {uid}: usuario no encontrado")
            continue
        tz = ZoneInfo(((user.get("config") or {}).get("plan") or {}).get("zona_horaria", "Europe/Madrid"))
        carpeta = Path(pedido["video"]).parent
        out = daily.DOCS / carpeta / "video.mp4"
        daily.log(f"🚀 Lanzamiento «{pedido.get('tema', f.stem)}»")
        montar(daily.DOCS / pedido["video"], pedido["lineas"], pedido.get("voz", "hombre"), pedido.get("ritmo", "energico"), out, daily.log)
        qf = f.parent.parent / "queue.json"
        queue = json.loads(qf.read_text(encoding="utf-8"))
        item = {"id": f"lanzamiento-{f.stem}", "date": datetime.now(tz).date().isoformat(), "source": "lanzamiento", "tipo": "reel",
                "tema": pedido.get("tema", ""), "publishAt": pedido.get("publishAt", ""), "media": [str(carpeta / "video.mp4")],
                "caption": pedido.get("caption", "")[:2200], "status": "pending", "attempts": 0, "producto": True,
                **({"cover": str(carpeta / "cover.jpg")} if (daily.DOCS / carpeta / "cover.jpg").exists() else {})}
        viejo = next((q for q in queue if q["id"] == pedido.get("reemplaza")), None)
        if viejo and viejo.get("status") == "scheduled" and viejo.get("zernioPostId"):
            # el lanzamiento ocupa el hueco de otro reel: ese se anula y su vídeo vuelve a la bolsa para otro día
            daily.zernio_cancel(viejo)
            viejo.update({"status": "removed", "motivo": f"sustituido por el lanzamiento «{item['tema']}»"})
            item["publishAt"] = pedido.get("publishAt") or viejo["publishAt"]
            if viejo.get("bolsa"):
                import bolsa
                bl = bolsa.load(uid)
                for b in bl:
                    if b["id"] == viejo["bolsa"]:
                        b["status"] = "lista"
                        b.pop("usada", None)
                bolsa.save(uid, bl)
            daily.log(f"  ✂ {viejo['id']} («{viejo.get('tema', '')}») anulado; su vídeo vuelve a la bolsa")
        pid = daily.zernio_schedule(user, item, {"tema": item["tema"], "hashtags": pedido.get("hashtags", "")}, tz)
        if pid:
            item.update({"status": "scheduled", "zernioPostId": pid})
            daily.log(f"  📅 Programado en {', '.join(item.get('redes') or ['redes'])}: reel · {item['publishAt']}")
        queue = [q for q in queue if q["id"] != item["id"]] + [item]
        qf.write_text(json.dumps(queue, ensure_ascii=False, indent=1), encoding="utf-8")
        pedido["estado"] = "hecho" if pid else "sin_redes"
        f.write_text(json.dumps(pedido, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()

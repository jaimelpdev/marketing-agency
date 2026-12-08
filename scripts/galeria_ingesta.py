"""Mete en la galería los clips propios que se suben a mano a content/ingesta/<id>/ (por ejemplo grabaciones de la
app LAPRIQ): cada .mp4 va a la release de la galería y sus planos (de planos.json) se añaden ya revisados.
Después se borran de content/ingesta para no engordar el repositorio."""
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import daily  # noqa: E402
import galeria  # noqa: E402


def main():
    base = daily.CONTENT / "ingesta"
    if not base.exists():
        return
    for udir in sorted(p for p in base.iterdir() if p.is_dir()):
        uid = udir.name
        meta = json.loads((udir / "planos.json").read_text(encoding="utf-8"))
        origen = meta.get("origen", "propio")
        g = galeria.load(uid)
        hechos = {p["id"] for p in g["planos"]}
        nuevos = 0
        for name, planos in meta["clips"].items():
            f = udir / name
            if not f.exists():
                continue
            url = galeria.subir(f, f"{uid}-{name}")
            stem = Path(name).stem
            for j, (a, b, desc) in enumerate(planos):
                pid = f"{stem}-{j}"
                if pid in hechos:
                    continue
                g["planos"].append({"id": pid, "url": url, "ini": float(a), "fin": float(b), "desc": desc, "t": "",
                                    "origen": origen, "k": stem, "fecha": datetime.now().date().isoformat(), "usos": 0,
                                    "revisado": True})
                nuevos += 1
            f.unlink()
        galeria.save(uid, g)
        (udir / "planos.json").unlink()
        try:
            udir.rmdir()
        except OSError:
            pass
        print(f"🗂 {uid}: {nuevos} plano(s) propios nuevos ({len(g['planos'])} en total)")


if __name__ == "__main__":
    main()

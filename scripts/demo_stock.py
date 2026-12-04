"""Vídeo de prueba sin Flow (galería de Veo + Pexels) con el primer guion de reel de la bolsa. No toca la bolsa,
ni la galería, ni el calendario: trabaja sobre una copia y deja el vídeo en demo_out/."""
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import daily  # noqa: E402

tmp = Path(tempfile.mkdtemp())
shutil.copytree(daily.CONTENT, tmp / "content")
daily.CONTENT = tmp / "content"  # copia: nada de lo que haga la prueba se guarda

import bolsa  # noqa: E402
import stock  # noqa: E402
import veo  # noqa: E402
from common import api  # noqa: E402

out = Path("demo_out")
out.mkdir(exist_ok=True)
for user in api("GET", "/admin/users").get("users", []):
    uid = user["id"]
    pend = [e for e in bolsa.summary(uid) if e.get("tipo") == "reel" and e.get("status") == "pendiente"]
    if not pend:
        print("No hay guiones de reel pendientes")
        continue
    b = next(x for x in bolsa.load(uid) if x["id"] == pend[min(len(pend) - 1, int(os.environ.get("GUION", "0")))]["id"])
    if os.environ.get("IA"):
        daily.DOCS = tmp / "docs"
        (tmp / "docs").mkdir(exist_ok=True)
        ok = bolsa.assemble_sin_pc(user, b["id"], print)
        nb = next(x for x in bolsa.load(uid) if x["id"] == b["id"])
        if ok and nb.get("media"):
            shutil.copy(daily.DOCS / nb["media"][0], out / "video.mp4")
            print("✓ fuente:", nb.get("fuente"))
        break
    frases = stock.frases_de(b)
    print(f"▶ «{b.get('tema')}» — {len(frases)} frases\n  Gancho: {b.get('gancho')}")
    td = tempfile.mkdtemp()
    segs = stock.build(user, frases, b.get("tema", ""), td, os.environ.get("GROQ_API_KEY", ""), print, origen=b["id"], usar_galeria=not os.environ.get("SOLO_PEXELS"))
    v = b["veo"]
    if v.get("captura"):
        segs.append({"clip": veo.image_clip(v["captura"]["url"], Path(td) / "captura.mp4"), "t": v["captura"]["t"]})
    total, meta = veo.compose(segs, v.get("voz") or daily.VOICES["hombre"], v.get("ritmo") or "+8%", v.get("musica") or "energetica",
                              out / "video.mp4", print, hook=b.get("gancho", ""))
    print(f"✓ {total:.1f} s")
    break

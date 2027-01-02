"""Los vídeos e imágenes de docs/media van CIFRADOS en el repositorio y en la web (son públicos): nadie puede bajárselos.

- `abrir`: al empezar cada trabajo en la nube se descifran en su sitio, así el resto de la agencia trabaja como siempre.
- `guardar`: antes de subir nada, lo nuevo o cambiado se cierra en «<archivo>.sellado» y el original se quita de la carpeta.
- `migrar`: cierra lo que ya estaba en claro y no se ha publicado (y las capturas de la app). Lo ya publicado se queda igual.

Si `guardar` no llegase a ejecutarse, .gitignore impide que un archivo en claro entre en el repositorio.
La clave (AES-256-GCM) sale del secreto del sello y el servidor se la da al dueño con su sesión, para verlos en la web.
Si algún día cambia el secreto, se sigue usando la que guarda el servidor."""
import base64
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

sys.path.insert(0, str(Path(__file__).parent))

ROOT = Path(__file__).resolve().parent.parent
MEDIA = ROOT / "docs" / "media"
MARCA = b"AGVISOR1"
EXT = ".sellado"
LIBRES = {"redes.json"}  # no tienen nada que esconder y la web los lee sin sesión
_claves = {}


def clave(uid):
    """La clave de esta cuenta: la que ya tiene el servidor o, si aún no tiene, la que sale del secreto."""
    if uid not in _claves:
        k = ""
        if os.environ.get("AGENCIA_ADMIN_TOKEN"):
            import time

            from common import api
            for intento in range(4):
                try:
                    u = next((x for x in api("GET", "/admin/users").get("users", []) if x.get("id") == uid), {})
                    k = ((u.get("status") or {}).get("memoria") or {}).get("visor") or ""
                    break
                except Exception:  # noqa: BLE001
                    time.sleep(5 * intento)
        _claves[uid] = base64.b64decode(k) if k else _derivada(uid)
    return _claves[uid]


def _derivada(uid):
    import sellado
    os.environ.setdefault("SELLO_SECRETO", os.environ.get("GEMINI_API_KEY", ""))
    raw = sellado.privada().private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=b"agencia/visor/v1", info=uid.encode()).derive(raw)


def cerrar(datos, k):
    n = os.urandom(12)
    return MARCA + n + AESGCM(k).encrypt(n, datos, MARCA)


def descifrar(datos, k):
    if datos[:8] != MARCA:
        raise ValueError("no es un archivo del visor")
    return AESGCM(k).decrypt(datos[8:20], datos[20:], MARCA)


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _registro():
    return ROOT / ".git" / "visor.json"


def _uid(f):
    return f.relative_to(MEDIA).parts[0]


def abrir(log=print):
    reg = {}
    for s in sorted(MEDIA.rglob("*" + EXT)):
        f = s.with_name(s.name[:-len(EXT)])
        datos = descifrar(s.read_bytes(), clave(_uid(s)))
        f.write_bytes(datos)
        reg[f.relative_to(ROOT).as_posix()] = _sha(datos)
    _registro().write_text(json.dumps(reg), encoding="utf-8")
    log(f"🔓 {len(reg)} archivo(s) abiertos para trabajar")


def _en_git():
    r = subprocess.run(["git", "ls-files", "-z", "docs/media"], cwd=ROOT, capture_output=True, text=True, check=True)
    return {x for x in r.stdout.split("\0") if x}


def _sellar(f):
    s = f.with_name(f.name + EXT)
    datos = f.read_bytes()
    nuevo = cerrar(datos, clave(_uid(f)))
    if descifrar(nuevo, clave(_uid(f))) != datos:  # nunca se quita un original que no se pueda recuperar
        raise RuntimeError("el archivo sellado no se puede volver a abrir")
    s.write_bytes(nuevo)
    f.unlink()


def guardar(log=print):
    reg = json.loads(_registro().read_text(encoding="utf-8")) if _registro().exists() else {}
    publicos, n = _en_git(), 0
    for f in sorted(x for x in MEDIA.rglob("*") if x.is_file() and not x.name.endswith(EXT) and x.name not in LIBRES):
        rel = f.relative_to(ROOT).as_posix()
        if rel in publicos:  # ya publicado en su día: se queda como estaba
            continue
        if f.with_name(f.name + EXT).exists() and reg.pop(rel, None) == _sha(f.read_bytes()):
            f.unlink()
            continue
        reg.pop(rel, None)
        _sellar(f)
        n += 1
    for rel in reg:  # se abrió y la agencia lo ha borrado: fuera también su copia cerrada
        s = ROOT / (rel + EXT)
        if not (ROOT / rel).exists():
            s.unlink(missing_ok=True)
    _registro().unlink(missing_ok=True)
    log(f"🔒 {n} archivo(s) nuevos o cambiados, cifrados")


def sin_publicar(uid, archivos, ahora=None):
    """De los archivos en claro, los que nadie ha visto todavía en las redes, más las capturas de la app."""
    ahora = ahora or datetime.now(timezone.utc)
    q = json.loads((ROOT / "content" / "users" / uid / "queue.json").read_text(encoding="utf-8"))
    vistos = {str(Path("docs") / Path(m).parent) for x in q if x.get("status") == "scheduled" and datetime.fromisoformat(x["publishAt"]) <= ahora
              for m in (x.get("media") or []) + [x.get("cover") or ""] if m}
    out = []
    for a in archivos:
        p = Path(a)
        if p.name in LIBRES or a.endswith(EXT) or (str(p.parent) in vistos and p.name != "base.mp4"):  # base.mp4: la versión limpia, sin voz
            continue
        if "/lanzamiento/" in a and p.name in ("video.mp4", "cover.jpg"):  # el lanzamiento publicado
            continue
        out.append(a)
    return out


def migrar(log=print):
    todos = sorted(_en_git())
    for uid in sorted({Path(a).parts[2] for a in todos if len(Path(a).parts) > 3}):
        mios = [a for a in sin_publicar(uid, [a for a in todos if Path(a).parts[2] == uid]) if (ROOT / a).exists()]
        for a in mios:
            _sellar(ROOT / a)
        for i in range(0, len(mios), 100):
            subprocess.run(["git", "rm", "-q", "--cached", "--", *mios[i:i + 100]], cwd=ROOT, check=True)
        log(f"🔒 {len(mios)} archivo(s) que estaban a la vista, cifrados")


def dar_acceso(log=print):
    """Guarda la clave en la ficha del dueño en el servidor: solo la recibe él, con su sesión."""
    from common import api, summarize
    for u in api("GET", "/admin/users").get("users", []):
        qf = ROOT / "content" / "users" / u["id"] / "queue.json"
        st = u.get("status") or {}
        mem = st.get("memoria")
        if not qf.exists() or not (MEDIA / u["id"]).exists() or (mem or {}).get("visor"):
            continue
        mem = {"visor": base64.b64encode(clave(u["id"])).decode(), **(mem or {})}
        api("PUT", f"/admin/status/{u['id']}", {"queue": summarize(json.loads(qf.read_text(encoding="utf-8"))), "memoria": mem})
        log("🔑 El dueño ya puede ver sus vídeos en la web con su cuenta")


if __name__ == "__main__":
    {"abrir": abrir, "guardar": guardar, "migrar": migrar, "acceso": dar_acceso}[sys.argv[1]]()

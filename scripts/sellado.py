"""Guarda cifrado en el repositorio (que es público) lo que nadie debe poder descargar: las pantallas y clips limpios de
la app, las escenas y los guiones de los anuncios que aún no han salido.

Cualquiera puede CERRAR un paquete con la clave pública; solo los servidores de la agencia pueden ABRIRLO, porque la clave
privada se calcula a partir de un secreto de GitHub y no está escrita en ningún sitio (si ese secreto cambia, hay que
volver a sellar). X25519 + HKDF + ChaCha20-Poly1305.

  python scripts/sellado.py publica                      → la clave pública (no es secreta)
  python scripts/sellado.py cerrar <carpeta> <salida> <clave pública>
  python scripts/sellado.py abrir <paquete> <carpeta>"""
import base64
import hashlib
import io
import os
import sys
import zipfile
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MARCA = b"AGSELLO1"
RAW = (serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def privada():
    s = os.environ.get("SELLO_SECRETO", "")
    if len(s) < 30:
        raise RuntimeError("falta el secreto del sello")
    return X25519PrivateKey.from_private_bytes(hashlib.scrypt(s.encode(), salt=b"agencia/sello/v1", n=2 ** 15, r=8, p=1, maxmem=2 ** 26, dklen=32))


def publica(priv=None):
    return base64.urlsafe_b64encode((priv or privada()).public_key().public_bytes(*RAW)).decode()


def _clave(comun, efimera, destino):
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=efimera + destino, info=MARCA).derive(comun)


def cerrar(datos, clave_publica):
    destino = base64.urlsafe_b64decode(clave_publica)
    e = X25519PrivateKey.generate()
    ep = e.public_key().public_bytes(*RAW)
    k = _clave(e.exchange(X25519PublicKey.from_public_bytes(destino)), ep, destino)
    return MARCA + ep + ChaCha20Poly1305(k).encrypt(b"\0" * 12, datos, MARCA)  # clave de un solo uso: el nonce puede ser fijo


def abrir(datos, priv=None):
    if datos[:8] != MARCA:
        raise ValueError("no es un paquete sellado")
    priv, ep = priv or privada(), datos[8:40]
    k = _clave(priv.exchange(X25519PublicKey.from_public_bytes(ep)), ep, priv.public_key().public_bytes(*RAW))
    return ChaCha20Poly1305(k).decrypt(b"\0" * 12, datos[40:], MARCA)


def carpeta_a_zip(carpeta):
    b, c = io.BytesIO(), Path(carpeta)
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(x for x in c.rglob("*") if x.is_file()):
            z.write(f, f.relative_to(c).as_posix())
    return b.getvalue()


def abrir_en(paquete, carpeta, priv=None):
    with zipfile.ZipFile(io.BytesIO(abrir(Path(paquete).read_bytes(), priv))) as z:
        z.extractall(carpeta)


if __name__ == "__main__":
    if sys.argv[1] == "publica":
        print("CLAVE_PUBLICA", publica())
    elif sys.argv[1] == "cerrar":
        Path(sys.argv[3]).write_bytes(cerrar(carpeta_a_zip(sys.argv[2]), sys.argv[4]))
    elif sys.argv[1] == "abrir":
        abrir_en(sys.argv[2], sys.argv[3])

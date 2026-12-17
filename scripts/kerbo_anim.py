"""Anima a Kerbo hablando sin modelos de pago: varias bocas generadas una vez (misma imagen, solo cambia la boca) que se
alternan siguiendo la voz, como en los dibujos animados, con un poco de movimiento de cabeza y parpadeo.

    python scripts/kerbo_anim.py voz.wav salida.mp4 [carpeta_avatar]

La carpeta debe tener kerbo-m.jpg (boca cerrada, es la base) y las bocas que haya: kerbo-medio.jpg, kerbo-a.jpg,
kerbo-o.jpg, kerbo-e.jpg, y opcionalmente kerbo-parpadeo.jpg."""
import math
import random
import subprocess
import sys
import wave
from pathlib import Path

import cv2
import numpy as np

FPS = 30


def _audio_env(wav):
    tmp = Path(wav).with_suffix(".mono16k.wav")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-ac", "1", "-ar", "16000", str(tmp)], check=True)
    w = wave.open(str(tmp))
    a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    tmp.unlink()
    hop = 16000 // FPS
    n = len(a) // hop
    rms, cen = [], []
    for i in range(n):
        seg = a[i * hop:(i + 1) * hop]
        rms.append(float(np.sqrt(np.mean(seg ** 2)) + 1e-9))
        sp = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
        f = np.fft.rfftfreq(len(seg), 1 / 16000)
        cen.append(float((sp * f).sum() / (sp.sum() + 1e-9)))
    rms = np.convolve(np.array(rms), np.ones(2) / 2, mode="same")
    return rms, np.array(cen), n / FPS


def _mascara(base, otras):
    acc = np.zeros(base.shape[:2], np.float32)
    for o in otras:
        d = np.abs(o.astype(np.int16) - base.astype(np.int16)).max(axis=2).astype(np.uint8)
        d = cv2.GaussianBlur(d, (9, 9), 0)
        acc = np.maximum(acc, (d > 35).astype(np.float32))
    if not acc.any():
        return acc
    # solo la zona grande de la boca (la mayor mancha), ampliada y con borde suave
    n, lab, st, _ = cv2.connectedComponentsWithStats((acc > 0).astype(np.uint8))
    k = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    x, y, w, h = st[k, :4]
    m = np.zeros_like(acc)
    cv2.ellipse(m, (int(x + w / 2), int(y + h / 2)), (int(w * 0.62) + 10, int(h * 0.62) + 10), 0, 0, 360, 1, -1)
    return cv2.GaussianBlur(m, (31, 31), 0)[..., None]


def animar(wav, out, carpeta):
    c = Path(carpeta)
    base = cv2.imread(str(c / "kerbo-m.jpg"))
    nombres = [n for n in ("medio", "e", "o", "a") if (c / f"kerbo-{n}.jpg").exists()]
    bocas = {n: cv2.imread(str(c / f"kerbo-{n}.jpg")) for n in nombres}
    parp = cv2.imread(str(c / "kerbo-parpadeo.jpg")) if (c / "kerbo-parpadeo.jpg").exists() else None
    mask = _mascara(base, list(bocas.values()))
    mask_ojos = _mascara(base, [parp]) if parp is not None else None
    rms, cen, dur = _audio_env(wav)
    voz = rms[rms > np.percentile(rms, 30)]
    lo, hi = (np.percentile(voz, 25), np.percentile(voz, 80)) if len(voz) else (0.01, 0.05)
    h, w = base.shape[:2]
    W, H = 1080, 1920
    tmpdir = Path(out).with_suffix(".frames")
    tmpdir.mkdir(exist_ok=True)
    rnd = random.Random(7)
    siguiente_parpadeo = rnd.uniform(1.0, 2.5)
    prev = "m"
    for i in range(len(rms)):
        t = i / FPS
        r = rms[i]
        if r < lo * 0.6:
            boca = "m"
        elif r < lo or not nombres:
            boca = "medio" if "medio" in bocas else "m"
        else:
            abiertas = [n for n in ("a", "o", "e") if n in bocas] or ["medio"]
            if r > hi and "a" in bocas:
                boca = "a"
            elif cen[i] < 900 and "o" in bocas:
                boca = "o"
            elif "e" in bocas:
                boca = "e"
            else:
                boca = abiertas[0] if r > (lo + hi) / 2 else "medio"
            if boca == prev and rnd.random() < 0.35:  # no dejar la boca congelada en sílabas seguidas
                boca = "medio" if boca != "medio" else boca
        prev = boca
        img = base if boca == "m" else (bocas[boca].astype(np.float32) * mask + base.astype(np.float32) * (1 - mask)).astype(np.uint8)
        if parp is not None and siguiente_parpadeo <= t < siguiente_parpadeo + 0.13:
            img = (parp.astype(np.float32) * mask_ojos + img.astype(np.float32) * (1 - mask_ojos)).astype(np.uint8)
        elif t >= siguiente_parpadeo + 0.13:
            siguiente_parpadeo = t + rnd.uniform(2.2, 4.5)
        # movimiento de cabeza suave: balanceo lento + pequeño asentimiento con la voz
        ang = 0.9 * math.sin(t * 1.3) + 0.4 * math.sin(t * 2.9)
        dy = 6 * math.sin(t * 1.7) - 18 * min(1.0, r / (hi + 1e-9)) * 0.35
        esc = 1.0 + 0.012 * math.sin(t * 0.9)
        M = cv2.getRotationMatrix2D((w / 2, h * 0.45), ang, esc)
        M[1, 2] += dy
        img = cv2.warpAffine(img, M, (w, h), borderMode=cv2.BORDER_REFLECT)
        img = cv2.resize(img, (W, int(h * W / w)), interpolation=cv2.INTER_LANCZOS4)
        if img.shape[0] < H:
            pad = (H - img.shape[0]) // 2
            img = cv2.copyMakeBorder(img, pad, H - img.shape[0] - pad, 0, 0, cv2.BORDER_REPLICATE)
        else:
            y0 = (img.shape[0] - H) // 2
            img = img[y0:y0 + H]
        cv2.imwrite(str(tmpdir / f"{i:05d}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(tmpdir / "%05d.jpg"), "-i", str(wav),
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
                    "-shortest", "-movflags", "+faststart", str(out)], check=True)
    for f in tmpdir.iterdir():
        f.unlink()
    tmpdir.rmdir()
    return out


if __name__ == "__main__":
    animar(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else Path(__file__).resolve().parent.parent / "content" / "avatar")

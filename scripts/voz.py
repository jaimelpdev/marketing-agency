"""Locución con las voces de Gemini (gratis con GEMINI_API_KEY): suenan mucho más naturales que edge-tts.

Se pide TODO el guion en una sola llamada (así la entonación tiene sentido de principio a fin y se gasta una sola
petición del cupo gratis), con una pausa entre frases; luego se corta por los silencios en un audio por frase.
Gemini no da los tiempos de cada palabra: se reparten según la longitud de cada palabra (para los subtítulos).
Si Gemini falla, quien llama usa edge-tts como siempre."""
import base64
import os
import re
import subprocess
import time
from pathlib import Path

import requests

API = "https://generativelanguage.googleapis.com/v1beta"
# voces de Gemini por género: enérgicas pero naturales (se pueden cambiar con GEMINI_VOZ_HOMBRE / GEMINI_VOZ_MUJER)
# voz elegida por Jaime: Charon para todos los vídeos (la de mujer queda en Zephyr si algún día se separa por género)
VOZ_FIJA = os.environ.get("GEMINI_VOZ", "Charon")
VOCES = {"hombre": VOZ_FIJA or "Charon", "mujer": VOZ_FIJA or os.environ.get("GEMINI_VOZ_MUJER", "Zephyr")}
ESTILO = {  # instrucción corta en inglés y con dos puntos: es el formato que Gemini entiende como dirección, no como texto a leer
    "tranquilo": "a calm, warm and confident tone",
    "normal": "a friendly, energetic content-creator tone",
    "energico": "an upbeat, high-energy content-creator tone",
}
STATE = {"models": None, "off": False, "err": ""}


def _key():
    return os.environ.get("GEMINI_API_KEY", "").strip()


def models():
    if STATE["models"] is None:
        try:
            r = requests.get(f"{API}/models", params={"pageSize": 200}, headers={"x-goog-api-key": _key()}, timeout=30)
            r.raise_for_status()
            names = [m["name"].split("/")[-1] for m in r.json().get("models", []) if "tts" in m["name"].lower()]
            names.sort(key=lambda n: (("flash" not in n), ("preview" in n), n), reverse=False)
            STATE["models"] = names or ["gemini-2.5-flash-preview-tts", "gemini-2.5-pro-preview-tts"]
        except Exception as e:  # noqa: BLE001
            STATE["err"] = str(e)[:200]
            STATE["models"] = ["gemini-2.5-flash-preview-tts", "gemini-2.5-pro-preview-tts"]
    return STATE["models"]


def _pcm(text, voice, log):
    last = ""
    for model in models()[:3]:
        for intento in range(2):
            try:
                r = requests.post(f"{API}/models/{model}:generateContent", timeout=180,
                                  headers={"x-goog-api-key": _key(), "content-type": "application/json"},
                                  json={"contents": [{"parts": [{"text": text}]}],
                                        "generationConfig": {"responseModalities": ["AUDIO"],
                                                             "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}},
                                                                              **({} if STATE.get("sin_lang") else {"languageCode": "es-ES"})}}})
                if r.status_code == 400 and not STATE.get("sin_lang") and "language" in r.text.lower():
                    STATE["sin_lang"] = True  # el modelo no acepta fijar el idioma: se repite sin él
                    continue
                if r.status_code in (429, 500, 502, 503, 504):
                    last = f"{model}: HTTP {r.status_code}"
                    time.sleep(8 + 8 * intento)
                    continue
                if r.status_code in (401, 403):
                    STATE["off"] = True
                    raise RuntimeError(f"clave rechazada ({r.status_code})")
                if r.status_code == 404:
                    last = f"{model}: no existe"
                    break
                r.raise_for_status()
                parts = r.json()["candidates"][0]["content"]["parts"]
                data = next(p["inlineData"]["data"] for p in parts if p.get("inlineData"))
                return base64.b64decode(data), model
            except (KeyError, IndexError, StopIteration) as e:
                last = f"{model}: respuesta sin audio ({e})"
                break
            except requests.RequestException as e:
                last = f"{model}: {str(e)[:120]}"
    raise RuntimeError(last or "sin respuesta")


def _silences(wav):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(wav), "-af", "silencedetect=noise=-38dB:d=0.28", "-f", "null", "-"],
                       capture_output=True, text=True)
    st, out = None, []
    for line in r.stderr.splitlines():
        m = re.search(r"silence_start: ([\d.]+)", line)
        if m:
            st = float(m.group(1))
        m = re.search(r"silence_end: ([\d.]+)", line)
        if m and st is not None:
            out.append((st, float(m.group(1))))
            st = None
    return out


def _cortes(sil, frases, total):
    """Dónde acaba cada frase: no basta con las pausas más largas (una coma larga partiría una frase y los subtítulos
    irían desfasados). Se calcula dónde debería caer cada final por la longitud del texto y se elige, en orden,
    la pausa más cercana a cada uno, prefiriendo las pausas largas (programación dinámica)."""
    n = len(frases)
    peso = [len(re.sub(r"\W", "", f)) + 6 for f in frases]  # letras + algo por la pausa
    tot = sum(peso)
    esperado, acc = [], 0
    for w in peso[:-1]:
        acc += w
        esperado.append(total * acc / tot)
    mids = [((a + b) / 2, b - a) for a, b in sil]
    m = len(mids)
    INF = float("inf")
    cost = [[INF] * m for _ in range(n - 1)]
    back = [[-1] * m for _ in range(n - 1)]
    for i in range(m):
        cost[0][i] = abs(mids[i][0] - esperado[0]) - 1.5 * mids[i][1]
    for j in range(1, n - 1):
        best, bi = INF, -1
        for i in range(m):
            if i > 0 and cost[j - 1][i - 1] < best:
                best, bi = cost[j - 1][i - 1], i - 1
            if bi >= 0:
                cost[j][i] = best + abs(mids[i][0] - esperado[j]) - 1.5 * mids[i][1]
                back[j][i] = bi
    i = min(range(m), key=lambda x: cost[n - 2][x])
    sel = []
    for j in range(n - 2, -1, -1):
        sel.append(sil[i])
        i = back[j][i]
    return sorted(sel)


def _dur(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
                       capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def _words(text, dur):
    ws = [w for w in re.split(r"\s+", text.strip()) if w]
    if not ws:
        return []
    weight = [len(re.sub(r"\W", "", w)) + 2 for w in ws]
    tot, t, out = sum(weight), 0.0, []
    for w, k in zip(ws, weight):
        d = dur * k / tot
        out.append((round(t, 3), round(d, 3), w))
        t += d
    return out


def _tempo(rate):
    try:
        pct = float(str(rate).replace("%", ""))
    except ValueError:
        pct = 0.0
    return max(0.92, min(1.12, 1 + pct / 100 * 0.6))  # Gemini ya habla a buen ritmo: el ajuste es más suave


def _hablado(t):
    """Cómo se dice la marca: LAPRIQ se dice «Lápric» (en pantalla se sigue escribiendo LAPRIQ)."""
    return re.sub(r"\bLAPRIQ\b", "Lápric", t, flags=re.I)


def _norm(t):
    import unicodedata
    t = re.sub(r"\bl[aá]?\s?pri[ckq]+u?e?\b", "lapriq", str(t), flags=re.I)  # la transcripción lo escribe de varias formas
    t = unicodedata.normalize("NFD", str(t).lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.findall(r"[a-zñ0-9]+", t)


def _dice_lo_escrito(wav, guion, log):
    """Transcribe la toma con un modelo de texto de Gemini y comprueba que dice el guion en español: si ha leído en
    inglés (o traducido) casi no coinciden las palabras. Si la comprobación no se puede hacer, no bloquea."""
    try:
        r = requests.get(f"{API}/models", params={"pageSize": 200}, headers={"x-goog-api-key": _key()}, timeout=30)
        ids = [m["name"].split("/")[-1] for m in r.json().get("models", [])
               if "flash" in m["name"] and "generateContent" in m.get("supportedGenerationMethods", ["generateContent"])
               and not any(b in m["name"] for b in ("tts", "image", "live", "audio", "embedding"))]
        ids.sort(key=lambda m: ("lite" in m, "preview" in m, [-int(x) for x in re.findall(r"\d+", m)]))  # los más nuevos primero
        mp3 = Path(wav).with_suffix(".chk.mp3")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-ac", "1", "-b:a", "48k", str(mp3)], check=True)
        audio = base64.b64encode(mp3.read_bytes()).decode()
        mp3.unlink()
        for model in (ids[:6] * 2)[:8]:  # segunda vuelta por si estaban saturados (503)
            rr = requests.post(f"{API}/models/{model}:generateContent", timeout=90,
                               headers={"x-goog-api-key": _key(), "content-type": "application/json"},
                               json={"contents": [{"parts": [
                                   {"text": "Transcribe this audio word by word, exactly in the language that is spoken (do not translate). "
                                            "Reply only with the transcription."},
                                   {"inlineData": {"mimeType": "audio/mpeg", "data": audio}}]}],
                                   "generationConfig": {"temperature": 0}})
            if rr.status_code != 200:
                continue
            txt = "".join(p.get("text", "") for p in rr.json()["candidates"][0]["content"]["parts"])
            esperado, lista_oido = _norm(guion), _norm(txt)
            oido = set(lista_oido)
            if not esperado:
                return True
            ok = sum(1 for w in esperado if w in oido) / len(esperado)
            # al revés también: Gemini a veces se inventa frases enteras antes o después del guion
            # («Recuerda darle color a la parte de abajo…», «Punto 1… Punto 2…») y con eso la toma sigue diciendo el guion
            sobran = [w for w in lista_oido if w not in set(esperado)]
            # lo que más se nota es al empezar («Recuerda, …», «Read aloud…»): ahí no se tolera ni una palabra de más
            delante = next((k for k, w in enumerate(lista_oido) if w in set(esperado[:3])), len(lista_oido))
            mucho = len(sobran) > max(3, 0.15 * len(esperado)) or delante > 0
            if ok < 0.6 or mucho:
                log(f"    🔎 Transcripción: «{txt[:140]}» ({ok:.0%} del guion, {len(sobran)} palabras de más)")
            return ok >= 0.6 and not mucho
        log("    (no pude escuchar la toma: ningún modelo respondió; no se da por buena)")
        return False  # mejor otra toma u otra voz que publicar sin escuchar (se colaron instrucciones leídas en voz alta)
    except Exception as e:  # noqa: BLE001
        log(f"    (no pude comprobar el idioma de la voz: {str(e)[:80]})")
    return True


def _fin_util(wav, total):
    """Gemini a veces añade al final de la toma un chasquido o un «ts ts» corto y muy fuerte (más que la propia voz).
    Si el último trozo con sonido dura menos de 0,45 s, va detrás de una pausa y satura o suena mucho más fuerte
    que la voz, es ese ruido: la toma termina en la pausa."""
    import array
    import wave
    try:
        w = wave.open(str(wav))
        sr, n = w.getframerate(), w.getnframes()
        a = array.array("h", w.readframes(n))
    except Exception:  # noqa: BLE001
        return total
    hop = max(1, int(sr * 0.02))
    rms = []
    for i in range(0, len(a), hop):
        seg = a[i:i + hop]
        rms.append((sum(x * x for x in seg) / max(1, len(seg))) ** 0.5)
    if len(rms) < 30:
        return total
    sm = [sum(rms[max(0, i - 1):i + 2]) / len(rms[max(0, i - 1):i + 2]) for i in range(len(rms))]  # media de 60 ms
    habla = sorted(sm)[len(sm) * 3 // 4] or 1
    on = [v > max(400, habla * 0.18) for v in sm]
    if not any(on):
        return total
    last = max(i for i, v in enumerate(on) if v)
    k = last
    while k >= 0 and on[k]:
        k -= 1
    ini = k + 1
    j = k
    while j >= 0 and not on[j]:
        j -= 1
    hueco, trozo = (k - j) * 0.02, (last - ini + 1) * 0.02
    pico = max((abs(x) for x in a[ini * hop:(last + 1) * hop]), default=0)
    fuerte = pico >= 31000 or max(sm[ini:last + 1]) > 1.6 * habla
    if j >= 0 and hueco >= 0.06 and trozo <= 0.45 and fuerte:
        return min(total, (j + 1) * 0.02 + 0.06)
    return total

def lines(texts, gender, ritmo, outdir, log=print):
    """Devuelve [(ruta_mp3, palabras)] (una por frase; None si la frase está vacía) o lanza excepción."""
    if not _key() or STATE["off"]:
        raise RuntimeError("Gemini no disponible")
    idx = [k for k, t in enumerate(texts) if str(t).strip()]
    if not idx:
        return [None] * len(texts)
    voice = VOCES.get(gender, VOCES["mujer"])
    guion = "\n".join(_hablado(texts[k].strip()) for k in idx)
    words_n = len(guion.split())
    regla = "Speak only in Spanish from Spain: every single word in Spanish, never in English, never translate"
    # dirección y texto bien separados (formato de la guía de Gemini TTS): si no, a veces lee la dirección en voz alta
    # o se inventa una entradilla («Recuerda, …»)
    nota = (f"## DIRECTOR'S NOTES\nStyle: {ESTILO.get(ritmo, ESTILO['normal'])}, natural accent from Spain, brief pauses between lines. "
            f"{regla}. Read the transcript exactly as written: do not add, skip or change any word, and never read these notes.\n\n#### TRANSCRIPT\n")
    # primero el texto solo (el idioma va en languageCode es-ES): sin dirección no hay nada que leer de más
    prompts = [guion, nota + guion, f"Say in Spanish from Spain ({regla}):\n" + guion]
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    wav = outdir / "gemini_full.wav"
    for prompt in prompts:
        pcm, model = _pcm(prompt, voice, log)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", "-", str(wav)], input=pcm, check=True)
        total = _fin_util(wav, _dur(wav))
        # ~2,6 palabras por segundo + pausas: si dura mucho más, ha leído también la instrucción
        if total > words_n / 2.6 * 1.45 + 0.9 * len(idx) + 1.5:
            log(f"    ⚠ La voz de Gemini dura demasiado ({total:.0f} s para {words_n} palabras); repito con otra indicación")
            continue
        if not _dice_lo_escrito(wav, guion, log):
            log("    ⚠ La voz de Gemini no ha dicho el texto en español (p. ej. ha empezado en inglés); la repito")
            continue
        break
    else:
        raise RuntimeError("ninguna toma de Gemini ha salido bien (duración o idioma)")
    n = len(idx)
    sil = [s for s in _silences(wav) if s[0] > 0.2 and s[1] < total - 0.1]
    if len(sil) < n - 1:
        raise RuntimeError(f"no se pudieron separar las {n} frases ({len(sil) + 1} trozos)")
    cuts = _cortes(sil, [texts[k] for k in idx], total)
    bounds = [0.0] + [(a + b) / 2 for a, b in cuts] + [total]
    tempo = _tempo({"tranquilo": "-4%", "normal": "+8%", "energico": "+16%"}.get(ritmo, "+8%"))
    res = [None] * len(texts)
    for j, k in enumerate(idx):
        mp3 = outdir / f"gem_{k:02d}.mp3"
        af = ("silenceremove=start_periods=1:start_threshold=-40dB:start_silence=0.05,"
              "areverse,silenceremove=start_periods=1:start_threshold=-40dB:start_silence=0.08,areverse,"
              f"atempo={tempo:.3f}")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{bounds[j]:.3f}", "-to", f"{bounds[j + 1]:.3f}", "-i", str(wav),
                        "-af", af, "-ar", "44100", "-ac", "1", "-b:a", "160k", str(mp3)], check=True)
        res[k] = (mp3, _words(texts[k], _dur(mp3)))
    log(f"    🎙 Voz de Gemini «{voice}» ({model}): {n} frases en una sola toma de {total:.1f} s ({words_n} palabras)")
    return res

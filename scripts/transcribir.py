"""Escucha vídeos ya montados y escribe lo que dice la voz de verdad (para revisar historias y reels)."""
import base64
import subprocess
import sys
import tempfile
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).parent))
import predictor  # noqa: E402
import voz  # noqa: E402


def transcribir(video):
    with tempfile.TemporaryDirectory() as td:
        a = Path(td) / "a.mp3"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-vn", "-ac", "1", "-b:a", "48k", str(a)], check=True)
        data = base64.b64encode(a.read_bytes()).decode()
    for model in predictor._modelos()[:3]:
        r = requests.post(f"{voz.API}/models/{model}:generateContent", timeout=180,
                          headers={"x-goog-api-key": voz._key(), "content-type": "application/json"},
                          json={"contents": [{"parts": [{"text": "Transcribe la voz palabra por palabra, en el idioma en que se habla, sin traducir ni corregir nada. Si hay sonidos, sílabas sueltas o palabras que no se entienden o no tienen sentido, escríbelos tal cual entre [corchetes] con el segundo en que aparecen. Solo el texto."},
                                                        {"inlineData": {"mimeType": "audio/mpeg", "data": data}}]}],
                                "generationConfig": {"temperature": 0}})
        if r.status_code == 200:
            try:
                return "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"]).strip()
            except Exception:  # noqa: BLE001
                print("   ", model, str(r.json())[:300])
        else:
            print("   ", model, r.status_code, r.text[:200])
    return "(sin transcripción)"


if __name__ == "__main__":
    for p in sys.argv[1:]:
        print(f"\n=== {p}\n{transcribir(Path('docs') / p)}")

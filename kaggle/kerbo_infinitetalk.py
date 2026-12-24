# Se ejecuta EN KAGGLE (GPU gratuita): Kerbo habla con InfiniteTalk (Wan 2.1) en ComfyUI, sin interfaz.
# La imagen y la voz llegan incrustadas al final de este archivo (las escribe scripts/kerbo_kaggle.py al subirlo).
DATA_B64 = "__KERBO_DATA__"
import base64, json, math, os, subprocess, sys, time, urllib.request, wave
from pathlib import Path

W = Path("/kaggle/working"); C = Path("/kaggle/temp/ComfyUI") if Path("/kaggle/temp").exists() else Path("/tmp/ComfyUI")
DATA = json.loads(base64.b64decode(DATA_B64))
def sh(c): print("$", c, flush=True); subprocess.run(c, shell=True, check=True)

if not C.exists():
    sh(f"git clone -q --depth 1 https://github.com/comfyanonymous/ComfyUI {C}")
    sh(f"cd {C} && pip install -q -r requirements.txt 2>&1 | tail -2")
RP = "https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/"
MODELOS = {
    "diffusion_models/wan2.1_i2v_480p_14B_fp8_scaled.safetensors": RP + "diffusion_models/wan2.1_i2v_480p_14B_fp8_scaled.safetensors",
    "text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors": RP + "text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors",
    "vae/wan_2.1_vae.safetensors": RP + "vae/wan_2.1_vae.safetensors",
    "model_patches/wan2.1_infiniteTalk_single_fp16.safetensors": RP + "model_patches/wan2.1_infiniteTalk_single_fp16.safetensors",
    "audio_encoders/wav2vec2-chinese-base_fp16.safetensors": "https://huggingface.co/Kijai/wav2vec2_safetensors/resolve/main/wav2vec2-chinese-base_fp16.safetensors",
    "loras/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors":
        "https://huggingface.co/Kijai/WanVideo_comfy/resolve/main/Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors",
}
for rel, url in MODELOS.items():
    dst = C / "models" / rel
    if not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        sh(f"wget -q -O '{dst}.part' '{url}' && mv '{dst}.part' '{dst}'")

inp = C / "input"; inp.mkdir(exist_ok=True)
(inp / "kerbo.jpg").write_bytes(base64.b64decode(DATA["img"]))
(inp / "voz.wav").write_bytes(base64.b64decode(DATA["wav"]))
with wave.open(str(inp / "voz.wav")) as w:
    dur = w.getnframes() / w.getframerate()
total = 4 * math.ceil((dur * 25 + 4) / 4) + 1  # 4n+1 fotogramas a 25 fps, un poco más que la voz
length = min(161, total)  # lo que cabe de una vez en la T4
# si la voz es más larga, se alarga en tramos de hasta 81 fotogramas que siguen el movimiento de los 9 últimos
tramos, hecho = [], length
while hecho < total and len(tramos) < 3:
    n = min(81, max(33, 4 * math.ceil((total - hecho + 9 - 1) / 4) + 1))
    tramos.append(n); hecho += n - 9
print("voz", round(dur, 2), "s → fotogramas", length, "+ tramos", tramos, flush=True)

srv = subprocess.Popen([sys.executable, "main.py", "--listen", "127.0.0.1", "--port", "8188", "--lowvram"], cwd=C)
for _ in range(180):
    try:
        urllib.request.urlopen("http://127.0.0.1:8188/system_stats", timeout=5); break
    except Exception:
        time.sleep(2)

P = DATA.get("prompt", "A cartoon young man talks to the camera, natural lip movement, friendly expression.")
g = {
    "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.1_i2v_480p_14B_fp8_scaled.safetensors", "weight_dtype": "default"}},
    "2": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["1", 0], "lora_name": "lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors", "strength_model": 1.0}},
    "3": {"class_type": "CLIPLoader", "inputs": {"clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "type": "wan", "device": "default"}},
    "4": {"class_type": "VAELoader", "inputs": {"vae_name": "wan_2.1_vae.safetensors"}},
    "5": {"class_type": "ModelPatchLoader", "inputs": {"name": "wan2.1_infiniteTalk_single_fp16.safetensors"}},
    "6": {"class_type": "AudioEncoderLoader", "inputs": {"audio_encoder_name": "wav2vec2-chinese-base_fp16.safetensors"}},
    "7": {"class_type": "LoadAudio", "inputs": {"audio": "voz.wav"}},
    "8": {"class_type": "AudioEncoderEncode", "inputs": {"audio_encoder": ["6", 0], "audio": ["7", 0]}},
    "9": {"class_type": "LoadImage", "inputs": {"image": "kerbo.jpg"}},
    "10": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["3", 0], "text": P}},
    "11": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["10", 0]}},
    "12": {"class_type": "WanInfiniteTalkToVideo", "inputs": {
        "model": ["2", 0], "model_patch": ["5", 0], "positive": ["10", 0], "negative": ["11", 0], "vae": ["4", 0],
        "audio_encoder_output_1": ["8", 0], "start_image": ["9", 0], "mode": "single_speaker",
        "width": DATA.get("w", 480), "height": DATA.get("h", 832), "length": length, "motion_frame_count": 9, "audio_scale": 1.0}},
    "13": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
    "14": {"class_type": "CFGGuider", "inputs": {"model": ["12", 0], "positive": ["12", 1], "negative": ["12", 2], "cfg": 1.0}},
    "15": {"class_type": "BasicScheduler", "inputs": {"model": ["12", 0], "scheduler": "normal", "steps": 6, "denoise": 1.0}},
    "16": {"class_type": "RandomNoise", "inputs": {"noise_seed": 7}},
    "17": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["16", 0], "guider": ["14", 0], "sampler": ["13", 0], "sigmas": ["15", 0], "latent_image": ["12", 3]}},
    "18": {"class_type": "VAEDecode", "inputs": {"samples": ["17", 0], "vae": ["4", 0]}},
}
fotos = ["18", 0]
for i, n in enumerate(tramos):  # alargar: cada tramo continúa desde los últimos fotogramas del anterior
    b = 100 + i * 10
    g.update({
        f"{b}": {"class_type": "WanInfiniteTalkToVideo", "inputs": {
            "model": ["2", 0], "model_patch": ["5", 0], "positive": ["10", 0], "negative": ["11", 0], "vae": ["4", 0],
            "audio_encoder_output_1": ["8", 0], "start_image": ["9", 0], "mode": "single_speaker", "previous_frames": fotos,
            "width": DATA.get("w", 480), "height": DATA.get("h", 832), "length": n, "motion_frame_count": 9, "audio_scale": 1.0}},
        f"{b+1}": {"class_type": "CFGGuider", "inputs": {"model": [f"{b}", 0], "positive": [f"{b}", 1], "negative": [f"{b}", 2], "cfg": 1.0}},
        f"{b+2}": {"class_type": "BasicScheduler", "inputs": {"model": [f"{b}", 0], "scheduler": "normal", "steps": 6, "denoise": 1.0}},
        f"{b+3}": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["16", 0], "guider": [f"{b+1}", 0], "sampler": ["13", 0], "sigmas": [f"{b+2}", 0], "latent_image": [f"{b}", 3]}},
        f"{b+4}": {"class_type": "VAEDecode", "inputs": {"samples": [f"{b+3}", 0], "vae": ["4", 0]}},
        f"{b+5}": {"class_type": "ImageFromBatch", "inputs": {"image": [f"{b+4}", 0], "batch_index": [f"{b}", 4], "length": 4096}},
        f"{b+6}": {"class_type": "ImageBatch", "inputs": {"image1": fotos, "image2": [f"{b+5}", 0]}},
    })
    fotos = [f"{b+6}", 0]
g.update({
    "19": {"class_type": "CreateVideo", "inputs": {"images": fotos, "audio": ["7", 0], "fps": 25}},
    "20": {"class_type": "SaveVideo", "inputs": {"video": ["19", 0], "filename_prefix": "kerbo", "format": "mp4", "codec": "h264"}},
})
req = urllib.request.Request("http://127.0.0.1:8188/prompt", data=json.dumps({"prompt": g}).encode(), headers={"Content-Type": "application/json"})
try:
    pid = json.loads(urllib.request.urlopen(req).read())["prompt_id"]
except urllib.error.HTTPError as e:
    print("ComfyUI rechaza el flujo:", e.read().decode()[:3000], flush=True); srv.kill(); sys.exit(1)
t0 = time.time()
while time.time() - t0 < 3 * 3600:
    h = json.loads(urllib.request.urlopen(f"http://127.0.0.1:8188/history/{pid}").read())
    if pid in h:
        st = h[pid].get("status", {})
        if st.get("status_str") == "error":
            print("ERROR:", json.dumps(st)[:3000], flush=True); srv.kill(); sys.exit(1)
        for out in h[pid].get("outputs", {}).values():
            for k in ("images", "videos", "gifs"):
                for f in out.get(k, []) or []:
                    src = C / "output" / f.get("subfolder", "") / f["filename"]
                    if src.suffix == ".mp4":
                        sh(f"cp '{src}' {W}/kerbo.mp4")
                        print(f"HECHO en {time.time() - t0:.0f} s", flush=True); srv.kill(); sys.exit(0)
    time.sleep(10)
print("Tiempo agotado", flush=True); srv.kill(); sys.exit(1)

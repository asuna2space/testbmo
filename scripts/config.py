import json
import os
from pathlib import Path

BASE_DIR = Path(os.environ.get("BMO_HOME", Path(__file__).resolve().parent.parent))

DEFAULTS = {
    "server_url": "http://127.0.0.1:8080",
    "face_host": "127.0.0.1",
    "face_port": 8765,
    "llama_model_path": "models/qwen2.5-0.5b-instruct-q4_k_m.gguf",
    "whisper_bin": "bin/whisper/whisper-cli.exe",
    "whisper_model_path": "models/ggml-tiny.en.bin",
    "piper_bin": "bin/piper/piper.exe",
    "piper_voice_path": "models/piper/en_GB-alan-low.onnx",
    "voice_name": "en_GB-alan-low",
    "pitch_factor": 1.12,
    "sim_tps": 3.0,
    "max_reply_tokens": 60,
    "max_prompt_tokens": 600,
    "temperature": 0.5,
    "silence_ms": 800,
    "max_record_s": 8,
    "min_speech_ms": 400,
    "vad_min_rms": 300,
    "mem_available_min_mb": 250,
    "mem_warn_mb": 1100,
    "tts_keep_loaded": False,
    "log_max_bytes": 524288,
    "log_backup_count": 3,
    "turns_max_rows": 2000,
    "gpio_pins": {
        "talk": 5,
        "stop": 6,
        "sleep": 12,
        "vol_up": 13,
        "vol_down": 16,
        "face_prev": 20,
        "face_next": 26,
    },
}


def load_config(config_path: Path | None = None) -> dict:
    cfg = dict(DEFAULTS)
    path = config_path or (BASE_DIR / "config.json")
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cfg.update(data)
        except Exception:
            pass

    # Environment variable overrides (BMO_*)
    if os.environ.get("BMO_URL"):
        cfg["server_url"] = os.environ["BMO_URL"]
    if os.environ.get("BMO_SIM_TPS"):
        try:
            cfg["sim_tps"] = float(os.environ["BMO_SIM_TPS"])
        except ValueError:
            pass
    if os.environ.get("BMO_PITCH"):
        try:
            cfg["pitch_factor"] = float(os.environ["BMO_PITCH"])
        except ValueError:
            pass
    if os.environ.get("BMO_VOICE"):
        cfg["voice_name"] = os.environ["BMO_VOICE"]

    return cfg


def resolve_path(rel_or_abs: str) -> Path:
    p = Path(rel_or_abs)
    return p if p.is_absolute() else (BASE_DIR / p)

import hashlib
import os
from pathlib import Path
import re
import subprocess
import time
import wave

try:
    from piper import PiperVoice
except ImportError:
    PiperVoice = None

from config import BASE_DIR, resolve_path
from audio_io import get_wav_duration


def sanitize(text: str) -> str:
    # Remove control chars and non-BMP emojis, limit to 300 chars
    cleaned = "".join(ch for ch in text if ch >= " " and ord(ch) <= 0xFFFF)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:300]


def pitch_shift(wav_path: Path, factor: float) -> None:
    """Shift pitch by modifying sample rate in WAV header only (no DSP)."""
    if abs(factor - 1.0) < 1e-3 or not wav_path.exists():
        return
    with wave.open(str(wav_path), "rb") as rf:
        params = rf.getparams()
        frames = rf.readframes(params.nframes)
    new_rate = max(8000, int(params.framerate * factor))
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(params.nchannels)
        wf.setsampwidth(params.sampwidth)
        wf.setframerate(new_rate)
        wf.writeframes(frames)


class PiperTTS:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.piper_bin = resolve_path(cfg.get("piper_bin", "bin/piper/piper.exe"))
        self.voice_path = resolve_path(cfg.get("piper_voice_path", "models/piper/en_GB-alan-low.onnx"))
        self.voice_name = cfg.get("voice_name", "en_GB-alan-low")
        self.pitch = float(cfg.get("pitch_factor", 1.12))
        self.cache_dir = BASE_DIR / "cache_tts"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._proc: subprocess.Popen | None = None
        self._voice = None

    def _cache_key(self, text: str) -> str:
        raw = f"{self.voice_name}|{self.pitch:.2f}|{text}".encode("utf-8")
        return hashlib.sha1(raw).hexdigest()

    def _prune_cache(self):
        files = sorted(self.cache_dir.glob("*.wav"), key=lambda p: p.stat().st_mtime)
        while len(files) > 60 or sum(f.stat().st_size for f in files) > 20 * 1024 * 1024:
            if not files:
                break
            oldest = files.pop(0)
            try:
                oldest.unlink()
            except Exception:
                pass

    def kill(self):
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except Exception:
                pass

    def synth(self, text: str) -> tuple[Path | None, float]:
        clean = sanitize(text)
        if not clean or not self.voice_path.exists():
            return None, 0.0

        key = self._cache_key(clean)
        out_wav = self.cache_dir / f"{key}.wav"
        if out_wav.exists() and out_wav.stat().st_size > 44:
            return out_wav, 0.0

        t0 = time.perf_counter()
        if PiperVoice is not None:
            if self._voice is None:
                self._voice = PiperVoice.load(str(self.voice_path))
            with wave.open(str(out_wav), "wb") as wf:
                self._voice.synthesize_wav(clean, wf)
        elif self.piper_bin.exists():
            self._proc = subprocess.Popen(
                [str(self.piper_bin), "-m", str(self.voice_path), "-f", str(out_wav)],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                self._proc.communicate(input=clean.encode("utf-8"), timeout=30)
            except subprocess.TimeoutExpired:
                self.kill()
                return None, 0.0
            finally:
                self._proc = None
        else:
            return None, 0.0

        if not out_wav.exists() or out_wav.stat().st_size <= 44:
            return None, 0.0

        pitch_shift(out_wav, self.pitch)
        gen_s = time.perf_counter() - t0
        dur_s = get_wav_duration(out_wav)
        rtf = gen_s / dur_s if dur_s > 0 else 0.0
        self._prune_cache()
        return out_wav, rtf

import array
import math
import os
import platform
import subprocess
import threading
import time
import wave
from pathlib import Path

IS_WINDOWS = platform.system() == "Windows"
if IS_WINDOWS:
    import winsound

try:
    import sounddevice as sd
except ImportError:
    sd = None

SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH = 2  # 16-bit


def compute_rms(pcm_bytes: bytes) -> float:
    """Compute RMS energy of 16-bit signed PCM bytes without numpy."""
    if len(pcm_bytes) < 2:
        return 0.0
    samples = array.array("h")
    samples.frombytes(pcm_bytes[: len(pcm_bytes) - (len(pcm_bytes) % 2)])
    if not samples:
        return 0.0
    sq_sum = sum(s * s for s in samples)
    return math.sqrt(sq_sum / len(samples))


def get_wav_duration(wav_path: Path) -> float:
    try:
        with wave.open(str(wav_path), "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate()
            return frames / float(rate) if rate > 0 else 0.0
    except Exception:
        return 0.0


def save_wav(pcm_bytes: bytes, out_path: Path, rate: int = SAMPLE_RATE) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(rate)
        wf.writeframes(pcm_bytes)
    return out_path


class AudioIO:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self._play_lock = threading.Lock()
        self._play_proc: subprocess.Popen | None = None
        self._stop_play_event = threading.Event()

    def play(self, wav_path: Path) -> None:
        wav_path = Path(wav_path)
        if not wav_path.exists():
            return
        self._stop_play_event.clear()
        dur = get_wav_duration(wav_path)

        if IS_WINDOWS:
            with self._play_lock:
                winsound.PlaySound(str(wav_path), winsound.SND_FILENAME | winsound.SND_ASYNC)
            end_t = time.monotonic() + dur + 0.05
            while time.monotonic() < end_t:
                if self._stop_play_event.is_set():
                    winsound.PlaySound(None, winsound.SND_PURGE)
                    break
                time.sleep(0.05)
        else:
            with self._play_lock:
                self._play_proc = subprocess.Popen(
                    ["aplay", "-q", str(wav_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            while self._play_proc and self._play_proc.poll() is None:
                if self._stop_play_event.is_set():
                    self._play_proc.terminate()
                    break
                time.sleep(0.05)
            self._play_proc = None

    def stop_playback(self) -> None:
        self._stop_play_event.set()
        if IS_WINDOWS:
            try:
                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:
                pass
        elif self._play_proc and self._play_proc.poll() is None:
            try:
                self._play_proc.terminate()
            except Exception:
                pass

    def mic_available(self) -> bool:
        if IS_WINDOWS:
            return sd is not None
        return True  # arecord on Linux

    def record(self, out_path: Path, stop_event: threading.Event | None = None) -> tuple[Path | None, list[float]]:
        """
        Record 16kHz mono 16-bit PCM with energy VAD.
        Returns (wav_path or None if too short/no mic, list of RMS values).
        """
        silence_ms = self.cfg.get("silence_ms", 800)
        max_record_s = self.cfg.get("max_record_s", 8)
        min_speech_ms = self.cfg.get("min_speech_ms", 400)
        vad_min_rms = self.cfg.get("vad_min_rms", 300)

        chunk_ms = 50
        chunk_frames = int(SAMPLE_RATE * chunk_ms / 1000)
        calib_chunks = int(500 / chunk_ms)  # 0.5s noise floor
        silence_limit = int(silence_ms / chunk_ms)
        max_chunks = int((max_record_s * 1000) / chunk_ms)
        min_speech_chunks = int(min_speech_ms / chunk_ms)

        rms_history: list[float] = []
        recorded_chunks: list[bytes] = []
        noise_samples: list[float] = []
        speech_started = False
        speech_chunks = 0
        silent_chunks = 0
        threshold = float(vad_min_rms)

        if IS_WINDOWS:
            if sd is None:
                return None, rms_history
            with sd.RawInputStream(samplerate=SAMPLE_RATE, channels=CHANNELS, dtype="int16", blocksize=chunk_frames) as stream:
                for idx in range(max_chunks):
                    if stop_event and stop_event.is_set():
                        break
                    data, _ = stream.read(chunk_frames)
                    raw = bytes(data)
                    rms = compute_rms(raw)
                    rms_history.append(rms)
                    if idx < calib_chunks:
                        noise_samples.append(rms)
                        if idx == calib_chunks - 1 and noise_samples:
                            floor = sum(noise_samples) / len(noise_samples)
                            threshold = max(3.0 * floor, float(vad_min_rms))
                        continue
                    if rms >= threshold:
                        speech_started = True
                        speech_chunks += 1
                        silent_chunks = 0
                        recorded_chunks.append(raw)
                    elif speech_started:
                        silent_chunks += 1
                        recorded_chunks.append(raw)
                        if silent_chunks >= silence_limit:
                            break
        else:
            proc = subprocess.Popen(
                ["arecord", "-q", "-f", "S16_LE", "-r", str(SAMPLE_RATE), "-c", "1", "-t", "raw"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            try:
                byte_len = chunk_frames * SAMPLE_WIDTH
                for idx in range(max_chunks):
                    if stop_event and stop_event.is_set():
                        break
                    raw = proc.stdout.read(byte_len) if proc.stdout else b""
                    if not raw:
                        break
                    rms = compute_rms(raw)
                    rms_history.append(rms)
                    if idx < calib_chunks:
                        noise_samples.append(rms)
                        if idx == calib_chunks - 1 and noise_samples:
                            floor = sum(noise_samples) / len(noise_samples)
                            threshold = max(3.0 * floor, float(vad_min_rms))
                        continue
                    if rms >= threshold:
                        speech_started = True
                        speech_chunks += 1
                        silent_chunks = 0
                        recorded_chunks.append(raw)
                    elif speech_started:
                        silent_chunks += 1
                        recorded_chunks.append(raw)
                        if silent_chunks >= silence_limit:
                            break
            finally:
                proc.terminate()

        if speech_chunks < min_speech_chunks or not recorded_chunks:
            return None, rms_history

        return save_wav(b"".join(recorded_chunks), out_path), rms_history

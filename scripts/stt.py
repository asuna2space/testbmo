from pathlib import Path
import re
import subprocess
import time

from config import resolve_path

_HALLUCINATIONS = {"you", "thank you", "thank you.", "thanks for watching"}


class WhisperSTT:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.bin_path = resolve_path(cfg.get("whisper_bin", "bin/whisper/whisper-cli.exe"))
        self.model_path = resolve_path(cfg.get("whisper_model_path", "models/ggml-tiny.en.bin"))
        self._proc: subprocess.Popen | None = None

    def kill(self):
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except Exception:
                pass

    def clean_output(self, raw: str) -> str:
        # Remove [BLANK_AUDIO], (music), [Music], etc.
        txt = re.sub(r"\[[^\]]*\]|\([^\)]*\)", " ", raw)
        txt = re.sub(r"\s+", " ", txt).strip()
        if len(txt) < 2 or txt.lower() in _HALLUCINATIONS:
            return ""
        return txt

    def transcribe(self, wav_path: Path) -> tuple[str, float]:
        if not self.bin_path.exists() or not self.model_path.exists() or not wav_path.exists():
            return "", 0.0
        t0 = time.perf_counter()
        self._proc = subprocess.Popen(
            [
                str(self.bin_path),
                "-m", str(self.model_path),
                "-f", str(wav_path),
                "-nt", "-np", "-t", "4", "-l", "en",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="ignore",
        )
        try:
            stdout, _ = self._proc.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            self.kill()
            return "", time.perf_counter() - t0
        finally:
            self._proc = None

        elapsed = time.perf_counter() - t0
        return self.clean_output(stdout or ""), elapsed

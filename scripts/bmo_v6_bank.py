import argparse
import csv
import ctypes
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import platform
import queue
import re
import signal
import sys
import threading
import time

from config import BASE_DIR, load_config
from audio_io import AudioIO
from buttons import ButtonController
import face_client
from llm_client import build_messages, stream_llm
import router_v6
from bank import AnswerBank

LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)


def setup_logger(cfg: dict) -> logging.Logger:
    logger = logging.getLogger("bmo_v6")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        fh = RotatingFileHandler(
            LOG_DIR / "bmo_v6.log",
            maxBytes=cfg.get("log_max_bytes", 524288),
            backupCount=cfg.get("log_backup_count", 3),
            encoding="utf-8",
        )
        fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        logger.addHandler(fh)
    return logger


def get_mem_available_mb() -> float | None:
    if platform.system() == "Linux":
        try:
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemAvailable:"):
                        return round(int(line.split()[1]) / 1024.0, 1)
        except Exception:
            return None
    elif platform.system() == "Windows":
        try:
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]
            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
            return round(stat.ullAvailPhys / (1024 * 1024), 1)
        except Exception:
            return None
    return None


def log_turn(cfg: dict, row: dict):
    csv_path = LOG_DIR / "turns_v6.csv"
    fields = ["question", "source", "stt_s", "ttft_s", "first_audio_s", "tokens_per_s", "tts_rtf", "mem_avail_mb"]
    rows = []
    if csv_path.exists():
        try:
            with open(csv_path, "r", encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
        except Exception:
            rows = []
    rows.append({k: row.get(k, "N/A") for k in fields})
    max_rows = cfg.get("turns_max_rows", 2000)
    if len(rows) > max_rows:
        rows = rows[-max_rows:]
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


class BMOAgent:
    def __init__(self, cfg: dict, args):
        self.cfg = cfg
        self.args = args
        self.logger = setup_logger(cfg)
        self.audio = AudioIO(cfg)
        self.state_name = "BOOT"
        self.history: list[dict] = []
        self.router_state = {"name": None}
        self.cancel_event = threading.Event()
        self.shutdown_event = threading.Event()
        self.counts = {"code": 0, "bank": 0, "cache": 0, "llm": 0}
        self.bank = AnswerBank()
        self.cache: dict[str, str] = {}
        self.stt = None
        self.tts = None
        self.mem_warned = False

        if not args.fake:
            try:
                from stt import WhisperSTT
                self.stt = WhisperSTT(cfg)
            except Exception as exc:
                self.logger.warning(f"STT unavailable: {exc}")
            if args.speak or not args.text:
                try:
                    from tts import PiperTTS
                    self.tts = PiperTTS(cfg)
                except Exception as exc:
                    self.logger.warning(f"TTS unavailable: {exc}")

        self.buttons = ButtonController(
            cfg.get("gpio_pins", {}),
            {
                "stop": self.interrupt,
                "sleep": lambda: self.set_state("SLEEP"),
            },
        )
        self.set_state("IDLE")

    def set_state(self, new_state: str):
        self.state_name = new_state
        face_map = {
            "IDLE": "idle",
            "LISTENING": "listening",
            "TRANSCRIBING": "thinking",
            "THINKING": "thinking",
            "SPEAKING": "speaking",
            "SLEEP": "sleep",
            "ERROR": "error",
        }
        face_client.send(face_map.get(new_state, "idle"))

    def interrupt(self):
        self.cancel_event.set()
        self.audio.stop_playback()
        if self.stt:
            self.stt.kill()
        if self.tts:
            self.tts.kill()
        self.set_state("IDLE")

    def speak_text(self, text: str) -> float:
        if self.args.fake:
            print(f"[SPEAK-FAKE] {text}")
            return 0.0
        if self.tts and (self.args.speak or not self.args.text):
            wav_path, rtf = self.tts.synth(text)
            if wav_path:
                self.audio.play(wav_path)
            return rtf
        return 0.0

    def handle_text(self, user_text: str):
        self.cancel_event.clear()
        mem_mb = get_mem_available_mb()
        if mem_mb is not None and mem_mb < self.cfg.get("mem_available_min_mb", 250) and not self.mem_warned:
            self.mem_warned = True
            self.logger.warning(f"Low MemAvailable: {mem_mb} MB")

        self.set_state("THINKING")
        t0 = time.perf_counter()

        # 1. Router
        code_reply, action = router_v6.route_message(user_text, self.router_state)
        if code_reply is not None:
            self.counts["code"] += 1
            print(f"[code] {code_reply}")
            if action == "stop":
                self.interrupt()
            elif action == "sleep":
                self.set_state("SLEEP")
            elif any(w in user_text.lower() for w in ("hello", "hi", "thank", "مرحبا", "سلام")):
                face_client.send("happy")
            self.set_state("SPEAKING")
            rtf = self.speak_text(code_reply)
            log_turn(self.cfg, {
                "question": user_text, "source": "code", "stt_s": "N/A", "ttft_s": "N/A",
                "first_audio_s": f"{time.perf_counter()-t0:.3f}", "tokens_per_s": "N/A",
                "tts_rtf": f"{rtf:.2f}", "mem_avail_mb": mem_mb or "N/A",
            })
            if action != "sleep":
                self.set_state("IDLE")
            return

        # 1.5 Bank
        bank_reply, bank_status, bank_score = self.bank.lookup(user_text)
        if bank_reply is not None:
            self.counts["bank"] += 1
            print(f"[bank] ({bank_score:.2f}) {bank_reply}")
            self.set_state("SPEAKING")
            rtf = self.speak_text(bank_reply)
            log_turn(self.cfg, {
                "question": user_text, "source": "bank", "stt_s": "N/A", "ttft_s": "N/A",
                "first_audio_s": f"{time.perf_counter()-t0:.3f}", "tokens_per_s": "N/A",
                "tts_rtf": f"{rtf:.2f}", "mem_avail_mb": mem_mb or "N/A",
            })
            self.set_state("IDLE")
            return

        # 2. Fake LLM or Real LLM
        if self.args.fake:
            self.counts["llm"] += 1
            self.set_state("SPEAKING")
            reply = f"BMO heard: {user_text}. Let's play a game!"
            print(f"[llm-fake] {reply}")
            self.speak_text(reply)
            log_turn(self.cfg, {
                "question": user_text, "source": "llm", "stt_s": "N/A", "ttft_s": "0.010",
                "first_audio_s": f"{time.perf_counter()-t0:.3f}", "tokens_per_s": "100.0",
                "tts_rtf": "0.00", "mem_avail_mb": mem_mb or "N/A",
            })
            self.set_state("IDLE")
            return

        msgs = build_messages(user_text, self.history, self.router_state, self.cfg.get("max_prompt_tokens", 600))
        print("[llm] ", end="", flush=True)
        sent_q: queue.Queue[str | None] = queue.Queue()

        def tts_worker():
            while True:
                s = sent_q.get()
                if s is None or self.cancel_event.is_set():
                    break
                self.set_state("SPEAKING")
                self.speak_text(s)

        worker = threading.Thread(target=tts_worker, daemon=True)
        worker.start()

        try:
            res = stream_llm(
                self.cfg["server_url"],
                msgs,
                max_tokens=self.cfg.get("max_reply_tokens", 60),
                temperature=self.cfg.get("temperature", 0.5),
                on_first_token=lambda: self.set_state("SPEAKING"),
                on_token=lambda tok: print(tok, end="", flush=True),
                on_sentence=lambda s: sent_q.put(s),
                cancel_event=self.cancel_event,
            )
            print()
            self.counts["llm"] += 1
            self.history.extend([{"role": "user", "content": user_text}, {"role": "assistant", "content": res["reply"]}])
            self.history = self.history[-4:]
            log_turn(self.cfg, {
                "question": user_text, "source": "llm", "stt_s": "N/A",
                "ttft_s": f"{res['ttft']:.3f}" if res["ttft"] else "N/A",
                "first_audio_s": f"{time.perf_counter()-t0:.3f}",
                "tokens_per_s": f"{res['server_tps']:.1f}" if res["server_tps"] else "N/A",
                "tts_rtf": "N/A", "mem_avail_mb": mem_mb or "N/A",
            })
        except Exception as exc:
            self.set_state("ERROR")
            self.logger.error(f"LLM error: {exc}")
            print(f"\n[llm] ERROR: {exc}")
        finally:
            sent_q.put(None)
            worker.join(timeout=5)
            self.set_state("IDLE")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--text", action="store_true", help="Text input mode")
    parser.add_argument("--speak", action="store_true", help="Enable TTS in --text mode")
    parser.add_argument("--wav", type=str, help="Transcribe a WAV file")
    parser.add_argument("--headless", action="store_true", help="Headless mode (no stdin)")
    parser.add_argument("--fake", action="store_true", help="Fake STT/TTS/LLM for testing")
    parser.add_argument("--mic-test", action="store_true", help="Record 3s mic test")
    args = parser.parse_args()

    cfg = load_config()
    agent = BMOAgent(cfg, args)

    def _sigterm(signum, frame):
        agent.shutdown_event.set()
        agent.interrupt()

    signal.signal(signal.SIGTERM, _sigterm)

    if args.mic_test:
        if not agent.audio.mic_available():
            print("Mic not available (sounddevice missing). Marked as not tested.")
            return 0
        out = LOG_DIR / "mic_test.wav"
        wav, rms_list = agent.audio.record(out)
        print(f"Mic test: wav={wav}, rms_samples={len(rms_list)}, max_rms={max(rms_list) if rms_list else 0:.1f}")
        return 0

    if args.wav:
        if agent.stt:
            text, stt_s = agent.stt.transcribe(Path(args.wav))
            print(f"[stt] ({stt_s:.2f}s): {text}")
            if text:
                agent.handle_text(text)
        return 0

    if args.headless:
        agent.logger.info("Running in headless mode (waiting for SIGTERM)")
        while not agent.shutdown_event.is_set():
            time.sleep(0.5)
        agent.buttons.close()
        return 0

    print("BMO v6 ready! Type message, /stats, /help, or /quit.")
    while not agent.shutdown_event.is_set():
        try:
            line = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            continue
        if line.lower() in ("/quit", "exit", "quit"):
            break
        if line.lower() == "/stats":
            print(f"[stats] counts={agent.counts} | mem_avail_mb={get_mem_available_mb()}")
            continue
        if line.lower() == "/help":
            print("Commands: /stats, /help, /quit, or any question.")
            continue
        try:
            agent.handle_text(line)
        except KeyboardInterrupt:
            agent.interrupt()

    agent.buttons.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

# BMO — Offline Companion Robot for Autism & Communication Support

```text
  .-------------------------.
  |  .-------------------.  |
  |  |   ^           ^   |  |
  |  |         ◡         |  |
  |  |                   |  |
  |  '-------------------'  |
  |    [===]       (o)      |
  |   +  o  +     (   )     |
  |      +        [===]     |
  '-------------------------'
```

**BMO** is a 100% offline companion robot built to run locally on a **Raspberry Pi 4 (2GB RAM)**—zero internet, zero cloud dependencies. Designed with a human-first goal: supporting individuals on the autism spectrum or those with communication challenges through calm, short, and clear responses, paired with BMO's voice and animated face.

To keep latency low on constrained hardware, simple or routine prompts are handled directly in code (`router` and `bank`) without waiting on the language model, while open-ended or complex prompts route cleanly to `llama-server`.

---

## 1. Project Goal & Target Hardware
- **Goal:** A local, offline, cheerful BMO companion (from *Adventure Time*) for **people with communication difficulties** (simple, friendly, predictable, voice + animated face).
- **Final Target:** **Raspberry Pi 4 (2GB RAM)** running headless (`systemd`), with:
  - **Brain (LLM):** `llama.cpp` (`llama-server`) running `Qwen2.5-0.5B-Instruct-Q4_K_M.gguf` (~500 MB RAM).
  - **Ears (STT):** `whisper.cpp` (`whisper-cli`) running `ggml-tiny.en.bin` (~75 MB).
  - **Mouth (TTS):** `piper-tts` running `en_US-bemo-best-v3.onnx` (BMO's custom voice, `22050 Hz`, RTF ~0.36–0.46 on PC).
  - **Face:** `tkinter` 480×320 animated canvas (`bmo_face.py`, ~3.3 MB RAM) controlled via local UDP `127.0.0.1:8765`.
  - **Controls:** `gpiozero` buttons on Pi (BCM 5, 6, 12, 13, 16, 20, 26 — avoiding I2S 18/19/21 and SPI 7–11), keyboard simulation on PC.

## 2. Processing Pipeline ("Code Decides, AI Explains")
Every user input flows through:
1. **`router_v6.py` (`[code]`):** Instant regex/keyword rules (greetings, time/date, `ast`-safe math, timers, `my name is X` / `what is my name`, `stop`, `sleep`, `/face`). **0 LLM cost.**
2. **`bank.py` (`[bank]`):** Standard-library (`difflib` + Jaccard) matcher against `data/bmo_bank.json` with strict guards (numbers, negations, `my/your` pronouns, opposite verbs). Pre-rendered `.wav` files live in `cache_tts/`.
3. **`reply_cache.json` (`[cache]`):** Normalized-key cache for non-memory, non-joke/song queries.
4. **`llm_client.py` (`[llm]`):** Streaming SSE (`UTF-8`) to `http://127.0.0.1:8080/v1/chat/completions` with a fixed system prompt + 3 few-shot examples + last 2 exchanges. Sentences are split incrementally and sent to `tts.py` so speaking starts on the first completed sentence.

## 3. Repository Structure
- `config.json` & `scripts/config.py`: Central configuration + `BMO_*` env overrides.
- `scripts/bmo_v6.py` & `scripts/bmo_v6_bank.py`: Main state machine (`BOOT -> IDLE -> LISTENING -> TRANSCRIBING -> THINKING -> SPEAKING -> IDLE`, plus `SLEEP` & `ERROR`).
- `scripts/tts.py`: `PiperVoice.load()` wrapper + `cache_tts/` (SHA-1 key, max 60 files / 20 MB).
- `scripts/stt.py`: `whisper-cli` subprocess wrapper + hallucination filter.
- `scripts/audio_io.py`: Energy-based RMS VAD + `winsound` (Windows) / `aplay` & `arecord` (Linux).
- `scripts/bmo_face.py` & `scripts/face_client.py`: 12 FPS `tkinter` face + non-blocking UDP client.
- `pi_deploy_v6/`: `setup_pi.sh`, `bmo-llama.service`, `bmo-agent.service`, `asound.conf`, `PI_NOTES_V6.md`.

## 4. Suggested Optimizations for Next Iterations
1. **Lip-sync / Amplitude-driven mouth:** Modulate `mouth_open` in `bmo_face.py` from WAV RMS chunks instead of a fixed tick sine wave.
2. **Pre-render all Bank + Router phrases on Pi boot** using `scripts/prerender_bank.py`.
3. **Keep `--keep -1` on `llama-server`** so the system prompt + few-shot KV cache is never evicted.
4. **Accessibility:** Add simple emotion buttons / quick-phrase presets for users who prefer tapping over speaking.

---

## 5. Project Roadmap

### Stage 1: Software Optimization & Local LLM Benchmarking
هنايا نركزو على الـ **Optimization** وكيفاه نمشو الـ **Local Agent** بفعالية أكثر، ونجربو الأفكار فوق **Raspberry Pi**:
- نكثرو من الـ **Templates** (`router` و `bank`) اللي تتعاود بزاف باش تخدم كـ **Cache** سريع بلا ما نعيطو للـ LLM.
- نجربو **Qwen 3.5 0.8B**.
- نجربو **Qwen 2.5 0.5B** ونقارنو السرعة واستهلاك الـ RAM بيناتهم.

### Stage 2: Hardware Assembly & System Integration
نركبو الـ **Hardware** (الرازبيري، الشاشة، المايك، الباف، والأزرار) ونطبقو فيه الكود والأفكار تاعنا.
-فكرة ميني قيمز
### Stage 3: Enclosure 3D Printing, Agent Tuning & Field Testing
نطبعو الهيكل بالـ **3D Printing**، نزيدو نعدّلو ونضبطو سلوك الـ **Agent** باش يولي سلس، ونديرو بزاف **Tests** باش نتأكدو بلي يخدم بلا مشاكل.

---

## 6. Model Setup (Required)
> **Note:** Before running BMO, you must download at least one LLM model (`Qwen2.5-0.5B-Instruct` or `Qwen3.5-0.8B`) by running `download_models.bat` in the project root.

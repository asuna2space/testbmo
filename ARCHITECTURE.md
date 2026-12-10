# معمارية BMO v6

## 1. مخطط الوحدات (`scripts/`)
- `config.py` + `config.json`: الإعدادات الافتراضية وتجاوزات `BMO_*`.
- `router_v6.py`: توجيه الأوامر الفورية بالكود قبل الـ LLM.
- `audio_io.py`: تسجيل 16kHz مع VAD بالطاقة وتشغيل WAV قابل للمقاطعة.
- `stt.py`: غلاف `whisper-cli` (نموذج `ggml-tiny.en.bin`) مع تنظيف الهلوسات.
- `tts.py`: غلاف `piper` (صوت `en_GB-alan-low`) مع تعديل `pitch=1.12` وكاش `cache_tts/`.
- `llm_client.py`: بث SSE UTF-8 من `llama-server` على `127.0.0.1:8080`.
- `face_client.py` + `bmo_face.py`: إرسال حالات الوجه عبر UDP `127.0.0.1:8765`.
- `buttons.py`: أزرار GPIO على Pi ومحاكاة لوحة المفاتيح على PC.
- `bmo_v6.py`: آلة الحالات الرئيسية (`BOOT → IDLE → LISTENING → TRANSCRIBING → THINKING → SPEAKING → IDLE` + `SLEEP` و `ERROR`).

## 2. المراجع المستأنس بها
- `brenpoly/be-more-agent`: حلقة الحالات وتزامن الوجه.
- `Devcon324/ancilla`: المسارات السريعة بالكلمات المفتاحية قبل الـ LLM.
- `zhoupingjay/llm_voice_chatbot_rpi`: حلقة `microphone → whisper.cpp → LLM → Piper`.

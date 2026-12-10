# BMO على Raspberry Pi 4 (2GB) — ملاحظات

## 1) الأهم: ملفات bin\ نتاع Windows ما تخدمش على الـ Pi
`llama-server.exe` و`*.dll` للـ PC فقط. على الـ Pi لازم build لـ Linux arm64 من llama.cpp:
```bash
sudo apt install -y git cmake build-essential
git clone --depth 1 https://github.com/ggml-org/llama.cpp ~/llama.cpp
cd ~/llama.cpp
cmake -B build -DCMAKE_BUILD_TYPE=Release -DLLAMA_CURL=OFF   # شغّل zram قبل (setup_pi.sh)
cmake --build build --config Release -j2 --target llama-server  # -j2 بسبب 2GB رام
mkdir -p ~/bmo/bin ~/bmo/models ~/bmo/scripts ~/bmo/logs
cp build/bin/llama-server ~/bmo/bin/
```
(إذا اشتكى cmake من خيار، شوف `cmake -B build -LH | grep -i curl`. وتفقد أيضا صفحة releases إذا فيه build جاهز لـ Linux arm64.)
انقل الموديل `.gguf` + مجلد `scripts\` (router.py وchat_bmo_v5.py) إلى `~/bmo/`.

## 2) ترتيب العمل
1. `./setup_pi.sh` (يطلب تأكيد) ثم `./setup_pi.sh --check`.
2. ضع llama-server والموديل ثم: `sudo systemctl enable --now bmo-llama`
3. اختبر: `curl http://127.0.0.1:8080/health`
4. شغّل الدردشة يدويا: `cd ~/bmo/scripts && python3 chat_bmo_v5.py` (الحد 3 tok/s مطفي تلقائيا على Linux)
5. `bmo-agent.service` يبقى معطّل إلى أن يكون عندنا voice loop.

## 3) ميزانية الرام (تقدير، تحقق بـ `free -h`)
| المكوّن | تقريبا |
|---|---|
| Pi OS Lite | 150–250 MB |
| llama-server + Qwen2.5-0.5B Q4 (قيس على PC: ~510MB، مع -c 1024 أقل) | ~500 MB |
| Whisper tiny (لاحقا) | ~200 MB |
| Piper + Python (لاحقا) | ~250 MB |

## 4) ما يتفحص أول مرة
- `./setup_pi.sh --check` : رام، swap/zram، حرارة، وفك رموز `get_throttled`.
- `0x0` = ممتاز. `0x50005` = نقص كهرباء + throttling → غيّر المحول (5V/3A أصلي) وكابل أحسن.
- الحرارة فوق ~80°C تخفّض السرعة: لازم مشتت حراري (وأحسن مروحة) داخل علبة BMO المطبوعة.

## 5) ما غيّرناه عن النسخة الأولى ولماذا
- zram يتفعّل قبل ما نقفل swap الكارت (ما نبقاوش بلا swap).
- شلنا `gpu_mem=16`: مع تعريف الشاشة الحديث (KMS) ما يفيدش بزاف ويقدر يضر الكاميرا.
- governor=performance والـ overclock اختياريين (حرارة أكثر داخل علبة مقفولة).
- `Nice=-5` شلناه، و`MemoryMax` 900M → `MemoryHigh=800M` + `MemoryMax=1000M`.

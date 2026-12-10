# ملاحظات نشر BMO v6 على Raspberry Pi 4 (2GB RAM)

## 1. ترتيب التشغيل
1. تشغيل `./setup_pi.sh --check` ثم `./setup_pi.sh` بعد المراجعة.
2. إنشاء بيئة بايثون: `python3 -m venv --system-site-packages /home/pi/bmo/venv` (بسبب PEP 668 على Bookworm).
3. تنزيل ثنائيات ARM64 (`llama-server`، `whisper-cli`، و`piper_linux_aarch64.tar.gz`) ووضعها في `/home/pi/bmo/bin/`.
4. تفعيل الخدمتين: `sudo systemctl enable --now bmo-llama bmo-agent`.

## 2. ميزانية الذاكرة المتوقعة (~1.25 GB من أصل 2 GB)
- النظام: ~250 MB
- `llama-server`: ≤ 600 MB
- `bmo_v6.py`: ≤ 80 MB
- `bmo_face.py`: ≤ 60 MB
- `whisper-cli` أو `piper` (لا يعملان معًا): ≤ 250 MB

## 3. تنبيهات مهمة
- **مشكلة `glibc` / `Illegal instruction`:** إذا ظهرت عند تشغيل ثنائيات ARM64 الجاهزة، قد يلزم بناء `llama.cpp` أو `whisper.cpp` محليًا على الـ Pi.
- **ما لم يُختبر هنا:** Raspberry Pi 4 الفعلي، أزرار GPIO، مكبر الصوت MAX98357A (I2S)، وميكروفون الـ Pi.

# ملاحظات نشر BMO على Raspberry Pi 4 (2GB RAM)

## ميزانية الذاكرة المتوقعة (إجمالي ~1200 MB من أصل 2048 MB)
- **النظام (Raspberry Pi OS Lite):** ~250 MB
- **خادم LLM (`llama-server` + `Qwen2.5-0.5B-Q4_K_M`):** ~500 MB (مقيد بـ `MemoryMax=900M`)
- **Whisper (tiny):** ~200 MB
- **Piper TTS + Python Agent:** ~250 MB

## ترتيب التشغيل
1. تشغيل `bmo-llama.service` أولًا (يستغرق بضع ثوانٍ لتحميل الموديل على المنفذ `8080`).
2. تشغيل `bmo-agent.service` بعده تلقائيًا (`After=bmo-llama.service` و `Requires=bmo-llama.service`).

## أهم ما يُفحص أول مرة
- حالة الخدمات: `sudo systemctl status bmo-llama bmo-agent`
- استهلاك الرام: `free -h` و `zramctl`
- الحرارة والاختناق: `vcgencmd measure_temp` و `vcgencmd get_throttled` (يجب أن يكون `0x0`).

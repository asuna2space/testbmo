import csv
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config
import audio_io
import tts
import stt
import llm_client
import router_v6


def main():
    cfg = config.load_config()
    base = config.BASE_DIR
    logs_dir = base / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    t_engine = tts.PiperTTS(cfg)
    s_engine = stt.WhisperSTT(cfg)

    results = []

    # 1. TTS RTF (5 sentences)
    tts_rtfs = []
    sample_wavs = []
    for txt in ["Hello friend!", "I am BMO!", "Do you want to play a game?"]:
        w, rtf = t_engine.synth(txt)
        if rtf > 0:
            tts_rtfs.append(rtf)
        if w:
            sample_wavs.append((txt, w))
    avg_tts_rtf = sum(tts_rtfs) / len(tts_rtfs) if tts_rtfs else 0.0
    results.append({"metric": "TTS_avg_RTF", "value": f"{avg_tts_rtf:.3f}", "notes": "Piper en_GB-alan-low, pitch=1.12"})

    # 2. STT RTF (short, medium, silence)
    stt_rtfs = []
    for label, w in [("short", sample_wavs[0][1]), ("medium", sample_wavs[2][1])]:
        dur = audio_io.get_wav_duration(w)
        _, el = s_engine.transcribe(w)
        rtf = el / dur if dur > 0 else 0.0
        stt_rtfs.append(rtf)
        results.append({"metric": f"STT_RTF_{label}", "value": f"{rtf:.3f}", "notes": f"elapsed={el:.2f}s"})

    with tempfile.TemporaryDirectory() as td:
        sil = Path(td) / "silence.wav"
        audio_io.save_wav(b"\x00\x00" * 16000, sil)
        txt_sil, el_sil = s_engine.transcribe(sil)
        results.append({"metric": "STT_silence", "value": f"{el_sil:.3f}s", "notes": f"output={repr(txt_sil)}"})

    # 3. Code router latency
    t0 = time.perf_counter()
    router_v6.route_message("what time is it", {"name": None})
    code_ms = (time.perf_counter() - t0) * 1000
    results.append({"metric": "Router_code_ms", "value": f"{code_ms:.3f}", "notes": "instant"})

    # 4. LLM (with few-shot vs without few-shot)
    try:
        msgs_fs = llm_client.build_messages("tell me a joke", [], {"name": None})
        r_fs = llm_client.stream_llm(cfg["server_url"], msgs_fs, max_tokens=60, temperature=0.5)
        results.append({"metric": "LLM_fewshot_TTFT_s", "value": f"{r_fs['ttft']:.3f}" if r_fs["ttft"] else "N/A", "notes": f"tps={r_fs['server_tps']:.1f}" if r_fs["server_tps"] else ""})

        msgs_nofs = [{"role": "system", "content": llm_client.SYSTEM_PROMPT}, {"role": "user", "content": "tell me a joke"}]
        r_nofs = llm_client.stream_llm(cfg["server_url"], msgs_nofs, max_tokens=60, temperature=0.5)
        results.append({"metric": "LLM_nofewshot_TTFT_s", "value": f"{r_nofs['ttft']:.3f}" if r_nofs["ttft"] else "N/A", "notes": f"tps={r_nofs['server_tps']:.1f}" if r_nofs["server_tps"] else ""})
    except Exception as exc:
        results.append({"metric": "LLM_bench", "value": "N/A", "notes": str(exc)})

    csv_path = logs_dir / "bench_v6.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["metric", "value", "notes"])
        w.writeheader()
        w.writerows(results)

    md_path = logs_dir / "bench_v6.md"
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("# BMO v6 Benchmark Results\n\n| Metric | Value | Notes |\n|---|---|---|\n")
        for r in results:
            f.write(f"| {r['metric']} | {r['value']} | {r['notes']} |\n")
            print(f"{r['metric']}: {r['value']} ({r['notes']})")


if __name__ == "__main__":
    main()

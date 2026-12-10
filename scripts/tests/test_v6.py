import math
import os
from pathlib import Path
import struct
import sys
import tempfile
import time
import unittest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS_DIR))

import config
import audio_io
import llm_client
import router_v6


class TestBMOv6(unittest.TestCase):
    def test_config_load_and_env(self):
        os.environ["BMO_SIM_TPS"] = "4.5"
        cfg = config.load_config()
        self.assertEqual(cfg["sim_tps"], 4.5)
        self.assertEqual(cfg["server_url"], "http://127.0.0.1:8080")
        del os.environ["BMO_SIM_TPS"]

    def test_vad_rms_sine_and_silence(self):
        # 1600 samples of silence vs 1600 samples of 440Hz sine wave
        silence = b"\x00\x00" * 1600
        self.assertEqual(audio_io.compute_rms(silence), 0.0)

        sine_samples = [int(10000 * math.sin(2 * math.pi * 440 * i / 16000)) for i in range(1600)]
        sine_bytes = struct.pack("<" + "h" * len(sine_samples), *sine_samples)
        rms = audio_io.compute_rms(sine_bytes)
        self.assertGreater(rms, 6000.0)

        with tempfile.TemporaryDirectory() as td:
            wav_p = Path(td) / "test.wav"
            audio_io.save_wav(sine_bytes, wav_p)
            self.assertAlmostEqual(audio_io.get_wav_duration(wav_p), 0.1, places=2)

    def test_sentence_splitting(self):
        sents, rem = llm_client.split_sentences_incremental("Hello BMO! How are you? I am")
        self.assertEqual(sents, ["Hello BMO!", "How are you?"])
        self.assertEqual(rem, "I am")

    def test_router_and_9_pow_9_pow_9(self):
        state = {"name": None}
        t0 = time.perf_counter()
        rep, act = router_v6.route_message("9**9**9", state)
        dt = time.perf_counter() - t0
        self.assertLess(dt, 0.5)
        self.assertIsNone(rep)  # rejected by safe_math_eval, not hung

        rep2, act2 = router_v6.route_message("stop", state)
        self.assertEqual(act2, "stop")

        rep3, _ = router_v6.route_message("my name is Sam", state)
        self.assertEqual(state["user_name"], "Sam")
        rep4, _ = router_v6.route_message("what is my name", state)
        self.assertIn("Sam", rep4)


if __name__ == "__main__":
    unittest.main(verbosity=2)

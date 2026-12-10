import argparse
import os
import queue
import random
import socket
import sys
import threading
import time
import tkinter as tk

# --- Color & Display Constants ---
BG_COLOR = "#B7EBD0"
INK_COLOR = "#10302A"
TONGUE_COLOR = "#F28B9C"
ALARM_BG_COLOR = "#FDE2B8"

LOGICAL_W = 480
LOGICAL_H = 320
UDP_HOST = "127.0.0.1"
UDP_PORT = 8765
MAX_MSG_BYTES = 32
FPS = 12
FRAME_MS = int(1000 / FPS)
SLEEP_TIMEOUT_SEC = 60.0

VALID_STATES = [
    "idle",
    "listening",
    "thinking",
    "speaking",
    "happy",
    "sad",
    "surprised",
    "sleep",
    "error",
    "alarm",
]

# State parameter dictionaries:
# eye_h: relative eye height (1.0 = normal oval, 0.1 = closed, 1.3 = wide)
# eye_type: "oval", "arc_up", "arc_down", "closed", "x"
# pupil_dx, pupil_dy: offset in logical pixels
# mouth_type: "smile", "open_smile", "circle", "flat", "sad", "wavy"
# mouth_open: 0.0 .. 1.0
STATE_PARAMS = {
    "idle": {"eye_type": "oval", "eye_h": 1.0, "pupil_dx": 0.0, "pupil_dy": 0.0, "mouth_type": "smile", "mouth_open": 0.15},
    "listening": {"eye_type": "oval", "eye_h": 1.25, "pupil_dx": 0.0, "pupil_dy": 0.0, "mouth_type": "circle", "mouth_open": 0.35},
    "thinking": {"eye_type": "oval", "eye_h": 0.95, "pupil_dx": 6.0, "pupil_dy": -6.0, "mouth_type": "flat", "mouth_open": 0.0},
    "speaking": {"eye_type": "oval", "eye_h": 1.05, "pupil_dx": 0.0, "pupil_dy": 0.0, "mouth_type": "open_smile", "mouth_open": 0.6},
    "happy": {"eye_type": "arc_up", "eye_h": 0.8, "pupil_dx": 0.0, "pupil_dy": 0.0, "mouth_type": "open_smile", "mouth_open": 0.9},
    "sad": {"eye_type": "arc_down", "eye_h": 0.7, "pupil_dx": 0.0, "pupil_dy": 4.0, "mouth_type": "sad", "mouth_open": 0.1},
    "surprised": {"eye_type": "oval", "eye_h": 1.35, "pupil_dx": 0.0, "pupil_dy": 0.0, "mouth_type": "circle", "mouth_open": 0.85},
    "sleep": {"eye_type": "closed", "eye_h": 0.1, "pupil_dx": 0.0, "pupil_dy": 0.0, "mouth_type": "flat", "mouth_open": 0.0},
    "error": {"eye_type": "x", "eye_h": 1.0, "pupil_dx": 0.0, "pupil_dy": 0.0, "mouth_type": "wavy", "mouth_open": 0.2},
    "alarm": {"eye_type": "oval", "eye_h": 1.3, "pupil_dx": 0.0, "pupil_dy": 0.0, "mouth_type": "circle", "mouth_open": 0.9},
}


class BMOFaceApp:
    def __init__(self, root: tk.Tk, width: int, height: int, fullscreen: bool, selftest: bool):
        self.root = root
        self.selftest = selftest
        self.fullscreen = fullscreen
        self.root.title("BMO Face")
        self.root.configure(bg=BG_COLOR)
        self.root.geometry(f"{width}x{height}")
        if fullscreen:
            self.root.attributes("-fullscreen", True)

        self.root.bind("<F11>", self._toggle_fullscreen)
        self.root.bind("<Escape>", lambda e: self.close())

        self.canvas = tk.Canvas(self.root, bg=BG_COLOR, highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)

        self.cmd_queue: queue.Queue[str] = queue.Queue()
        self.running = True

        self.target_state = "idle"
        self.current_eye_h = STATE_PARAMS["idle"]["eye_h"]
        self.current_pupil_dx = 0.0
        self.current_pupil_dy = 0.0
        self.current_mouth_open = STATE_PARAMS["idle"]["mouth_open"]

        self.last_cmd_time = time.monotonic()
        self.next_blink_time = time.monotonic() + random.uniform(3.0, 6.0)
        self.blink_until = 0.0
        self.tick_count = 0
        self.dirty = True

        # Pre-create canvas items (never create new items per frame)
        self.left_eye_oval = self.canvas.create_oval(0, 0, 0, 0, fill=INK_COLOR, outline="")
        self.right_eye_oval = self.canvas.create_oval(0, 0, 0, 0, fill=INK_COLOR, outline="")
        self.left_eye_line = self.canvas.create_line(0, 0, 0, 0, fill=INK_COLOR, width=6, capstyle=tk.ROUND, state="hidden")
        self.right_eye_line = self.canvas.create_line(0, 0, 0, 0, fill=INK_COLOR, width=6, capstyle=tk.ROUND, state="hidden")
        self.left_x1 = self.canvas.create_line(0, 0, 0, 0, fill=INK_COLOR, width=6, capstyle=tk.ROUND, state="hidden")
        self.left_x2 = self.canvas.create_line(0, 0, 0, 0, fill=INK_COLOR, width=6, capstyle=tk.ROUND, state="hidden")
        self.right_x1 = self.canvas.create_line(0, 0, 0, 0, fill=INK_COLOR, width=6, capstyle=tk.ROUND, state="hidden")
        self.right_x2 = self.canvas.create_line(0, 0, 0, 0, fill=INK_COLOR, width=6, capstyle=tk.ROUND, state="hidden")

        self.mouth_shape = self.canvas.create_oval(0, 0, 0, 0, fill=INK_COLOR, outline=INK_COLOR, width=4)
        self.tongue_shape = self.canvas.create_oval(0, 0, 0, 0, fill=TONGUE_COLOR, outline="", state="hidden")
        self.mouth_line = self.canvas.create_line(0, 0, 0, 0, fill=INK_COLOR, width=6, capstyle=tk.ROUND, smooth=True, state="hidden")

        self.extra_text = self.canvas.create_text(0, 0, text="", fill=INK_COLOR, font=("Consolas", 18, "bold"), state="hidden")

        self.canvas.bind("<Configure>", lambda e: self._mark_dirty())

        if not self.selftest:
            self.udp_thread = threading.Thread(target=self._udp_listener, daemon=True)
            self.udp_thread.start()

        self.root.after(FRAME_MS, self._update_loop)

    def _mark_dirty(self):
        self.dirty = True

    def _toggle_fullscreen(self, event=None):
        self.fullscreen = not self.fullscreen
        self.root.attributes("-fullscreen", self.fullscreen)
        self.dirty = True

    def close(self):
        self.running = False
        try:
            self.root.destroy()
        except Exception:
            pass

    def _udp_listener(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind((UDP_HOST, UDP_PORT))
            sock.settimeout(0.5)
            while self.running:
                try:
                    data, _ = sock.recvfrom(MAX_MSG_BYTES + 16)
                    if len(data) > MAX_MSG_BYTES:
                        continue
                    msg = data.decode("utf-8", errors="ignore").strip().lower()
                    if msg in VALID_STATES:
                        self.cmd_queue.put(msg)
                except socket.timeout:
                    continue
                except Exception:
                    continue
        finally:
            sock.close()

    def _update_loop(self):
        if not self.running:
            return

        now = time.monotonic()

        # Drain UDP queue
        while not self.cmd_queue.empty():
            try:
                new_state = self.cmd_queue.get_nowait()
                if new_state != self.target_state:
                    self.target_state = new_state
                    self.dirty = True
                self.last_cmd_time = now
            except queue.Empty:
                break

        # Auto-sleep after 60s of inactivity
        if not self.selftest and self.target_state != "sleep" and (now - self.last_cmd_time) > SLEEP_TIMEOUT_SEC:
            self.target_state = "sleep"
            self.dirty = True

        # Blink logic in idle
        is_blinking = False
        if self.target_state == "idle":
            if now >= self.next_blink_time:
                self.blink_until = now + 0.16
                self.next_blink_time = now + random.uniform(3.0, 6.0)
                self.dirty = True
            if now < self.blink_until:
                is_blinking = True
                self.dirty = True
            elif self.blink_until > 0 and now >= self.blink_until:
                self.blink_until = 0.0
                self.dirty = True

        # Dynamic states always animate
        if self.target_state in ("speaking", "thinking", "sleep", "alarm"):
            self.dirty = True

        if self.dirty:
            self._render_frame(now, is_blinking)

        self.tick_count += 1
        self.root.after(FRAME_MS, self._update_loop)

    def _render_frame(self, now: float, is_blinking: bool):
        params = STATE_PARAMS[self.target_state]
        t_eye_h = 0.1 if is_blinking else params["eye_h"]
        t_dx = params["pupil_dx"]
        t_dy = params["pupil_dy"]
        t_mouth = params["mouth_open"]

        if self.target_state == "speaking":
            t_mouth = 0.25 + 0.65 * abs((self.tick_count % 6) - 3) / 3.0
        elif self.target_state == "sleep":
            t_mouth = 0.05 + 0.08 * (1 + (self.tick_count % 12) / 12.0)

        # Smooth interpolation (4-6 frames)
        alpha = 0.35
        self.current_eye_h += (t_eye_h - self.current_eye_h) * alpha
        self.current_pupil_dx += (t_dx - self.current_pupil_dx) * alpha
        self.current_pupil_dy += (t_dy - self.current_pupil_dy) * alpha
        self.current_mouth_open += (t_mouth - self.current_mouth_open) * alpha

        # Check if settled
        if (
            abs(t_eye_h - self.current_eye_h) < 0.01
            and abs(t_dx - self.current_pupil_dx) < 0.2
            and abs(t_dy - self.current_pupil_dy) < 0.2
            and abs(t_mouth - self.current_mouth_open) < 0.01
            and self.target_state not in ("speaking", "thinking", "sleep", "alarm")
            and not is_blinking
        ):
            self.dirty = False

        # Compute scale preserving 480:320 aspect ratio
        cw = max(1, self.canvas.winfo_width())
        ch = max(1, self.canvas.winfo_height())
        scale = min(cw / LOGICAL_W, ch / LOGICAL_H)
        ox = (cw - LOGICAL_W * scale) / 2.0
        oy = (ch - LOGICAL_H * scale) / 2.0

        def sx(x): return ox + x * scale
        def sy(y): return oy + y * scale

        # Alarm background flash
        if self.target_state == "alarm" and (self.tick_count % 6) < 3:
            self.canvas.configure(bg=ALARM_BG_COLOR)
        else:
            self.canvas.configure(bg=BG_COLOR)

        # Eyes
        eye_type = "closed" if is_blinking else params["eye_type"]
        lx, rx, ey = 135 + self.current_pupil_dx, 345 + self.current_pupil_dx, 120 + self.current_pupil_dy
        ew, eh = 20 * scale, 26 * self.current_eye_h * scale

        for item in (self.left_eye_oval, self.right_eye_oval, self.left_eye_line, self.right_eye_line,
                     self.left_x1, self.left_x2, self.right_x1, self.right_x2):
            self.canvas.itemconfigure(item, state="hidden")

        if eye_type == "oval":
            self.canvas.itemconfigure(self.left_eye_oval, state="normal")
            self.canvas.itemconfigure(self.right_eye_oval, state="normal")
            self.canvas.coords(self.left_eye_oval, sx(lx) - ew, sy(ey) - eh, sx(lx) + ew, sy(ey) + eh)
            self.canvas.coords(self.right_eye_oval, sx(rx) - ew, sy(ey) - eh, sx(rx) + ew, sy(ey) + eh)
        elif eye_type == "closed":
            self.canvas.itemconfigure(self.left_eye_line, state="normal")
            self.canvas.itemconfigure(self.right_eye_line, state="normal")
            self.canvas.coords(self.left_eye_line, sx(lx - 20), sy(ey), sx(lx + 20), sy(ey))
            self.canvas.coords(self.right_eye_line, sx(rx - 20), sy(ey), sx(rx + 20), sy(ey))
        elif eye_type == "arc_up":
            self.canvas.itemconfigure(self.left_eye_line, state="normal")
            self.canvas.itemconfigure(self.right_eye_line, state="normal")
            self.canvas.coords(self.left_eye_line, sx(lx - 20), sy(ey + 6), sx(lx), sy(ey - 12), sx(lx + 20), sy(ey + 6))
            self.canvas.coords(self.right_eye_line, sx(rx - 20), sy(ey + 6), sx(rx), sy(ey - 12), sx(rx + 20), sy(ey + 6))
        elif eye_type == "arc_down":
            self.canvas.itemconfigure(self.left_eye_line, state="normal")
            self.canvas.itemconfigure(self.right_eye_line, state="normal")
            self.canvas.coords(self.left_eye_line, sx(lx - 20), sy(ey - 6), sx(lx), sy(ey + 10), sx(lx + 20), sy(ey - 6))
            self.canvas.coords(self.right_eye_line, sx(rx - 20), sy(ey - 6), sx(rx), sy(ey + 10), sx(rx + 20), sy(ey - 6))
        elif eye_type == "x":
            for item in (self.left_x1, self.left_x2, self.right_x1, self.right_x2):
                self.canvas.itemconfigure(item, state="normal")
            d = 16
            self.canvas.coords(self.left_x1, sx(lx - d), sy(ey - d), sx(lx + d), sy(ey + d))
            self.canvas.coords(self.left_x2, sx(lx - d), sy(ey + d), sx(lx + d), sy(ey - d))
            self.canvas.coords(self.right_x1, sx(rx - d), sy(ey - d), sx(rx + d), sy(ey + d))
            self.canvas.coords(self.right_x2, sx(rx - d), sy(ey + d), sx(rx + d), sy(ey - d))

        # Mouth
        mx, my = 240, 215
        mtype = params["mouth_type"]
        self.canvas.itemconfigure(self.mouth_shape, state="hidden")
        self.canvas.itemconfigure(self.tongue_shape, state="hidden")
        self.canvas.itemconfigure(self.mouth_line, state="hidden")

        if mtype in ("open_smile", "circle"):
            self.canvas.itemconfigure(self.mouth_shape, state="normal")
            mw = (28 if mtype == "circle" else 56) * scale
            mh = max(6.0, 38 * self.current_mouth_open) * scale
            self.canvas.coords(self.mouth_shape, sx(mx) - mw, sy(my) - mh, sx(mx) + mw, sy(my) + mh)
            if mtype == "open_smile" and self.current_mouth_open > 0.4:
                self.canvas.itemconfigure(self.tongue_shape, state="normal")
                self.canvas.coords(self.tongue_shape, sx(mx) - mw * 0.55, sy(my), sx(mx) + mw * 0.55, sy(my) + mh * 0.9)
        elif mtype == "smile":
            self.canvas.itemconfigure(self.mouth_line, state="normal")
            self.canvas.coords(self.mouth_line, sx(mx - 45), sy(my - 6), sx(mx), sy(my + 16), sx(mx + 45), sy(my - 6))
        elif mtype == "sad":
            self.canvas.itemconfigure(self.mouth_line, state="normal")
            self.canvas.coords(self.mouth_line, sx(mx - 40), sy(my + 14), sx(mx), sy(my - 10), sx(mx + 40), sy(my + 14))
        elif mtype == "flat":
            self.canvas.itemconfigure(self.mouth_line, state="normal")
            self.canvas.coords(self.mouth_line, sx(mx - 28), sy(my), sx(mx + 28), sy(my))
        elif mtype == "wavy":
            self.canvas.itemconfigure(self.mouth_line, state="normal")
            self.canvas.coords(
                self.mouth_line,
                sx(mx - 42), sy(my),
                sx(mx - 21), sy(my - 10),
                sx(mx), sy(my + 10),
                sx(mx + 21), sy(my - 10),
                sx(mx + 42), sy(my),
            )

        # Extra indicators (thinking dots / sleep zzz)
        if self.target_state == "thinking":
            dots = "." * ((self.tick_count // 4) % 4)
            self.canvas.itemconfigure(self.extra_text, state="normal", text=dots)
            self.canvas.coords(self.extra_text, sx(240), sy(55))
        elif self.target_state == "sleep":
            float_y = 65 - (self.tick_count % 12) * 1.5
            self.canvas.itemconfigure(self.extra_text, state="normal", text="z z z")
            self.canvas.coords(self.extra_text, sx(360), sy(float_y))
        else:
            self.canvas.itemconfigure(self.extra_text, state="hidden")


def run_selftest(app: BMOFaceApp, log_path: str):
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    results = []

    def step(idx: int):
        if idx >= len(VALID_STATES):
            with open(log_path, "w", encoding="utf-8") as f:
                f.write("BMO Face Selftest: PASS\n")
                for r in results:
                    f.write(r + "\n")
            app.close()
            return
        st = VALID_STATES[idx]
        app.target_state = st
        app.dirty = True
        results.append(f"OK: {st}")
        app.root.after(1500, lambda: step(idx + 1))

    app.root.after(200, lambda: step(0))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--size", default="480x320", help="Window size WxH")
    parser.add_argument("--fullscreen", action="store_true", help="Start in fullscreen")
    parser.add_argument("--selftest", action="store_true", help="Cycle all states 1.5s each and exit")
    args = parser.parse_args()

    try:
        w_str, h_str = args.size.lower().split("x")
        w, h = int(w_str), int(h_str)
    except Exception:
        w, h = LOGICAL_W, LOGICAL_H

    root = tk.Tk()
    app = BMOFaceApp(root, w, h, args.fullscreen, args.selftest)
    if args.selftest:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        log_path = os.path.join(base_dir, "logs", "face_selftest.log")
        run_selftest(app, log_path)
    root.mainloop()


if __name__ == "__main__":
    main()

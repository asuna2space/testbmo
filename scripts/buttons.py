import platform

try:
    from gpiozero import Button
except ImportError:
    Button = None

# Physical pin mapping reference for Raspberry Pi 4 (BCM -> Physical Pin):
# BCM 5  -> Pin 29 (Talk / Push-to-Talk)
# BCM 6  -> Pin 31 (Stop)
# BCM 12 -> Pin 32 (Sleep / Wake)
# BCM 13 -> Pin 33 (Volume Up)
# BCM 16 -> Pin 36 (Volume Down)
# BCM 20 -> Pin 38 (Face Prev)
# BCM 26 -> Pin 40 (Face Next)
# Avoids I2S (BCM 18, 19, 21) and SPI (BCM 7..11).


class WakeWord:
    """Placeholder WakeWord interface (no model downloaded)."""

    def detect(self, pcm_bytes: bytes) -> bool:
        return False


class ButtonController:
    def __init__(self, gpio_pins: dict, callbacks: dict):
        self.callbacks = callbacks
        self._buttons = []
        if Button is not None and platform.system() != "Windows":
            for action, pin in gpio_pins.items():
                cb = callbacks.get(action)
                if cb:
                    btn = Button(pin, pull_up=True, bounce_time=0.05)
                    btn.when_pressed = cb
                    self._buttons.append(btn)

    def handle_key(self, key: str) -> bool:
        """Simulate buttons on PC keyboard. Returns True if key was handled."""
        k = key.strip().lower()
        mapping = {
            "": "talk",       # Enter
            "s": "stop",
            "m": "sleep",
            "+": "vol_up",
            "-": "vol_down",
            "f": "face_next",
        }
        action = mapping.get(k)
        if action and action in self.callbacks:
            self.callbacks[action]()
            return True
        return False

    def close(self):
        for b in self._buttons:
            try:
                b.close()
            except Exception:
                pass

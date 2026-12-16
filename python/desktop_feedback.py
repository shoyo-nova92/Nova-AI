"""Windows desktop notification and local wake-word input."""

import ctypes as ct
from ctypes import wintypes as wt
import logging
import threading
import time
import winsound


log = logging.getLogger(__name__)


class NotifyIconData(ct.Structure):
    _fields_ = [
        ("size", wt.DWORD), ("window", wt.HWND), ("id", wt.UINT),
        ("flags", wt.UINT), ("callback", wt.UINT), ("icon", wt.HICON),
        ("tip", ct.c_wchar * 128), ("state", wt.DWORD), ("state_mask", wt.DWORD),
        ("text", ct.c_wchar * 256), ("version", wt.UINT),
        ("title", ct.c_wchar * 64), ("info_flags", wt.DWORD),
        ("guid", ct.c_ubyte * 16), ("balloon_icon", wt.HICON),
    ]


class CompletionNotification:
    def __init__(self, window):
        self.send = ct.windll.shell32.Shell_NotifyIconW
        self.send.argtypes = (wt.DWORD, ct.POINTER(NotifyIconData))
        self.send.restype = wt.BOOL
        load_icon = ct.windll.user32.LoadIconW
        load_icon.argtypes = (wt.HINSTANCE, ct.c_void_p)
        load_icon.restype = wt.HICON
        self.data = NotifyIconData()
        self.data.size = ct.sizeof(self.data)
        self.data.window = window
        self.data.id = 1
        self.data.icon = load_icon(None, 32512)  # IDI_APPLICATION
        self.data.tip = "Nova"
        self.registered = False

    def register(self):
        self.data.flags = 0x02 | 0x04  # NIF_ICON | NIF_TIP
        self.registered = bool(self.send(0, ct.byref(self.data)))  # NIM_ADD

    def show(self, message="Your task is complete. Open Nova to see the result."):
        if not self.registered:
            self.register()
        self.data.flags = 0x10  # NIF_INFO
        self.data.title = "Nova"
        self.data.text = message
        self.data.info_flags = 0x01 | 0x10  # NIIF_INFO | NIIF_NOSOUND
        shown = bool(self.send(1, ct.byref(self.data)))  # NIM_MODIFY
        if not shown and self.registered:
            # Explorer can restart while Nova is hidden.
            self.register()
            self.data.flags = 0x10
            shown = self.registered and bool(self.send(1, ct.byref(self.data)))
        if shown:
            log.info("Windows accepted the completion notification")
        else:
            log.warning("Windows did not accept the completion notification")
        try:
            winsound.PlaySound("SystemAsterisk", winsound.SND_ALIAS | winsound.SND_ASYNC)
        except RuntimeError:
            log.exception("Could not play the completion sound")

    def close(self):
        if self.registered:
            self.send(2, ct.byref(self.data))  # NIM_DELETE


class WakeListener:
    """Read local microphone audio while dictation does not own the input."""

    def __init__(self, emit):
        self.emit = emit
        self.microphone = threading.Lock()
        self.enabled = threading.Event()
        self.closed = threading.Event()
        threading.Thread(target=self.listen, name="Nova wake word", daemon=True).start()

    def listen(self):
        try:
            import sounddevice as sd
            from openwakeword.model import Model
            from wakeword_config import WAKEWORD_MODEL_KEY, WAKEWORD_MODEL_PATH, WAKEWORD_THRESHOLD

            model = Model(wakeword_models=[str(WAKEWORD_MODEL_PATH)], inference_framework="onnx")
        except Exception as error:
            log.exception("Could not load the Hey Nova model")
            self.emit("wake-status", "Hey Nova unavailable")
            return

        retrying = False
        last_wake = float("-inf")
        while not self.closed.is_set():
            if not self.enabled.wait(.2) or self.closed.is_set():
                continue
            try:
                with self.microphone:
                    if not self.enabled.is_set() or self.closed.is_set():
                        continue
                    model.reset()
                    with sd.InputStream(samplerate=16000, channels=1, dtype="int16", blocksize=1280) as stream:
                        log.info("Listening for Hey Nova")
                        self.emit("wake-status", "Listening for Hey Nova")
                        retrying = False
                        while self.enabled.is_set() and not self.closed.is_set():
                            audio, overflow = stream.read(1280)
                            if overflow:
                                model.reset()
                                continue
                            score = model.predict(audio[:, 0]).get(WAKEWORD_MODEL_KEY, 0.0)
                            now = time.monotonic()
                            if score >= WAKEWORD_THRESHOLD and now - last_wake >= 2 and self.enabled.is_set():
                                last_wake = now
                                model.reset()
                                self.emit("wake", "")
            except Exception as error:
                if not retrying:
                    log.exception("Could not use the microphone for Hey Nova")
                    self.emit("wake-status", "Hey Nova microphone unavailable")
                retrying = True
                self.closed.wait(3)

    def close(self):
        self.closed.set()
        self.enabled.set()

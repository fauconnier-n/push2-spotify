"""Thin Push 2 driver: MIDI (mido/rtmidi) + display (pyusb), with a clean open/close.

We do not use push2-python's Push2 class because the handover to Live needs us to
release the MIDI ports and the USB display interface completely, and reopen them later.
Numbers come from reference/push-interface/doc/Push2-map.json.
"""
from __future__ import annotations

import logging
import queue
import threading
import time

import libusb_package
import mido
import rtmidi
import numpy as np
import usb.backend.libusb1
import usb.core
import usb.util

log = logging.getLogger(__name__)

VID, PID = 0x2982, 0x1967
W, H = 960, 160
SYSEX_HEAD = [0x00, 0x21, 0x1D, 0x01, 0x01]

BUTTONS = {
    "tap": 3, "metro": 9, "delete": 118, "undo": 119, "mute": 60, "solo": 61, "stop": 29,
    "convert": 35, "double": 117, "quantize": 116, "duplicate": 88, "new": 87, "fixed": 90,
    "automate": 89, "record": 86, "play": 85,
    "up0": 102, "up1": 103, "up2": 104, "up3": 105, "up4": 106, "up5": 107, "up6": 108, "up7": 109,
    "low0": 20, "low1": 21, "low2": 22, "low3": 23, "low4": 24, "low5": 25, "low6": 26, "low7": 27,
    "sc7": 43, "sc6": 42, "sc5": 41, "sc4": 40, "sc3": 39, "sc2": 38, "sc1": 37, "sc0": 36,
    "setup": 30, "user": 59, "adddev": 52, "addtrack": 53, "device": 110, "mix": 112,
    "browse": 111, "clip": 113, "master": 28, "aup": 46, "adown": 47, "aleft": 44, "aright": 45,
    "repeat": 56, "accent": 57, "scale": 58, "layout": 31, "note": 50, "session": 51,
    "octup": 55, "octdown": 54, "pagel": 62, "pager": 63, "shift": 49, "select": 48,
}
CC_TO_BUTTON = {v: k for k, v in BUTTONS.items()}
# Buttons with RGB LEDs (the rest are white-only). From the Push 2 spec, "RGB" column.
RGB_BUTTONS = {"mute", "solo", "stop", "record", "play", "automate"} | {f"up{i}" for i in range(8)} \
    | {f"low{i}" for i in range(8)} | {f"sc{i}" for i in range(8)}
# Encoders: CC number -> name; touch note -> name
ENCODERS = {14: "tempo", 15: "swing", 71: "e0", 72: "e1", 73: "e2", 74: "e3", 75: "e4",
            76: "e5", 77: "e6", 78: "e7", 79: "master"}
ENC_TOUCH = {10: "tempo", 9: "swing", 0: "e0", 1: "e1", 2: "e2", 3: "e3", 4: "e4", 5: "e5",
             6: "e6", 7: "e7", 8: "master"}
TOUCHSTRIP_TOUCH_NOTE = 12

# Palette: index -> (r, g, b) we install. 0 stays black. Indices 1..64 are rewritten per pad
# (cover colours); the fixed ones below are used for buttons.
WHITE_IDX = 122  # default palette: white-ish
PAL_FIXED = {
    100: (0, 0, 0),
    101: (40, 40, 40),       # dim "available"
    102: (255, 255, 255),    # white / current
    103: (30, 215, 96),      # Spotify green
    104: (255, 60, 70),      # liked red
    105: (255, 160, 20),     # amber
    106: (40, 110, 200),     # keyboard blue
    107: (120, 70, 10),      # keyboard brown (space/erase/clear)
    108: (8, 50, 22),        # dim green
}
WHITE_LEVEL = {"off": 0, "dim": 16, "on": 127}  # white-only LEDs: brightness

# Frame XOR mask from the spec: bytes E7 F3 E7 FF repeated. Pixels are sent little-endian,
# so as uint16 values the mask is 0xF3E7, 0xFFE7.
_XOR = np.tile(np.array([0xF3E7, 0xFFE7], dtype=np.uint16), (W + 64) * H // 2)
_FRAME_HEADER = bytes([0xFF, 0xCC, 0xAA, 0x88] + [0] * 12)


def pad_note(row: int, col: int) -> int:
    """row 0 = top row on the device."""
    return 36 + (7 - row) * 8 + col


def note_to_pad(note: int):
    if 36 <= note <= 99:
        i = note - 36
        return 7 - i // 8, i % 8
    return None


def _backend():
    return usb.backend.libusb1.get_backend(find_library=libusb_package.find_library)


def rgb_image_to_frame(img) -> bytes:
    """Pillow RGB image 960x160 -> bytes ready for the display endpoint."""
    a = np.asarray(img, dtype=np.uint16)
    r, g, b = a[:, :, 0] >> 3, a[:, :, 1] >> 2, a[:, :, 2] >> 3
    px = (b << 11) | (g << 5) | r  # BGR565, shape (160, 960)
    buf = np.zeros((H, W + 64), dtype=np.uint16)
    buf[:, :W] = px
    flat = buf.reshape(-1) ^ _XOR
    return flat.astype("<u2").tobytes()


class Push2Device:
    """Open with open(); events arrive on self.events as tuples:
    ('button', name, pressed) ('pad', row, col, velocity_or_0) ('encoder', name, delta)
    ('touch', name, touched) ('strip', value_0_1) ('strip_touch', bool)
    """

    def __init__(self):
        self.events: queue.Queue = queue.Queue()
        self.inp = None
        self.out = None
        self.dev = None
        self.ep = None
        self._frame = None
        self._frame_lock = threading.Lock()
        self._stop = threading.Event()
        self._disp_thread = None
        self._led_cache: dict = {}
        self._pad_rgb_cache: dict = {}
        self._out_lock = threading.Lock()
        self.display_ok = False
        self._fails = 0

    # ---------- open / close ----------
    @staticmethod
    def available() -> bool:
        try:  # enumeration can fail while Windows is adding/removing the device
            return any(n.startswith("Ableton Push 2") for n in mido.get_input_names())
        except Exception:  # noqa: BLE001
            return False

    @property
    def broken(self) -> bool:
        """True after the display or MIDI stopped working (Push switched off or unplugged)."""
        return self._fails >= 3

    def open(self):
        in_name = next(n for n in mido.get_input_names() if n.startswith("Ableton Push 2"))
        out_name = next(n for n in mido.get_output_names() if n.startswith("Ableton Push 2"))
        self.out = mido.open_output(out_name)
        # MIDI in is read with python-rtmidi directly and polled from our own thread. mido's input always
        # installs a Python callback, and closing a Windows MIDI port while that callback waits for the GIL
        # can deadlock (seen as a hang in close_port), which would keep the Push from Live.
        self.inp = rtmidi.MidiIn()
        self.inp.ignore_types(sysex=False, timing=True, active_sense=True)
        self.inp.open_port(next(i for i, n in enumerate(self.inp.get_ports()) if n.startswith("Ableton Push 2")))
        self._midi_thread = threading.Thread(target=self._midi_loop, name="push2-midi-in", daemon=True)
        self._open_usb()
        self._stop.clear()
        self._led_cache.clear()
        self._pad_rgb_cache.clear()
        self._install_fixed_palette()
        self.sysex([0x0A, 0x00])  # MIDI mode: Live port
        self.sysex([0x17, 0x05])  # touch strip: host drives LEDs via mod wheel values, bar from bottom
        self._disp_thread = threading.Thread(target=self._display_loop, name="push2-display", daemon=True)
        self._disp_thread.start()
        self._midi_thread.start()

    def _open_usb(self):
        self.dev = usb.core.find(idVendor=VID, idProduct=PID, backend=_backend())
        if self.dev is None:
            raise RuntimeError("Push 2 USB device not found")
        try:
            cfg = self.dev.get_active_configuration()
        except usb.core.USBError:
            self.dev.set_configuration()
            cfg = self.dev.get_active_configuration()
        intf = cfg[(0, 0)]
        usb.util.claim_interface(self.dev, intf.bInterfaceNumber)
        self.ep = usb.util.find_descriptor(
            intf, custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_OUT)
        self.display_ok = self.ep is not None

    def close(self, blank=True):
        """Release everything so Live can take the Push."""
        self._stop.set()
        for th in (self._disp_thread, getattr(self, "_midi_thread", None)):
            if th:
                th.join(timeout=1.0)
        self._disp_thread = self._midi_thread = None
        try:
            if blank and self.out:
                self.all_off()
                self.sysex([0x17, 0x68])  # touch strip back to default
                self.restore_default_palette()
        except Exception:  # noqa: BLE001
            log.exception("blanking failed")
        def close_ports(inp, out):
            for p in (inp, out):
                try:
                    if p is inp and p:
                        p.close_port()
                        p.delete()
                    elif p:
                        p.close()
                except Exception:  # noqa: BLE001
                    pass
        # never let a stuck driver freeze the helper: close in the background, wait a little
        th = threading.Thread(target=close_ports, args=(self.inp, self.out), name="push2-close", daemon=True)
        th.start()
        th.join(timeout=3.0)
        if th.is_alive():
            log.warning("closing the Push MIDI ports is taking long")
        self.inp = self.out = None
        if self.dev is not None:
            try:
                usb.util.release_interface(self.dev, 0)
            except Exception:  # noqa: BLE001
                pass
            usb.util.dispose_resources(self.dev)
        self.dev = self.ep = None
        self.display_ok = False

    # ---------- MIDI in ----------
    def _midi_loop(self):
        inp = self.inp
        while not self._stop.is_set():
            try:
                m = inp.get_message()
            except Exception:  # noqa: BLE001
                self._fails += 1
                time.sleep(0.2)
                continue
            if m is None:
                time.sleep(0.002)
                continue
            try:
                self._on_midi(mido.Message.from_bytes(m[0]))
            except (ValueError, IndexError):
                pass

    def _on_midi(self, msg):
        t = msg.type
        if t == "control_change":
            if msg.control in ENCODERS:
                v = msg.value
                self.events.put(("encoder", ENCODERS[msg.control], v if v < 64 else v - 128))
            elif msg.control in CC_TO_BUTTON:
                self.events.put(("button", CC_TO_BUTTON[msg.control], msg.value > 0))
            elif msg.control == 1:  # touch strip in mod-wheel mode
                self.events.put(("strip", msg.value / 127))
        elif t in ("note_on", "note_off"):
            vel = msg.velocity if t == "note_on" else 0
            pad = note_to_pad(msg.note)
            if pad:
                self.events.put(("pad", pad[0], pad[1], vel))
            elif msg.note in ENC_TOUCH:
                self.events.put(("touch", ENC_TOUCH[msg.note], vel > 0))
            elif msg.note == TOUCHSTRIP_TOUCH_NOTE:
                self.events.put(("strip_touch", vel > 0))
        elif t == "pitchwheel":
            self.events.put(("strip", (msg.pitch + 8192) / 16383))

    # ---------- MIDI out ----------
    def send(self, msg):
        with self._out_lock:
            if self.out and not self.broken:
                try:
                    self.out.send(msg)
                except Exception as e:  # noqa: BLE001
                    self._fails += 1
                    log.warning("MIDI send failed: %s", e)

    def sysex(self, data):
        self.send(mido.Message("sysex", data=SYSEX_HEAD + list(data)))

    def set_palette(self, idx, rgb, white=None):
        r, g, b = rgb
        w = white if white is not None else max(rgb)
        self.sysex([0x03, idx, r & 0x7F, r >> 7, g & 0x7F, g >> 7, b & 0x7F, b >> 7, w & 0x7F, w >> 7])

    def apply_palette(self):
        self.sysex([0x05])

    def _install_fixed_palette(self):
        for i, rgb in PAL_FIXED.items():
            self.set_palette(i, rgb)
        self.apply_palette()

    def restore_default_palette(self):
        # Live re-sends its own palette when it takes over; we only put back
        # neutral values on the indices we touched so the Push looks sane in between.
        for i in list(range(1, 65)) + list(PAL_FIXED):
            self.set_palette(i, (0, 0, 0), 0)
        self.apply_palette()

    def set_led_brightness(self, v: int):
        self.sysex([0x06, max(0, min(127, v))])

    def set_display_brightness(self, v: int):
        v = max(0, min(255, v))
        self.sysex([0x08, v & 0x7F, v >> 7])

    def button_led(self, name, color_idx: int, white_level: int | None = None):
        cc = BUTTONS[name]
        val = color_idx if name in RGB_BUTTONS else (white_level if white_level is not None else (127 if color_idx else 0))
        key = ("b", cc)
        if self._led_cache.get(key) == val:
            return
        self._led_cache[key] = val
        self.send(mido.Message("control_change", control=cc, value=val))

    def pad_rgb(self, row, col, rgb):
        """Each pad owns palette index 1..64, so it can show any colour."""
        idx = 1 + row * 8 + col
        rgb = tuple(int(x) for x in rgb)
        if self._pad_rgb_cache.get(idx) != rgb:
            self._pad_rgb_cache[idx] = rgb
            self.set_palette(idx, rgb)
            self._palette_dirty = True
        note = pad_note(row, col)
        key = ("p", note)
        val = idx if rgb != (0, 0, 0) else 0
        if self._led_cache.get(key) != val:
            self._led_cache[key] = val
            self.send(mido.Message("note_on", note=note, velocity=val))

    def flush_palette(self):
        if getattr(self, "_palette_dirty", False):
            self._palette_dirty = False
            self.apply_palette()

    def strip_level(self, v: float):
        val = max(0, min(127, int(round(v * 127))))
        if self._led_cache.get("strip") != val:
            self._led_cache["strip"] = val
            self.send(mido.Message("control_change", control=1, value=val))

    def all_off(self):
        for cc in BUTTONS.values():
            self.send(mido.Message("control_change", control=cc, value=0))
        for n in range(36, 100):
            self.send(mido.Message("note_on", note=n, velocity=0))
        self._led_cache.clear()

    # ---------- display ----------
    def show(self, img):
        frame = rgb_image_to_frame(img)
        with self._frame_lock:
            self._frame = frame

    def _display_loop(self):
        # The Push display falls back to its logo if no frame arrives for ~2 s, so keep sending.
        while not self._stop.is_set():
            with self._frame_lock:
                f = self._frame
            if f is not None and self.ep is not None:
                try:
                    self.ep.write(_FRAME_HEADER, 1000)
                    self.ep.write(f, 1000)
                    self._fails = 0
                except Exception as e:  # noqa: BLE001
                    self._fails += 1
                    log.warning("display write failed: %s", e)
                    time.sleep(0.3)
            time.sleep(1 / 30)

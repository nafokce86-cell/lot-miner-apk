import ctypes
import hashlib
import json
import math
import os
import random
import socket
import struct
import threading
import time

from kivy.app import App
from kivy.clock import Clock
from kivy.core.clipboard import Clipboard
from kivy.core.window import Window
from kivy.graphics import Color, Ellipse, Line, Rectangle, RoundedRectangle
from kivy.graphics.texture import Texture
from kivy.metrics import dp
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget

from lot_p2p import MobileP2PNode, start_mobile_p2p_server, get_local_ip

Window.clearcolor = (0.045, 0.052, 0.065, 1)
Window.softinput_mode = "below_target"

POOLS = [("public-pool.io", 21496), ("solo.ckpool.org", 3333)]
dsha = lambda b: hashlib.sha256(hashlib.sha256(b).digest()).digest()

def make_soft_glow_texture():
    sz = 64
    buf = bytearray(sz * sz * 4)
    c = (sz - 1) * 0.5
    for y in range(sz):
        for x in range(sz):
            dx = (x - c) / c
            dy = (y - c) / c
            d2 = dx * dx + dy * dy
            a = int(255 * math.exp(-d2 * 3.4) * max(0.0, 1.0 - d2))
            idx = (y * sz + x) * 4
            buf[idx] = 255
            buf[idx + 1] = 175
            buf[idx + 2] = 45
            buf[idx + 3] = a
    tex = Texture.create(size=(sz, sz), colorfmt="rgba")
    tex.blit_buffer(bytes(buf), colorfmt="rgba", bufferfmt="ubyte")
    return tex

GLOW_TEX = make_soft_glow_texture()

def load_c_miner():
    try:
        from jnius import autoclass
        PythonActivity = autoclass("org.kivy.android.PythonActivity")
        lib_dir = PythonActivity.mActivity.getApplicationInfo().nativeLibraryDir
        so_path = os.path.join(lib_dir, "libfast_miner.so")
        lib = ctypes.CDLL(so_path)
        lib.mine_batch.argtypes = [
            ctypes.c_char_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        lib.mine_batch.restype = ctypes.c_uint32
        return lib
    except Exception:
        return None

C_MINER = load_c_miner()

def swap32_hex(h: str) -> bytes:
    b = bytes.fromhex(h)
    return b"".join(b[i:i+4][::-1] for i in range(0, len(b), 4))

def nbits_to_target(nbits_hex: str) -> int:
    b = bytes.fromhex(nbits_hex)
    return int.from_bytes(b[1:], "big") * (1 << (8 * (b[0] - 3)))


def set_android_background_mode(enable: bool):
    try:
        from jnius import autoclass
        PythonActivity = autoclass("org.kivy.android.PythonActivity")
        activity = PythonActivity.mActivity
        Context = autoclass("android.content.Context")
        PowerManager = autoclass("android.os.PowerManager")
        ServiceClass = autoclass("org.lotnetwork.lotminer.ServiceMinerservice")

        if enable:
            try:
                from android.permissions import request_permissions, Permission
                request_permissions([Permission.POST_NOTIFICATIONS, Permission.WAKE_LOCK])
            except Exception:
                pass
            if not hasattr(set_android_background_mode, "wl"):
                pm = activity.getSystemService(Context.POWER_SERVICE)
                wl = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "LOTMiner::CPUWakeLock")
                wl.acquire()
                set_android_background_mode.wl = wl
            if not hasattr(set_android_background_mode, "wifi_lock"):
                wm = activity.getApplicationContext().getSystemService(Context.WIFI_SERVICE)
                wlock = wm.createWifiLock(3, "LOTMiner::WifiHighPerfLock")
                wlock.acquire()
                set_android_background_mode.wifi_lock = wlock
            if not hasattr(set_android_background_mode, "mcast_lock"):
                wm = activity.getApplicationContext().getSystemService(Context.WIFI_SERVICE)
                mlock = wm.createMulticastLock("LOTMiner::P2PMulticastLock")
                mlock.setReferenceCounted(False)
                mlock.acquire()
                set_android_background_mode.mcast_lock = mlock
            ServiceClass.start(activity, "")
        else:
            try:
                ServiceClass.stop(activity)
            except Exception:
                pass
            for attr in ("wl", "wifi_lock", "mcast_lock"):
                if hasattr(set_android_background_mode, attr):
                    try:
                        getattr(set_android_background_mode, attr).release()
                    except Exception:
                        pass
                    delattr(set_android_background_mode, attr)
    except Exception:
        pass

def _draw_solid_btc_shape(cx, cy, r, hole_rgba):
    stem_w = r * 0.19
    bar_h = r * 0.165
    y_top = cy + r * 0.45
    y_bot = cy - r * 0.45
    y_mid = cy + r * 0.03
    x_left = cx - r * 0.34
    x_stem = cx - r * 0.21

    tick_w = r * 0.145
    tick_h = r * 0.18
    Rectangle(pos=(cx - r * 0.15, y_top - dp(1)), size=(tick_w, tick_h))
    Rectangle(pos=(cx + r * 0.08, y_top - dp(1)), size=(tick_w, tick_h))
    Rectangle(pos=(cx - r * 0.15, y_bot - tick_h + dp(1)), size=(tick_w, tick_h))
    Rectangle(pos=(cx + r * 0.08, y_bot - tick_h + dp(1)), size=(tick_w, tick_h))

    top_h = y_top - y_mid + bar_h * 0.5
    top_w = r * 0.56
    Ellipse(pos=(x_stem, y_mid - bar_h * 0.5), size=(top_w, top_h), angle_start=0, angle_end=180)
    Rectangle(pos=(x_left, y_top - bar_h), size=(x_stem - x_left + top_w * 0.52, bar_h))

    bot_h = y_mid - y_bot + bar_h * 0.5
    bot_w = r * 0.64
    Ellipse(pos=(x_stem, y_bot), size=(bot_w, bot_h), angle_start=0, angle_end=180)
    Rectangle(pos=(x_left, y_bot), size=(x_stem - x_left + bot_w * 0.52, bar_h))

    Rectangle(pos=(x_stem, y_bot), size=(stem_w, y_top - y_bot))
    Rectangle(pos=(x_stem, y_mid - bar_h * 0.5), size=(bot_w * 0.52, bar_h))

    Color(*hole_rgba)
    in_x = x_stem + stem_w
    t_in_h = max(dp(2), top_h - bar_h * 1.95)
    t_in_w = max(dp(2), top_w - stem_w - bar_h * 1.15)
    Ellipse(pos=(in_x - t_in_w * 0.42, y_mid + bar_h * 0.45), size=(t_in_w, t_in_h), angle_start=0, angle_end=180)
    Rectangle(pos=(in_x, y_mid + bar_h * 0.45), size=(t_in_w * 0.12, t_in_h))

    b_in_h = max(dp(2), bot_h - bar_h * 1.95)
    b_in_w = max(dp(2), bot_w - stem_w - bar_h * 1.15)
    Ellipse(pos=(in_x - b_in_w * 0.42, y_bot + bar_h * 0.95), size=(b_in_w, b_in_h), angle_start=0, angle_end=180)
    Rectangle(pos=(in_x, y_bot + bar_h * 0.95), size=(b_in_w * 0.12, b_in_h))

def draw_chip_btc_logo(cx, cy, radius, glow_boost=1.0, chip_bg=(0.085, 0.098, 0.118, 1.0)):
    g_sz = radius * 3.1
    Color(1.0, 0.56, 0.08, min(0.55, 0.30 * glow_boost))
    Rectangle(texture=GLOW_TEX, pos=(cx - g_sz * 0.5 - radius * 0.08, cy - g_sz * 0.5 + radius * 0.06), size=(g_sz, g_sz))
    Color(1.0, 0.68, 0.16, min(0.45, 0.24 * glow_boost))
    Rectangle(texture=GLOW_TEX, pos=(cx - g_sz * 0.44 + radius * 0.10, cy - g_sz * 0.44 - radius * 0.08), size=(g_sz * 0.88, g_sz * 0.88))

    Color(0.68, 0.36, 0.04, 0.95)
    _draw_solid_btc_shape(cx + dp(1.5), cy - dp(2.0), radius, chip_bg)

    Color(0.96, 0.63, 0.14, 1.0)
    _draw_solid_btc_shape(cx, cy, radius, chip_bg)

    Color(1.0, 0.84, 0.35, 0.42)
    _draw_solid_btc_shape(cx - dp(0.6), cy + dp(0.8), radius * 0.985, chip_bg)

class CryptoChipWidget(Widget):
    def __init__(self, on_chip_tap=None, **kwargs):
        super().__init__(**kwargs)
        self.on_chip_tap = on_chip_tap
        self.active = False
        self.paused = False
        self.active_cores = 4
        self.t = 0.0
        self.tap_press = 0.0
        self.overclock = 0.0
        self.share_flash = 0.0
        self.pulses = []
        self.spawn_timer = 0.0
        Clock.schedule_interval(self._step, 1.0 / 30.0)

    def trigger_share_wave(self):
        self.share_flash = 1.0
        for side in range(4):
            for pin in range(5):
                self.pulses.append({
                    "side": side,
                    "pin": pin,
                    "prog": 0.0,
                    "speed": random.uniform(1.4, 2.0),
                    "is_share": True,
                })

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos):
            cx, cy = self.center_x, self.center_y - dp(8)
            half = dp(76)
            if abs(touch.x - cx) <= half and abs(touch.y - cy) <= half:
                self.tap_press = 1.0
                self.overclock = min(1.0, self.overclock + 0.14)
                for _ in range(4):
                    self.pulses.append({
                        "side": random.randint(0, 3),
                        "pin": random.randint(0, 4),
                        "prog": 0.0,
                        "speed": random.uniform(1.6, 2.3),
                        "is_share": True,
                    })
                if self.on_chip_tap:
                    self.on_chip_tap()
                return True
        return super().on_touch_down(touch)

    def _trace_points(self, side, pin, cx, cy, half, pin_len, w, h):
        offset = (pin - 2) * dp(21)
        spread = (pin - 2) * dp(38)
        if side == 0:
            x0, y0 = cx + offset, cy + half + pin_len
            x1, y1 = x0, y0 + dp(26)
            x2, y2 = cx + spread, h + dp(10)
        elif side == 1:
            x0, y0 = cx + offset, cy - half - pin_len
            x1, y1 = x0, y0 - dp(26)
            x2, y2 = cx + spread, -dp(10)
        elif side == 2:
            x0, y0 = cx - half - pin_len, cy + offset
            x1, y1 = x0 - dp(26), y0
            x2, y2 = -dp(10), cy + spread
        else:
            x0, y0 = cx + half + pin_len, cy + offset
            x1, y1 = x0 + dp(26), y0
            x2, y2 = w + dp(10), cy + spread
        return [(x0, y0), (x1, y1), (x2, y2)]

    def _interp_trace(self, pts, t):
        (x0, y0), (x1, y1), (x2, y2) = pts
        d1 = math.hypot(x1 - x0, y1 - y0)
        d2 = math.hypot(x2 - x1, y2 - y1)
        tot = max(1.0, d1 + d2)
        dist = tot * t
        if dist <= d1:
            k = dist / max(1.0, d1)
            return x0 + (x1 - x0) * k, y0 + (y1 - y0) * k
        k = (dist - d1) / max(1.0, d2)
        return x1 + (x2 - x1) * k, y1 + (y2 - y1) * k

    def _step(self, dt):
        if self.paused:
            return
        self.t += dt
        self.tap_press = max(0.0, self.tap_press - dt * 5.5)
        self.overclock = max(0.0, self.overclock - dt * 0.12)
        self.share_flash = max(0.0, self.share_flash - dt * 1.8)

        w = self.width if self.width > 10 else Window.width
        h = self.height if self.height > 10 else Window.height
        cx, cy = self.center_x, self.center_y - dp(8)

        scale = 1.0 - 0.055 * self.tap_press
        half = dp(64) * scale
        pin_len = dp(18) * scale
        pin_w = dp(8.5) * scale

        self.spawn_timer += dt
        rate = 0.07 if self.active else 0.35
        if self.overclock > 0.2:
            rate *= 0.55
        if self.spawn_timer >= rate and len(self.pulses) < 42:
            self.spawn_timer = 0.0
            self.pulses.append({
                "side": random.randint(0, 3),
                "pin": random.randint(0, 4),
                "prog": 0.0,
                "speed": random.uniform(0.65, 1.15) * (1.0 + 0.7 * self.overclock),
                "is_share": False,
            })

        self.canvas.before.clear()
        with self.canvas.before:
            for side in range(4):
                for pin in range(5):
                    pts = self._trace_points(side, pin, cx, cy, half, pin_len, w, h)
                    flat = [coord for p in pts for coord in p]
                    base_a = 0.22 if self.active else 0.11
                    Color(0.88, 0.56, 0.14, base_a + 0.25 * self.share_flash)
                    Line(points=flat, width=1.15)
                    vx, vy = pts[1]
                    Color(0.95, 0.65, 0.18, base_a + 0.15)
                    Ellipse(pos=(vx - dp(2.2), vy - dp(2.2)), size=(dp(4.4), dp(4.4)))

            alive = []
            for p in self.pulses:
                p["prog"] += p["speed"] * dt
                if p["prog"] >= 1.0:
                    continue
                alive.append(p)
                pts = self._trace_points(p["side"], p["pin"], cx, cy, half, pin_len, w, h)
                t_pos = p["prog"] if p["is_share"] else (1.0 - p["prog"])
                px, py = self._interp_trace(pts, t_pos)
                if p["is_share"]:
                    Color(1.0, 0.85, 0.35, 0.95)
                    Ellipse(pos=(px - dp(3.5), py - dp(3.5)), size=(dp(7.0), dp(7.0)))
                    Color(1.0, 0.55, 0.08, 0.35)
                    Ellipse(pos=(px - dp(7.0), py - dp(7.0)), size=(dp(14.0), dp(14.0)))
                else:
                    Color(0.98, 0.64, 0.16, 0.78 if self.active else 0.35)
                    Ellipse(pos=(px - dp(2.3), py - dp(2.3)), size=(dp(4.6), dp(4.6)))
            self.pulses = alive

            glow_boost = (1.15 if self.active else 0.65) + 0.55 * self.overclock + 0.65 * self.share_flash
            bg_glow = half * 3.4
            Color(0.98, 0.54, 0.08, min(0.38, 0.18 * glow_boost))
            Rectangle(texture=GLOW_TEX, pos=(cx - bg_glow * 0.5, cy - bg_glow * 0.5), size=(bg_glow, bg_glow))

            for side in range(4):
                for pin in range(5):
                    off = (pin - 2) * dp(21) * scale
                    if side == 0:
                        px, py, pw, ph = cx + off - pin_w * 0.5, cy + half - dp(2), pin_w, pin_len
                    elif side == 1:
                        px, py, pw, ph = cx + off - pin_w * 0.5, cy - half - pin_len + dp(2), pin_w, pin_len
                    elif side == 2:
                        px, py, pw, ph = cx - half - pin_len + dp(2), cy + off - pin_w * 0.5, pin_len, pin_w
                    else:
                        px, py, pw, ph = cx + half - dp(2), cy + off - pin_w * 0.5, pin_len, pin_w

                    Color(0.68, 0.40, 0.06, 1.0)
                    RoundedRectangle(pos=(px, py), size=(pw, ph), radius=[dp(3) * scale])
                    Color(0.96, 0.66, 0.16, 1.0)
                    RoundedRectangle(pos=(px + dp(1), py + dp(1)), size=(pw - dp(2), ph - dp(2)), radius=[dp(2.5) * scale])

            Color(0.015, 0.018, 0.024, 0.85)
            RoundedRectangle(pos=(cx - half - dp(2), cy - half - dp(5)), size=(half * 2 + dp(4), half * 2 + dp(4)), radius=[dp(18) * scale])

            Color(0.16, 0.185, 0.22, 1.0)
            RoundedRectangle(pos=(cx - half, cy - half), size=(half * 2, half * 2), radius=[dp(16) * scale])

            in1 = half * 0.86
            Color(0.06, 0.07, 0.088, 1.0)
            RoundedRectangle(pos=(cx - in1, cy - in1), size=(in1 * 2, in1 * 2), radius=[dp(12) * scale])

            in2 = half * 0.80
            chip_face = (0.095, 0.11, 0.132, 1.0)
            Color(*chip_face)
            RoundedRectangle(pos=(cx - in2, cy - in2), size=(in2 * 2, in2 * 2), radius=[dp(10) * scale])

            for c_i in range(8):
                lx = cx - dp(28) * scale + c_i * dp(8) * scale
                ly = cy - in2 + dp(6) * scale
                lit = self.active and (c_i < self.active_cores)
                if lit:
                    Color(0.25, 0.95, 0.58, 0.95) if self.overclock < 0.4 else Color(1.0, 0.65, 0.12, 0.98)
                else:
                    Color(0.20, 0.23, 0.28, 0.75)
                Ellipse(pos=(lx - dp(1.8), ly - dp(1.8)), size=(dp(3.6), dp(3.6)))

            pulse = 0.5 + 0.5 * math.sin(self.t * (3.2 if self.active else 1.4))
            draw_chip_btc_logo(cx, cy + dp(3) * scale, half * 0.58, glow_boost=glow_boost * (0.9 + 0.2 * pulse), chip_bg=chip_face)


class CardBox(BoxLayout):
    def __init__(self, bg=(0.075, 0.088, 0.11, 0.94), border=(0.38, 0.28, 0.14, 0.85), glow=(0.95, 0.58, 0.12, 0.04), radius=14, **kwargs):
        super().__init__(**kwargs)
        self.rad = dp(radius)
        with self.canvas.before:
            self._c_gl = Color(*glow)
            self._r_gl = RoundedRectangle(pos=self.pos, size=self.size, radius=[self.rad + dp(4)])
            self._c_bg = Color(*bg)
            self._r_bg = RoundedRectangle(pos=self.pos, size=self.size, radius=[self.rad])
            self._c_bd = Color(*border)
            self._r_bd = Line(rounded_rectangle=(self.x, self.y, self.width, self.height, self.rad), width=1.1)
        self.bind(pos=self._sync, size=self._sync)

    def set_colors(self, bg, border, glow=None):
        self._c_bg.rgba = bg
        self._c_bd.rgba = border
        if glow is not None:
            self._c_gl.rgba = glow

    def _sync(self, *_):
        self._r_gl.pos = (self.x - dp(3.5), self.y - dp(3.5))
        self._r_gl.size = (self.width + dp(7), self.height + dp(7))
        self._r_bg.pos = self.pos
        self._r_bg.size = self.size
        self._r_bd.rounded_rectangle = (self.x, self.y, self.width, self.height, self.rad)

class RoundProgress(Widget):
    def __init__(self, **kwargs):
        super().__init__(size_hint_y=None, height=dp(5), **kwargs)
        self.value = 0.0
        with self.canvas:
            Color(0.11, 0.13, 0.16, 0.95)
            self._bg = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(2.5)])
            self._c_fg = Color(0.96, 0.62, 0.14, 0.95)
            self._fg = RoundedRectangle(pos=self.pos, size=(0, self.height), radius=[dp(2.5)])
        self.bind(pos=self._upd, size=self._upd)

    def set_progress(self, val, color=None):
        self.value = max(0.0, min(1.0, val))
        if color is not None:
            self._c_fg.rgba = color
        self._upd()

    def _upd(self, *_):
        self._bg.pos = self.pos
        self._bg.size = self.size
        self._fg.pos = self.pos
        self._fg.size = (self.width * self.value, self.height)

class ChipActionButton(ButtonBehavior, CardBox):
    def __init__(self, **kwargs):
        super().__init__(
            orientation="horizontal", bg=(0.14, 0.11, 0.07, 0.98), border=(0.95, 0.62, 0.14, 0.95),
            glow=(0.98, 0.60, 0.12, 0.07), radius=14, padding=[dp(14), dp(8)], spacing=dp(10),
            size_hint_y=None, height=dp(54), **kwargs
        )
        dot_box = Widget(size_hint=(None, None), size=(dp(12), dp(12)), pos_hint={"center_y": 0.5})
        with dot_box.canvas:
            self._dot_c = Color(0.96, 0.62, 0.14, 1)
            self._dot = Ellipse(pos=dot_box.pos, size=dot_box.size)
        dot_box.bind(pos=lambda w, _: setattr(self._dot, "pos", w.pos))
        self.add_widget(dot_box)

        txt_col = BoxLayout(orientation="vertical", spacing=dp(1))
        self.main_lbl = Label(text="ЗАПУСТИТЬ КРИПТО-ЧИП", bold=True, font_size="13sp", color=(0.98, 0.72, 0.22, 1), halign="left", valign="bottom")
        self.sub_lbl = Label(text="Тапай по чипу для разгона • Соло BTC + P2P LOT", font_size="10sp", color=(0.74, 0.78, 0.84, 1), halign="left", valign="top")
        self.main_lbl.bind(size=self.main_lbl.setter("text_size"))
        self.sub_lbl.bind(size=self.sub_lbl.setter("text_size"))
        txt_col.add_widget(self.main_lbl)
        txt_col.add_widget(self.sub_lbl)
        self.add_widget(txt_col)

        self.state_lbl = Label(text="Пуск", bold=True, font_size="12.5sp", color=(0.98, 0.72, 0.22, 1), size_hint_x=None, width=dp(52), halign="right", valign="middle")
        self.state_lbl.bind(size=self.state_lbl.setter("text_size"))
        self.add_widget(self.state_lbl)

    def set_active(self, active: bool):
        if active:
            self.set_colors((0.06, 0.19, 0.15, 0.98), (0.18, 0.72, 0.45, 0.95), (0.20, 0.88, 0.52, 0.08))
            self._dot_c.rgba = (0.25, 0.94, 0.58, 1)
            self.main_lbl.text = "ЧИП В СЕТИ BITCOIN"
            self.main_lbl.color = (0.30, 0.94, 0.60, 1)
            self.state_lbl.text = "В игре"
            self.state_lbl.color = (0.30, 0.94, 0.60, 1)
        else:
            self.set_colors((0.14, 0.11, 0.07, 0.98), (0.95, 0.62, 0.14, 0.95), (0.98, 0.60, 0.12, 0.07))
            self._dot_c.rgba = (0.96, 0.62, 0.14, 1)
            self.main_lbl.text = "ЗАПУСТИТЬ КРИПТО-ЧИП"
            self.main_lbl.color = (0.98, 0.72, 0.22, 1)
            self.state_lbl.text = "Пуск"
            self.state_lbl.color = (0.98, 0.72, 0.22, 1)



class LOTMinerApp(App):
    def build(self):
        self.running = False
        self.fallback_running = False
        self.tap_count = 0
        self.core_choices = [1, 4, 8]
        self.active_cores = 4
        shared_dir = os.path.abspath(".")
        os.makedirs(shared_dir, exist_ok=True)
        self.cfg_file = os.path.join(shared_dir, "lot_cfg.json")
        self.stats_file = os.path.join(shared_dir, "lot_miner_stats.json")
        self.cmd_file = os.path.join(shared_dir, "lot_miner_cmd.json")

        saved_cfg = self.load_cfg()
        self.active_cores = int(saved_cfg.get("cores", 4))
        if self.active_cores not in self.core_choices:
            self.active_cores = 4

        self.tickets_sent = 0
        self.shares_found = 0
        self.btc_blocks_found = 0
        self.total_hashes = 0
        self.hash_lock = threading.Lock()
        self.current_job = None
        self.job_version = 0
        self.en1 = ""
        self.en2_size = 4
        self.pool_sock = None
        self.last_ticket_prevhash = ""
        self.local_p2p = None

        root = FloatLayout()
        self.chip_widget = CryptoChipWidget(on_chip_tap=self.on_chip_tap)
        self.chip_widget.active_cores = self.active_cores
        root.add_widget(self.chip_widget)

        screen = BoxLayout(orientation="vertical", padding=[dp(12), dp(10), dp(12), dp(10)], spacing=dp(6))

        top_grid = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(60), spacing=dp(4))
        row1 = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(28), spacing=dp(5))
        row2 = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(28), spacing=dp(5))

        pill_spd = CardBox(bg=(0.06, 0.16, 0.14, 0.94), border=(0.18, 0.65, 0.45, 0.85), radius=12, padding=[dp(6), 0], size_hint_x=0.34)
        self.speed_pill = Label(text="0.0 kH/s", bold=True, font_size="10.5sp", color=(0.25, 0.94, 0.60, 1))
        pill_spd.add_widget(self.speed_pill)

        pill_tkt = CardBox(bg=(0.12, 0.10, 0.06, 0.94), border=(0.75, 0.50, 0.16, 0.85), radius=12, padding=[dp(6), 0], size_hint_x=0.33)
        self.tickets_lbl = Label(text="Билетов: 0", bold=True, font_size="10.5sp", color=(0.99, 0.74, 0.24, 1))
        pill_tkt.add_widget(self.tickets_lbl)

        pill_shr = CardBox(bg=(0.08, 0.10, 0.13, 0.94), border=(0.45, 0.36, 0.20, 0.85), radius=12, padding=[dp(6), 0], size_hint_x=0.33)
        self.shares_lbl = Label(text="Шар: 0", bold=True, font_size="10.5sp", color=(0.95, 0.78, 0.48, 1))
        pill_shr.add_widget(self.shares_lbl)

        for p in (pill_spd, pill_tkt, pill_shr):
            row1.add_widget(p)

        pill_blk = CardBox(bg=(0.14, 0.08, 0.08, 0.94), border=(0.78, 0.32, 0.25, 0.85), radius=12, padding=[dp(6), 0], size_hint_x=0.46)
        self.blocks_lbl = Label(text="Блоков BTC: 0", bold=True, font_size="10.5sp", color=(1.0, 0.58, 0.45, 1))
        pill_blk.add_widget(self.blocks_lbl)

        pill_won = CardBox(bg=(0.12, 0.10, 0.05, 0.95), border=(0.85, 0.56, 0.16, 0.90), radius=12, padding=[dp(6), 0], size_hint_x=0.54)
        self.won_lbl = Label(text="Баланс: 0 LOT", bold=True, font_size="10.5sp", color=(1.0, 0.84, 0.30, 1))
        pill_won.add_widget(self.won_lbl)

        row2.add_widget(pill_blk)
        row2.add_widget(pill_won)
        top_grid.add_widget(row1)
        top_grid.add_widget(row2)
        screen.add_widget(top_grid)

        wallet_card = CardBox(orientation="vertical", bg=(0.075, 0.088, 0.11, 0.94), border=(0.45, 0.32, 0.15, 0.85), radius=14, padding=[dp(10), dp(6)], spacing=dp(4), size_hint_y=None, height=dp(74))
        cap_row = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(20), spacing=dp(4))
        addr_cap = Label(text="BTC-адрес:", font_size="11sp", color=(0.86, 0.88, 0.92, 1), halign="left", valign="middle")
        addr_cap.bind(size=addr_cap.setter("text_size"))

        self.core_btn = Button(text=f"Ядра: {self.active_cores}", font_size="10sp", bold=True, color=(0.99, 0.74, 0.24, 1), background_normal="", background_color=(0.18, 0.14, 0.08, 0.95), size_hint_x=None, width=dp(64))
        self.core_btn.bind(on_press=self.cycle_cores)

        self.node_btn = Button(text="P2P: 1 [+]", font_size="10sp", bold=True, color=(0.25, 0.94, 0.60, 1), background_normal="", background_color=(0.07, 0.20, 0.16, 0.95), size_hint_x=None, width=dp(78))
        self.node_btn.bind(on_press=self.open_p2p_popup)

        self.exit_btn = Button(text="Выйти", font_size="10sp", bold=True, color=(1.0, 0.55, 0.50, 1), background_normal="", background_color=(0.26, 0.10, 0.10, 0.95), size_hint_x=None, width=dp(54))
        self.exit_btn.bind(on_press=self.full_exit)

        cap_row.add_widget(addr_cap)
        cap_row.add_widget(self.core_btn)
        cap_row.add_widget(self.node_btn)
        cap_row.add_widget(self.exit_btn)
        wallet_card.add_widget(cap_row)

        self.addr_input = TextInput(
            text=saved_cfg.get("wallet", ""), hint_text="Вставьте BTC-адрес (1... или bc1...)", multiline=False, font_size="13sp",
            background_normal="", background_active="", background_disabled_normal="",
            background_color=(0.045, 0.052, 0.065, 0.96), foreground_color=(0.96, 0.97, 0.99, 1),
            disabled_foreground_color=(0.80, 0.84, 0.88, 1), hint_text_color=(0.50, 0.55, 0.62, 1),
            cursor_color=(0.98, 0.62, 0.14, 1), padding=[dp(10), dp(8)], size_hint_y=None, height=dp(36),
        )
        wallet_card.add_widget(self.addr_input)
        screen.add_widget(wallet_card)

        screen.add_widget(Widget(size_hint_y=1.0))

        self.pilot_btn = ChipActionButton()
        self.pilot_btn.bind(on_press=self.toggle_mining)
        screen.add_widget(self.pilot_btn)
        self.prog_bar = RoundProgress()
        screen.add_widget(self.prog_bar)

        log_box = CardBox(bg=(0.055, 0.065, 0.082, 0.94), border=(0.30, 0.24, 0.14, 0.80), radius=10, padding=dp(7), size_hint_y=None, height=dp(44))
        self.log_lbl = Label(text=f"[{time.strftime('%H:%M:%S')}] Нажмите на чип или Пуск для старта.", font_size="11sp", color=(0.86, 0.88, 0.92, 1), halign="left", valign="middle")
        self.log_lbl.bind(size=self.log_lbl.setter("text_size"))
        log_box.add_widget(self.log_lbl)
        screen.add_widget(log_box)

        root.add_widget(screen)
        set_android_background_mode(True)
        Clock.schedule_interval(self.poll_service_stats, 1.0)
        self.poll_service_stats(0)
        return root


    def on_chip_tap(self):
        if not self.running:
            self.toggle_mining(None)
            return
        self.tap_count += 1
        boost_pct = int(self.chip_widget.overclock * 100)
        self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] Разгон чипа: {boost_pct}% (тапов: {self.tap_count})"

    def send_service_cmd(self, payload: dict):
        try:
            payload["ts"] = time.time()
            tmp = self.cmd_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            os.replace(tmp, self.cmd_file)
        except Exception:
            pass

    def load_cfg(self):
        try:
            if os.path.exists(self.cfg_file):
                with open(self.cfg_file, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception:
            pass
        return {}

    def save_cfg(self, wallet, auto_run):
        try:
            with open(self.cfg_file, "w", encoding="utf-8") as f:
                json.dump({"wallet": wallet, "cores": self.active_cores, "auto_run": auto_run}, f)
        except Exception:
            pass

    def cycle_cores(self, _instance):
        idx = (self.core_choices.index(self.active_cores) + 1) % len(self.core_choices)
        self.active_cores = self.core_choices[idx]
        self.core_btn.text = f"Ядра: {self.active_cores}"
        self.chip_widget.active_cores = self.active_cores
        self.save_cfg(self.addr_input.text.strip(), self.running)
        self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] Активно ядер чипа: {self.active_cores}"

    def open_p2p_popup(self, _instance):
        box = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))
        my_addr = f"{get_local_ip()}:8545"
        lot_h = getattr(self, "_last_lot_h", 0)
        peers_cnt = getattr(self, "_last_peers_cnt", 0)

        info = Label(
            text=f"Ваш P2P-узел: {my_addr} | Блок LOT: #{lot_h}\nАктивных узлов-соседей: {peers_cnt}\nДобавьте IP телефона друга или узла:",
            font_size="12sp", halign="left", valign="middle", size_hint_y=None, height=dp(58)
        )
        info.bind(size=info.setter("text_size"))
        box.add_widget(info)

        peer_in = TextInput(hint_text="Например: 192.168.1.15:8545", multiline=False, font_size="13sp", size_hint_y=None, height=dp(38))
        box.add_widget(peer_in)

        row = BoxLayout(orientation="horizontal", spacing=dp(8), size_hint_y=None, height=dp(40))
        btn_copy = Button(text="Скопировать мой IP", font_size="11.5sp", background_color=(0.2, 0.4, 0.7, 1))
        btn_add = Button(text="Добавить узел", font_size="11.5sp", background_color=(0.15, 0.65, 0.35, 1))
        row.add_widget(btn_copy)
        row.add_widget(btn_add)
        box.add_widget(row)

        pop = Popup(title="Децентрализованная сеть P2P", content=box, size_hint=(0.88, None), height=dp(215))

        def _copy(_):
            Clipboard.copy(my_addr)
            self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] Адрес {my_addr} скопирован!"
            pop.dismiss()

        def _add(_):
            val = peer_in.text.strip()
            if val:
                self.send_service_cmd({"action": "add_peer", "peer": val})
                if self.local_p2p:
                    self.local_p2p.add_peer(val)
                self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] Узел добавлен: {val}"
            pop.dismiss()

        btn_copy.bind(on_press=_copy)
        btn_add.bind(on_press=_add)
        pop.open()

    def toggle_mining(self, _instance):
        if not self.running:
            addr = self.addr_input.text.strip()
            if not (addr.startswith("1") or addr.startswith("3") or addr.startswith("bc1")) or len(addr) < 26:
                self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] Ошибка: введите корректный BTC-адрес!"
                return
            self.save_cfg(addr, True)
            set_android_background_mode(True)
            self.send_service_cmd({"action": "start", "wallet": addr, "cores": self.active_cores})
            self.running = True
            self.chip_widget.active = True
            self.addr_input.disabled = True
            self.core_btn.disabled = True
            self.pilot_btn.set_active(True)
            self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] Запуск крипто-чипа ({self.active_cores} яд.)..."
            Clock.schedule_once(lambda _dt: self._verify_service_alive(addr), 2.5)
        else:
            addr = self.addr_input.text.strip()
            self.save_cfg(addr, False)
            self.send_service_cmd({"action": "stop"})
            self.running = False
            self.fallback_running = False
            self.chip_widget.active = False
            self.addr_input.disabled = False
            self.core_btn.disabled = False
            self.pilot_btn.set_active(False)
            self.speed_pill.text = "0.0 kH/s"
            self.prog_bar.set_progress(0.0)
            if self.pool_sock:
                try:
                    self.pool_sock.close()
                except Exception:
                    pass

    def _verify_service_alive(self, wallet):
        if not self.running or self.fallback_running:
            return
        try:
            if os.path.exists(self.stats_file):
                with open(self.stats_file, "r", encoding="utf-8") as f:
                    st = json.load(f)
                if st.get("running") and (time.time() - float(st.get("ts", 0))) < 5.0:
                    return
        except Exception:
            pass
        self.start_fallback_miner(wallet)

    def start_fallback_miner(self, wallet):
        if self.fallback_running:
            return
        self.fallback_running = True
        if self.local_p2p is None:
            self.local_p2p = MobileP2PNode(data_dir=os.path.abspath("."))
            start_mobile_p2p_server(self.local_p2p, port=8545)
        threading.Thread(target=self._fb_pool_loop, args=(wallet,), daemon=True).start()
        for tid in range(self.active_cores):
            threading.Thread(target=self._fb_hash_loop, args=(wallet, tid), daemon=True).start()

    def _fb_pool_loop(self, wallet):
        t0 = time.time()
        last_h = 0
        while self.running and self.fallback_running:
            p_sock = None
            host = ""
            for h_name, port in POOLS:
                try:
                    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    s.settimeout(8)
                    s.connect((h_name, port))
                    s.settimeout(0.25)
                    p_sock, host = s, h_name
                    break
                except Exception:
                    continue
            if not p_sock:
                time.sleep(10)
                continue
            self.pool_sock = p_sock
            Clock.schedule_once(lambda _dt, h=host: setattr(self.log_lbl, "text", f"[{time.strftime('%H:%M:%S')}] {h} | ARMv8 Crypto ({self.active_cores} яд.)"), 0)
            try:
                p_sock.sendall(b'{"id":1,"method":"mining.subscribe","params":["LOT_Chip_HW/3.0"]}\n')
                p_sock.sendall(f'{{"id":2,"method":"mining.authorize","params":["{wallet}","x"]}}\n'.encode())
            except Exception:
                continue
            buf = ""
            while self.running and self.fallback_running:
                now = time.time()
                if now - t0 >= 1.5:
                    with self.hash_lock:
                        cur_h = self.total_hashes
                    kh = ((cur_h - last_h) / (now - t0)) / 1000.0
                    last_h = cur_h
                    t0 = now
                    spd = f"{kh/1000.0:.2f} MH/s" if kh >= 1000.0 else f"{kh:.1f} kH/s"
                    with self.local_p2p.lock:
                        pcnt = len(self.local_p2p.active_peers)
                        acc = self.local_p2p.accounts.get(wallet)
                        won = round(int(acc.get("balance", "0")) / (10**18), 4) if acc else 0
                    def _ui(_dt, s=spd, sh=self.shares_found, tk=self.tickets_sent, bl=self.btc_blocks_found, w=won, pc=pcnt, ch=cur_h):
                        self.speed_pill.text = s
                        self.shares_lbl.text = f"Шар: {sh}"
                        self.tickets_lbl.text = f"Билетов: {tk}"
                        self.blocks_lbl.text = f"Блоков BTC: {bl}"
                        self.won_lbl.text = f"Баланс: {w} LOT"
                        self.node_btn.text = f"P2P: {pc + 1} [+]"
                        self.prog_bar.set_progress(min(0.95, (ch % 2_000_000) / 2_000_000.0))
                    Clock.schedule_once(_ui, 0)
                try:
                    raw = p_sock.recv(4096).decode("utf-8", errors="ignore")
                    if not raw:
                        break
                    buf += raw
                except socket.timeout:
                    continue
                except Exception:
                    break
                while "\n" in buf:
                    line, buf = buf.split("\n", 1)
                    if not line.strip():
                        continue
                    try:
                        msg = json.loads(line)
                    except Exception:
                        continue
                    if msg.get("id") == 1 and msg.get("result"):
                        self.en1, self.en2_size = msg["result"][1], msg["result"][2]
                    elif msg.get("method") == "mining.notify":
                        self.current_job = msg["params"]
                        self.job_version += 1
            try:
                p_sock.close()
            except Exception:
                pass

    def _fb_hash_loop(self, wallet, tid):
        local_ver = -1
        prefix = b""
        btc_target = 0
        job_id = prevhash = en2 = ntime = ""
        nonce = tid * 500_000_000
        found_c = ctypes.c_uint32(0)

        while self.running and self.fallback_running:
            job = self.current_job
            if not job or not self.en1:
                time.sleep(0.05)
                continue
            if self.job_version != local_ver:
                local_ver = self.job_version
                job_id, prevhash, cb1, cb2, branches, ver, nbits, ntime, _ = job
                btc_target = nbits_to_target(nbits)
                en2 = f"{random.randint(0, 0xffffffff):08x}"[:self.en2_size * 2].ljust(self.en2_size * 2, "0")
                merkle = dsha(bytes.fromhex(cb1 + self.en1 + en2 + cb2))
                for b in branches:
                    merkle = dsha(merkle + bytes.fromhex(b))
                prefix = bytes.fromhex(ver)[::-1] + swap32_hex(prevhash) + merkle + bytes.fromhex(ntime)[::-1] + bytes.fromhex(nbits)[::-1]
                nonce = tid * 500_000_000

            if C_MINER:
                batch = 1000000
                found_c.value = 0
                step = C_MINER.mine_batch(prefix, nonce, batch, ctypes.byref(found_c))
                if step > 0:
                    win_nonce = found_c.value
                    header = prefix + struct.pack("<I", win_nonce)
                    h = dsha(header)[::-1]
                    self.shares_found += 1
                    Clock.schedule_once(lambda _dt: self.chip_widget.trigger_share_wave(), 0)
                    if int.from_bytes(h, "big") <= btc_target and self.pool_sock:
                        try:
                            n_hex = struct.pack("<I", win_nonce).hex()
                            sub = json.dumps({"id": 4, "method": "mining.submit", "params": [wallet, job_id, en2, ntime, n_hex]}) + "\n"
                            self.pool_sock.sendall(sub.encode())
                            self.btc_blocks_found += 1
                        except Exception:
                            pass
                    if prevhash != self.last_ticket_prevhash:
                        self.last_ticket_prevhash = prevhash
                        ok, ans = self.local_p2p.submit_share(wallet, header.hex(), broadcast=True)
                        if ok:
                            self.tickets_sent += 1
                        Clock.schedule_once(lambda _dt, a=ans: setattr(self.log_lbl, "text", f"[{time.strftime('%H:%M:%S')}] Шара в сети ({a})"), 0)
                    nonce = (win_nonce + 1) & 0xffffffff
                    with self.hash_lock:
                        self.total_hashes += step
                else:
                    nonce = (nonce + batch) & 0xffffffff
                    with self.hash_lock:
                        self.total_hashes += batch
                time.sleep(0.0001)
            else:
                time.sleep(0.05)

    def full_exit(self, _instance):
        self.save_cfg(self.addr_input.text.strip(), False)
        self.send_service_cmd({"action": "exit"})
        set_android_background_mode(False)
        App.get_running_app().stop()

    def poll_service_stats(self, _dt):
        if self.fallback_running:
            return
        try:
            if not os.path.exists(self.stats_file):
                return
            with open(self.stats_file, "r", encoding="utf-8") as f:
                st = json.load(f)

            srv_run = bool(st.get("running", False))
            if srv_run != self.running:
                self.running = srv_run
                self.chip_widget.active = srv_run
                self.addr_input.disabled = srv_run
                self.core_btn.disabled = srv_run
                self.pilot_btn.set_active(srv_run)
                if srv_run and st.get("wallet") and not self.addr_input.text.strip():
                    self.addr_input.text = st["wallet"]

            kh = float(st.get("khs", 0.0))
            if srv_run:
                self.speed_pill.text = f"{kh/1000.0:.2f} MH/s" if kh >= 1000.0 else f"{kh:.1f} kH/s"
            else:
                self.speed_pill.text = "0.0 kH/s"

            new_shares = int(st.get("shares_found", 0))
            if new_shares > getattr(self, "_prev_srv_shares", 0) and getattr(self, "_prev_srv_shares", 0) > 0:
                self.chip_widget.trigger_share_wave()
            self._prev_srv_shares = new_shares

            self.tickets_lbl.text = f"Билетов: {st.get('tickets_sent', 0)}"
            self.shares_lbl.text = f"Шар: {new_shares}"
            self.blocks_lbl.text = f"Блоков BTC: {st.get('btc_blocks_found', 0)}"
            self.won_lbl.text = f"Баланс: {st.get('won_lot', 0)} LOT"

            peers_cnt = int(st.get("peers_cnt", 0))
            self._last_peers_cnt = peers_cnt
            self._last_lot_h = int(st.get("lot_height", 0))
            self.node_btn.text = f"P2P: {peers_cnt + 1} [+]"

            t_ready = bool(st.get("ticket_ready", False))
            col = (0.25, 0.94, 0.60, 0.95) if t_ready else (0.96, 0.62, 0.14, 0.95)
            self.prog_bar.set_progress(float(st.get("prog", 0.0)), col)

            log_msg = st.get("log_text", "")
            if log_msg:
                self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] {log_msg}"
        except Exception:
            pass

    def on_pause(self):
        self.chip_widget.paused = True
        return True

    def on_resume(self):
        self.chip_widget.paused = False
        self.poll_service_stats(0)

if __name__ == "__main__":
    LOTMinerApp().run()

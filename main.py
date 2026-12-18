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

Window.clearcolor = (0.042, 0.048, 0.060, 1)
Window.softinput_mode = "below_target"

POOLS = [("public-pool.io", 21496), ("solo.ckpool.org", 3333)]
dsha = lambda b: hashlib.sha256(hashlib.sha256(b).digest()).digest()

def _btc_sdf(nx, ny):
    d = 9.0
    for tx in (-0.065, 0.095):
        for ty in (0.49, -0.49):
            dx = abs(nx - tx) - 0.038
            dy = abs(ny - ty) - 0.075
            sd = math.hypot(max(dx, 0.0), max(dy, 0.0)) + min(max(dx, dy), 0.0)
            if sd < d:
                d = sd
    dx = abs(nx + 0.145) - 0.052
    dy = abs(ny) - 0.425
    sd = math.hypot(max(dx, 0.0), max(dy, 0.0)) + min(max(dx, dy), 0.0)
    if sd < d:
        d = sd
    for by, bw, bx in ((0.382, 0.14, -0.13), (0.018, 0.14, -0.10), (-0.382, 0.15, -0.13)):
        dx = abs(nx - bx) - bw
        dy = abs(ny - by) - 0.043
        sd = math.hypot(max(dx, 0.0), max(dy, 0.0)) + min(max(dx, dy), 0.0)
        if sd < d:
            d = sd
    cy1, rx1, ry1 = 0.200, 0.275, 0.225
    q1 = math.hypot((nx + 0.01) / rx1, (ny - cy1) / ry1)
    if nx >= -0.09:
        outer1 = (q1 - 1.0) * min(rx1, ry1)
        qi1 = math.hypot((nx + 0.03) / (rx1 - 0.115), (ny - cy1) / (ry1 - 0.086))
        inner1 = (1.0 - qi1) * min(rx1 - 0.115, ry1 - 0.086)
        sd1 = max(outer1, inner1)
        if sd1 < d:
            d = sd1
    cy2, rx2, ry2 = -0.182, 0.315, 0.243
    q2 = math.hypot((nx + 0.01) / rx2, (ny - cy2) / ry2)
    if nx >= -0.09:
        outer2 = (q2 - 1.0) * min(rx2, ry2)
        qi2 = math.hypot((nx + 0.03) / (rx2 - 0.120), (ny - cy2) / (ry2 - 0.088))
        inner2 = (1.0 - qi2) * min(rx2 - 0.120, ry2 - 0.088)
        sd2 = max(outer2, inner2)
        if sd2 < d:
            d = sd2
    return d

def build_hq_btc_textures():
    sz = 192
    glyph_buf = bytearray(sz * sz * 4)
    glow_buf = bytearray(sz * sz * 4)
    inv = 2.0 / (sz - 1)
    for y in range(sz):
        ny = y * inv - 1.0
        for x in range(sz):
            nx = x * inv - 1.0
            sd = _btc_sdf(nx, ny)
            idx = (y * sz + x) * 4
            dist_out = max(0.0, sd)
            g_val = math.exp(-dist_out * 9.5) * max(0.0, 1.0 - dist_out * 1.45)
            glow_buf[idx] = 255
            glow_buf[idx + 1] = 165
            glow_buf[idx + 2] = 38
            glow_buf[idx + 3] = int(min(255, 210 * g_val))
            cov = max(0.0, min(1.0, 0.5 - sd / 0.014))
            if cov > 0.0:
                shine = max(0.0, min(1.0, 0.55 + ny * 0.45 - nx * 0.20))
                edge_hi = max(0.0, min(1.0, 1.0 + sd * 14.0))
                glyph_buf[idx] = int(min(255, 228 + 27 * shine + 15 * edge_hi))
                glyph_buf[idx + 1] = int(min(255, 138 + 62 * shine + 24 * edge_hi))
                glyph_buf[idx + 2] = int(min(255, 24 + 54 * shine + 30 * edge_hi))
                glyph_buf[idx + 3] = int(255 * cov)
    t_glyph = Texture.create(size=(sz, sz), colorfmt="rgba")
    t_glyph.blit_buffer(bytes(glyph_buf), colorfmt="rgba", bufferfmt="ubyte")
    t_glow = Texture.create(size=(sz, sz), colorfmt="rgba")
    t_glow.blit_buffer(bytes(glow_buf), colorfmt="rgba", bufferfmt="ubyte")
    return t_glyph, t_glow

BTC_GLYPH_TEX, BTC_GLOW_TEX = build_hq_btc_textures()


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

class CryptoChipWidget(Widget):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.active = False
        self.paused = False
        self.active_cores = 4
        self.t = 0.0
        self.share_flash = 0.0
        self.pulses = []
        self.pwr_pulses = []
        self.spawn_timer = 0.0
        self.pwr_timer = 0.0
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

    def _trace_points(self, side, pin, cx, cy, half, pin_len, w, h):
        offset = (pin - 2) * dp(21)
        spread = (pin - 2) * dp(38)
        if side == 0:
            x0, y0 = cx + offset, cy + half + pin_len
            x1, y1 = x0, y0 + dp(24)
            x2, y2 = cx + spread, h + dp(10)
        elif side == 1:
            x0, y0 = cx + offset, cy - half - pin_len
            x1, y1 = x0, y0 - dp(24)
            x2, y2 = cx + spread, -dp(10)
        elif side == 2:
            x0, y0 = cx - half - pin_len, cy + offset
            x1, y1 = x0 - dp(24), y0
            x2, y2 = -dp(10), cy + spread
        else:
            x0, y0 = cx + half + pin_len, cy + offset
            x1, y1 = x0 + dp(24), y0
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
        self.share_flash = max(0.0, self.share_flash - dt * 1.8)

        w = self.width if self.width > 10 else Window.width
        h = self.height if self.height > 10 else Window.height
        cx, cy = self.center_x, self.center_y - dp(6)

        half = dp(65)
        pin_len = dp(18)
        pin_w = dp(8.5)
        btn_top_y = dp(115)

        self.spawn_timer += dt
        rate = 0.08 if self.active else 0.40
        if self.spawn_timer >= rate and len(self.pulses) < 40:
            self.spawn_timer = 0.0
            self.pulses.append({
                "side": random.randint(0, 3),
                "pin": random.randint(0, 4),
                "prog": 0.0,
                "speed": random.uniform(0.65, 1.15),
                "is_share": False,
            })

        if self.active:
            self.pwr_timer += dt
            if self.pwr_timer >= 0.22 and len(self.pwr_pulses) < 12:
                self.pwr_timer = 0.0
                self.pwr_pulses.append({"lane": random.choice([-1, 1]), "prog": 0.0})

        self.canvas.before.clear()
        with self.canvas.before:
            for side in range(4):
                for pin in range(5):
                    pts = self._trace_points(side, pin, cx, cy, half, pin_len, w, h)
                    flat = [coord for p in pts for coord in p]
                    base_a = 0.22 if self.active else 0.10
                    Color(0.88, 0.56, 0.14, base_a + 0.26 * self.share_flash)
                    Line(points=flat, width=1.15)
                    vx, vy = pts[1]
                    Color(0.95, 0.65, 0.18, base_a + 0.15)
                    Ellipse(pos=(vx - dp(2.2), vy - dp(2.2)), size=(dp(4.4), dp(4.4)))

            chip_bot_y = cy - half - pin_len
            for lane in (-1, 1):
                bx0 = cx + lane * dp(44)
                bx1 = cx + lane * dp(21)
                mid_y = (btn_top_y + chip_bot_y) * 0.5
                bus_pts = [bx0, btn_top_y, bx0, mid_y, bx1, mid_y, bx1, chip_bot_y]
                if self.active:
                    Color(0.98, 0.52, 0.08, 0.28)
                    Line(points=bus_pts, width=5.5)
                    Color(1.0, 0.68, 0.16, 0.92)
                    Line(points=bus_pts, width=2.1)
                else:
                    Color(0.32, 0.36, 0.42, 0.35)
                    Line(points=bus_pts, width=1.8)
                Ellipse(pos=(bx0 - dp(3.5), btn_top_y - dp(3.5)), size=(dp(7), dp(7)))

            alive_pwr = []
            for pp in self.pwr_pulses:
                pp["prog"] += dt * 1.45
                if pp["prog"] >= 1.0:
                    continue
                alive_pwr.append(pp)
                bx0 = cx + pp["lane"] * dp(44)
                bx1 = cx + pp["lane"] * dp(21)
                mid_y = (btn_top_y + chip_bot_y) * 0.5
                t_p = pp["prog"]
                if t_p < 0.45:
                    px, py = bx0, btn_top_y + (mid_y - btn_top_y) * (t_p / 0.45)
                elif t_p < 0.55:
                    px, py = bx0 + (bx1 - bx0) * ((t_p - 0.45) / 0.10), mid_y
                else:
                    px, py = bx1, mid_y + (chip_bot_y - mid_y) * ((t_p - 0.55) / 0.45)
                Color(1.0, 0.86, 0.40, 0.98)
                Ellipse(pos=(px - dp(3.6), py - dp(3.6)), size=(dp(7.2), dp(7.2)))
            self.pwr_pulses = alive_pwr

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
                else:
                    Color(0.98, 0.64, 0.16, 0.78 if self.active else 0.32)
                    Ellipse(pos=(px - dp(2.2), py - dp(2.2)), size=(dp(4.4), dp(4.4)))
            self.pulses = alive

            for side in range(4):
                for pin in range(5):
                    off = (pin - 2) * dp(21)
                    if side == 0:
                        px, py, pw, ph = cx + off - pin_w * 0.5, cy + half - dp(2), pin_w, pin_len
                    elif side == 1:
                        px, py, pw, ph = cx + off - pin_w * 0.5, cy - half - pin_len + dp(2), pin_w, pin_len
                    elif side == 2:
                        px, py, pw, ph = cx - half - pin_len + dp(2), cy + off - pin_w * 0.5, pin_len, pin_w
                    else:
                        px, py, pw, ph = cx + half - dp(2), cy + off - pin_w * 0.5, pin_len, pin_w

                    Color(0.68, 0.40, 0.06, 1.0)
                    RoundedRectangle(pos=(px, py), size=(pw, ph), radius=[dp(3)])
                    Color(0.96, 0.66, 0.16, 1.0)
                    RoundedRectangle(pos=(px + dp(1), py + dp(1)), size=(pw - dp(2), ph - dp(2)), radius=[dp(2.5)])

            Color(0.015, 0.018, 0.024, 0.88)
            RoundedRectangle(pos=(cx - half - dp(2), cy - half - dp(5)), size=(half * 2 + dp(4), half * 2 + dp(4)), radius=[dp(18)])
            Color(0.16, 0.185, 0.22, 1.0)
            RoundedRectangle(pos=(cx - half, cy - half), size=(half * 2, half * 2), radius=[dp(16)])
            in1 = half * 0.86
            Color(0.055, 0.065, 0.082, 1.0)
            RoundedRectangle(pos=(cx - in1, cy - in1), size=(in1 * 2, in1 * 2), radius=[dp(12)])
            in2 = half * 0.80
            Color(0.090, 0.105, 0.128, 1.0)
            RoundedRectangle(pos=(cx - in2, cy - in2), size=(in2 * 2, in2 * 2), radius=[dp(10)])

            for c_i in range(8):
                lx = cx - dp(28) + c_i * dp(8)
                ly = cy - in2 + dp(6)
                lit = self.active and (c_i < self.active_cores)
                Color(1.0, 0.62, 0.12, 0.98) if lit else Color(0.20, 0.23, 0.28, 0.75)
                Ellipse(pos=(lx - dp(1.8), ly - dp(1.8)), size=(dp(3.6), dp(3.6)))

            pulse = 0.5 + 0.5 * math.sin(self.t * (3.0 if self.active else 1.4))
            g_alpha = (0.72 + 0.22 * pulse) if self.active else 0.42
            g_alpha = min(1.0, g_alpha + 0.35 * self.share_flash)
            logo_sz = half * 1.38
            Color(1.0, 0.58, 0.10, g_alpha)
            Rectangle(texture=BTC_GLOW_TEX, pos=(cx - logo_sz * 0.5, cy + dp(4) - logo_sz * 0.5), size=(logo_sz, logo_sz))
            Color(1.0, 1.0, 1.0, 1.0)
            Rectangle(texture=BTC_GLYPH_TEX, pos=(cx - logo_sz * 0.5, cy + dp(4) - logo_sz * 0.5), size=(logo_sz, logo_sz))



class InstrumentPanel(BoxLayout):
    def __init__(self, bg=(0.065, 0.075, 0.095, 0.96), border=(0.26, 0.30, 0.38, 0.90), led=(0.96, 0.60, 0.14, 1.0), radius=8, **kwargs):
        super().__init__(**kwargs)
        self.rad = dp(radius)
        with self.canvas.before:
            self._c_bg = Color(*bg)
            self._r_bg = RoundedRectangle(pos=self.pos, size=self.size, radius=[self.rad])
            self._c_bd = Color(*border)
            self._r_bd = Line(rounded_rectangle=(self.x, self.y, self.width, self.height, self.rad), width=1.15)
            self._c_led = Color(*led)
            self._r_led = Rectangle(pos=(self.x + dp(6), self.top - dp(4)), size=(dp(14), dp(2.2)))
        self.bind(pos=self._sync, size=self._sync)

    def set_style(self, bg, border, led=None):
        self._c_bg.rgba = bg
        self._c_bd.rgba = border
        if led is not None:
            self._c_led.rgba = led

    def _sync(self, *_):
        self._r_bg.pos = self.pos
        self._r_bg.size = self.size
        self._r_bd.rounded_rectangle = (self.x, self.y, self.width, self.height, self.rad)
        self._r_led.pos = (self.x + dp(8), self.top - dp(3.5))

class MetricModule(InstrumentPanel):
    def __init__(self, title, val_text, val_color=(0.98, 0.72, 0.24, 1), led=(0.96, 0.60, 0.14, 0.9), **kwargs):
        super().__init__(orientation="vertical", padding=[dp(8), dp(4), dp(6), dp(3)], spacing=0, led=led, **kwargs)
        self.cap_lbl = Label(text=title, font_size="8.5sp", bold=True, color=(0.54, 0.60, 0.68, 1), halign="left", valign="bottom", size_hint_y=0.42)
        self.val_lbl = Label(text=val_text, font_size="12sp", bold=True, color=val_color, halign="left", valign="top", size_hint_y=0.58)
        self.cap_lbl.bind(size=self.cap_lbl.setter("text_size"))
        self.val_lbl.bind(size=self.val_lbl.setter("text_size"))
        self.add_widget(self.cap_lbl)
        self.add_widget(self.val_lbl)

class RoundProgress(Widget):
    def __init__(self, **kwargs):
        super().__init__(size_hint_y=None, height=dp(5), **kwargs)
        self.value = 0.0
        with self.canvas:
            Color(0.09, 0.11, 0.14, 0.96)
            self._bg = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(2)])
            self._c_fg = Color(0.98, 0.58, 0.12, 0.98)
            self._fg = RoundedRectangle(pos=self.pos, size=(0, self.height), radius=[dp(2)])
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

class PowerSupplyButton(ButtonBehavior, InstrumentPanel):
    def __init__(self, **kwargs):
        super().__init__(
            orientation="horizontal", bg=(0.08, 0.095, 0.12, 0.98), border=(0.34, 0.38, 0.46, 0.95),
            led=(0.45, 0.50, 0.58, 0.8), radius=10, padding=[dp(14), dp(8)], spacing=dp(10),
            size_hint_y=None, height=dp(54), **kwargs
        )
        dot_box = Widget(size_hint=(None, None), size=(dp(12), dp(12)), pos_hint={"center_y": 0.5})
        with dot_box.canvas:
            self._dot_c = Color(0.48, 0.54, 0.62, 1)
            self._dot = Ellipse(pos=dot_box.pos, size=dot_box.size)
        dot_box.bind(pos=lambda w, _: setattr(self._dot, "pos", w.pos))
        self.add_widget(dot_box)

        txt_col = BoxLayout(orientation="vertical", spacing=dp(1))
        self.main_lbl = Label(text="ПОДАТЬ ПИТАНИЕ НА ЧИП", bold=True, font_size="13sp", color=(0.86, 0.90, 0.96, 1), halign="left", valign="bottom")
        self.sub_lbl = Label(text="Линия 12V • Вычисление SHA-256 + P2P реестр LOT", font_size="9.5sp", color=(0.56, 0.62, 0.70, 1), halign="left", valign="top")
        self.main_lbl.bind(size=self.main_lbl.setter("text_size"))
        self.sub_lbl.bind(size=self.sub_lbl.setter("text_size"))
        txt_col.add_widget(self.main_lbl)
        txt_col.add_widget(self.sub_lbl)
        self.add_widget(txt_col)

        self.state_lbl = Label(text="ПУСК", bold=True, font_size="12sp", color=(0.86, 0.90, 0.96, 1), size_hint_x=None, width=dp(56), halign="right", valign="middle")
        self.state_lbl.bind(size=self.state_lbl.setter("text_size"))
        self.add_widget(self.state_lbl)

    def set_active(self, active: bool):
        if active:
            self.set_style((0.26, 0.14, 0.04, 0.98), (1.0, 0.60, 0.12, 1.0), (1.0, 0.68, 0.18, 1.0))
            self._dot_c.rgba = (1.0, 0.64, 0.14, 1)
            self.main_lbl.text = "ЧИП ЗАПИТАН • В СЕТИ BTC"
            self.main_lbl.color = (1.0, 0.76, 0.28, 1)
            self.sub_lbl.color = (0.92, 0.78, 0.58, 1)
            self.state_lbl.text = "ON"
            self.state_lbl.color = (1.0, 0.76, 0.28, 1)
        else:
            self.set_style((0.08, 0.095, 0.12, 0.98), (0.34, 0.38, 0.46, 0.95), (0.45, 0.50, 0.58, 0.8))
            self._dot_c.rgba = (0.48, 0.54, 0.62, 1)
            self.main_lbl.text = "ПОДАТЬ ПИТАНИЕ НА ЧИП"
            self.main_lbl.color = (0.86, 0.90, 0.96, 1)
            self.sub_lbl.color = (0.56, 0.62, 0.70, 1)
            self.state_lbl.text = "ПУСК"
            self.state_lbl.color = (0.86, 0.90, 0.96, 1)


class LOTMinerApp(App):
    def build(self):
        self.running = False
        self.fallback_running = False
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
        self.chip_widget = CryptoChipWidget()
        self.chip_widget.active_cores = self.active_cores
        root.add_widget(self.chip_widget)

        screen = BoxLayout(orientation="vertical", padding=[dp(11), dp(8), dp(11), dp(8)], spacing=dp(5))

        rack = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(82), spacing=dp(4))
        row1 = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(40), spacing=dp(4))
        row2 = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(38), spacing=dp(4))

        self.mod_speed = MetricModule("МОЩНОСТЬ ЧИПА", "0.0 kH/s", val_color=(1.0, 0.72, 0.22, 1), led=(0.45, 0.50, 0.58, 0.8), size_hint_x=0.40)
        self.mod_shares = MetricModule("ШАРЫ SHA-256", "0", val_color=(0.90, 0.94, 0.98, 1), led=(0.35, 0.65, 0.95, 0.9), size_hint_x=0.30)
        self.mod_tickets = MetricModule("БИЛЕТЫ LOT", "0", val_color=(0.99, 0.74, 0.24, 1), led=(0.98, 0.62, 0.14, 0.9), size_hint_x=0.30)

        row1.add_widget(self.mod_speed)
        row1.add_widget(self.mod_shares)
        row1.add_widget(self.mod_tickets)

        self.mod_blocks = MetricModule("СОЛО-БЛОКИ BTC", "0", val_color=(1.0, 0.55, 0.45, 1), led=(0.95, 0.35, 0.28, 0.9), size_hint_x=0.44)
        self.mod_won = MetricModule("РЕЕСТР БАЛАНСА LOT", "0 LOT", val_color=(1.0, 0.84, 0.32, 1), led=(1.0, 0.72, 0.18, 1.0), size_hint_x=0.56)

        row2.add_widget(self.mod_blocks)
        row2.add_widget(self.mod_won)
        rack.add_widget(row1)
        rack.add_widget(row2)
        screen.add_widget(rack)

        self.wallet_slot = InstrumentPanel(
            orientation="vertical", bg=(0.060, 0.070, 0.088, 0.96), border=(0.32, 0.36, 0.44, 0.90),
            led=(0.45, 0.50, 0.58, 0.8), radius=10, padding=[dp(9), dp(6)], spacing=dp(4), size_hint_y=None, height=dp(74)
        )
        cap_row = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(22), spacing=dp(4))
        self.term_lbl = Label(text="SYS // BTC_TERMINAL [UNLOCKED]", font_size="9.5sp", bold=True, color=(0.64, 0.70, 0.78, 1), halign="left", valign="middle")
        self.term_lbl.bind(size=self.term_lbl.setter("text_size"))

        self.core_btn = Button(text=f"CORE:{self.active_cores}", font_size="9.5sp", bold=True, color=(0.99, 0.74, 0.24, 1), background_normal="", background_color=(0.16, 0.13, 0.08, 0.96), size_hint_x=None, width=dp(58))
        self.core_btn.bind(on_press=self.cycle_cores)

        self.node_btn = Button(text="P2P:1 [+]", font_size="9.5sp", bold=True, color=(0.35, 0.85, 0.98, 1), background_normal="", background_color=(0.07, 0.16, 0.22, 0.96), size_hint_x=None, width=dp(68))
        self.node_btn.bind(on_press=self.open_p2p_popup)

        self.exit_btn = Button(text="ВЫКЛ", font_size="9.5sp", bold=True, color=(1.0, 0.55, 0.50, 1), background_normal="", background_color=(0.24, 0.09, 0.09, 0.96), size_hint_x=None, width=dp(48))
        self.exit_btn.bind(on_press=self.full_exit)

        cap_row.add_widget(self.term_lbl)
        cap_row.add_widget(self.core_btn)
        cap_row.add_widget(self.node_btn)
        cap_row.add_widget(self.exit_btn)
        self.wallet_slot.add_widget(cap_row)

        self.addr_input = TextInput(
            text=saved_cfg.get("wallet", ""), hint_text="Вставьте BTC-адрес (1... или bc1...)", multiline=False, font_size="12.5sp",
            background_normal="", background_active="", background_disabled_normal="",
            background_color=(0.035, 0.042, 0.054, 0.98), foreground_color=(0.98, 0.86, 0.52, 1),
            disabled_foreground_color=(0.96, 0.76, 0.34, 1), hint_text_color=(0.44, 0.50, 0.58, 1),
            cursor_color=(1.0, 0.64, 0.14, 1), padding=[dp(9), dp(7)], size_hint_y=None, height=dp(35),
        )
        self.wallet_slot.add_widget(self.addr_input)
        screen.add_widget(self.wallet_slot)

        screen.add_widget(Widget(size_hint_y=1.0))

        self.pilot_btn = PowerSupplyButton()
        self.pilot_btn.bind(on_press=self.toggle_mining)
        screen.add_widget(self.pilot_btn)
        self.prog_bar = RoundProgress()
        screen.add_widget(self.prog_bar)

        log_box = InstrumentPanel(bg=(0.048, 0.056, 0.070, 0.96), border=(0.24, 0.28, 0.35, 0.85), led=(0.96, 0.60, 0.14, 0.9), radius=8, padding=[dp(8), dp(5)], size_hint_y=None, height=dp(40))
        self.log_lbl = Label(text=f"[{time.strftime('%H:%M:%S')}] Контроллер в режиме ожидания. Подайте питание.", font_size="10.5sp", color=(0.82, 0.86, 0.92, 1), halign="left", valign="middle")
        self.log_lbl.bind(size=self.log_lbl.setter("text_size"))
        log_box.add_widget(self.log_lbl)
        screen.add_widget(log_box)

        root.add_widget(screen)
        set_android_background_mode(True)
        Clock.schedule_interval(self.poll_service_stats, 1.0)
        self.poll_service_stats(0)
        return root



    def _set_running_visuals(self, active: bool):
        self.running = active
        self.chip_widget.active = active
        self.addr_input.disabled = active
        self.core_btn.disabled = active
        self.pilot_btn.set_active(active)
        if active:
            self.term_lbl.text = "SYS // BTC_TERMINAL [LOCKED]"
            self.term_lbl.color = (1.0, 0.74, 0.26, 1)
            self.wallet_slot.set_style((0.12, 0.085, 0.045, 0.96), (0.96, 0.58, 0.14, 0.95), (1.0, 0.65, 0.16, 1.0))
            self.mod_speed.set_style((0.12, 0.085, 0.045, 0.96), (0.96, 0.58, 0.14, 0.90), (1.0, 0.65, 0.16, 1.0))
        else:
            self.term_lbl.text = "SYS // BTC_TERMINAL [UNLOCKED]"
            self.term_lbl.color = (0.64, 0.70, 0.78, 1)
            self.wallet_slot.set_style((0.060, 0.070, 0.088, 0.96), (0.32, 0.36, 0.44, 0.90), (0.45, 0.50, 0.58, 0.8))
            self.mod_speed.set_style((0.065, 0.075, 0.095, 0.96), (0.26, 0.30, 0.38, 0.90), (0.45, 0.50, 0.58, 0.8))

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
        self.core_btn.text = f"CORE:{self.active_cores}"
        self.chip_widget.active_cores = self.active_cores
        self.save_cfg(self.addr_input.text.strip(), self.running)
        self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] Конфигурация ядер: {self.active_cores}"

    def open_p2p_popup(self, _instance):
        box = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))
        my_addr = f"{get_local_ip()}:8545"
        lot_h = getattr(self, "_last_lot_h", 0)
        peers_cnt = getattr(self, "_last_peers_cnt", 0)

        info = Label(
            text=f"Узел контроллера: {my_addr} | Блок LOT: #{lot_h}\nАктивных узлов в сети: {peers_cnt}\nПодключить внешний узел по IP:",
            font_size="12sp", halign="left", valign="middle", size_hint_y=None, height=dp(58)
        )
        info.bind(size=info.setter("text_size"))
        box.add_widget(info)

        peer_in = TextInput(hint_text="Например: 192.168.1.15:8545", multiline=False, font_size="13sp", size_hint_y=None, height=dp(38))
        box.add_widget(peer_in)

        row = BoxLayout(orientation="horizontal", spacing=dp(8), size_hint_y=None, height=dp(40))
        btn_copy = Button(text="Скопировать IP", font_size="11.5sp", background_color=(0.18, 0.36, 0.58, 1))
        btn_add = Button(text="Подключить узел", font_size="11.5sp", background_color=(0.75, 0.42, 0.08, 1))
        row.add_widget(btn_copy)
        row.add_widget(btn_add)
        box.add_widget(row)

        pop = Popup(title="Сетевой шлюз P2P LOT", content=box, size_hint=(0.88, None), height=dp(215))

        def _copy(_):
            Clipboard.copy(my_addr)
            self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] Адрес {my_addr} скопирован в буфер"
            pop.dismiss()

        def _add(_):
            val = peer_in.text.strip()
            if val:
                self.send_service_cmd({"action": "add_peer", "peer": val})
                if self.local_p2p:
                    self.local_p2p.add_peer(val)
                self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] Добавлен узел: {val}"
            pop.dismiss()

        btn_copy.bind(on_press=_copy)
        btn_add.bind(on_press=_add)
        pop.open()

    def toggle_mining(self, _instance):
        if not self.running:
            addr = self.addr_input.text.strip()
            if not (addr.startswith("1") or addr.startswith("3") or addr.startswith("bc1")) or len(addr) < 26:
                self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] ОШИБКА: неверный формат BTC-адреса"
                return
            self.save_cfg(addr, True)
            set_android_background_mode(True)
            self.send_service_cmd({"action": "start", "wallet": addr, "cores": self.active_cores})
            self._set_running_visuals(True)
            self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] Питание подано. Запуск {self.active_cores} ядер..."
            Clock.schedule_once(lambda _dt: self._verify_service_alive(addr), 2.5)
        else:
            addr = self.addr_input.text.strip()
            self.save_cfg(addr, False)
            self.send_service_cmd({"action": "stop"})
            self.fallback_running = False
            self._set_running_visuals(False)
            self.mod_speed.val_lbl.text = "0.0 kH/s"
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
            Clock.schedule_once(lambda _dt, h=host: setattr(self.log_lbl, "text", f"[{time.strftime('%H:%M:%S')}] Канал {h} | ARMv8 Crypto ({self.active_cores} яд.)"), 0)
            try:
                p_sock.sendall(b'{"id":1,"method":"mining.subscribe","params":["LOT_Chip_HW/3.1"]}\n')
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
                        self.mod_speed.val_lbl.text = s
                        self.mod_shares.val_lbl.text = str(sh)
                        self.mod_tickets.val_lbl.text = str(tk)
                        self.mod_blocks.val_lbl.text = str(bl)
                        self.mod_won.val_lbl.text = f"{w} LOT"
                        self.node_btn.text = f"P2P:{pc + 1} [+]"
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
                        Clock.schedule_once(lambda _dt, a=ans: setattr(self.log_lbl, "text", f"[{time.strftime('%H:%M:%S')}] Чип подписал билет ({a})"), 0)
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
                self._set_running_visuals(srv_run)
                if srv_run and st.get("wallet") and not self.addr_input.text.strip():
                    self.addr_input.text = st["wallet"]

            kh = float(st.get("khs", 0.0))
            if srv_run:
                self.mod_speed.val_lbl.text = f"{kh/1000.0:.2f} MH/s" if kh >= 1000.0 else f"{kh:.1f} kH/s"
            else:
                self.mod_speed.val_lbl.text = "0.0 kH/s"

            new_shares = int(st.get("shares_found", 0))
            if new_shares > getattr(self, "_prev_srv_shares", 0) and getattr(self, "_prev_srv_shares", 0) > 0:
                self.chip_widget.trigger_share_wave()
            self._prev_srv_shares = new_shares

            self.mod_tickets.val_lbl.text = str(st.get("tickets_sent", 0))
            self.mod_shares.val_lbl.text = str(new_shares)
            self.mod_blocks.val_lbl.text = str(st.get("btc_blocks_found", 0))
            self.mod_won.val_lbl.text = f"{st.get('won_lot', 0)} LOT"

            peers_cnt = int(st.get("peers_cnt", 0))
            self._last_peers_cnt = peers_cnt
            self._last_lot_h = int(st.get("lot_height", 0))
            self.node_btn.text = f"P2P:{peers_cnt + 1} [+]"

            t_ready = bool(st.get("ticket_ready", False))
            col = (0.25, 0.94, 0.60, 0.95) if t_ready else (1.0, 0.62, 0.14, 0.98)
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

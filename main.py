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
from kivy.graphics import Color, Ellipse, Line, PopMatrix, PushMatrix, Quad, Rotate, RoundedRectangle, Translate
from kivy.metrics import dp
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget

from lot_p2p import MobileP2PNode, start_mobile_p2p_server, broadcast_gossip, get_local_ip

Window.clearcolor = (0.038, 0.032, 0.026, 1)

POOLS = [("public-pool.io", 21496), ("solo.ckpool.org", 3333)]
dsha = lambda b: hashlib.sha256(hashlib.sha256(b).digest()).digest()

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
        WifiManager = autoclass("android.net.wifi.WifiManager")
        ServiceClass = autoclass("org.lotnetwork.lotminer.ServiceMinerservice")

        if enable:
            try:
                from android.permissions import request_permissions, Permission
                request_permissions([Permission.POST_NOTIFICATIONS, Permission.WAKE_LOCK])
            except Exception:
                pass

            try:
                Intent = autoclass("android.content.Intent")
                Settings = autoclass("android.provider.Settings")
                Uri = autoclass("android.net.Uri")
                pm = activity.getSystemService(Context.POWER_SERVICE)
                pkg = activity.getPackageName()
                if not pm.isIgnoringBatteryOptimizations(pkg):
                    intent = Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS)
                    intent.setData(Uri.parse("package:" + pkg))
                    activity.startActivity(intent)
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

            ServiceClass.start(activity, "")
        else:
            try:
                ServiceClass.stop(activity)
            except Exception:
                pass
            if hasattr(set_android_background_mode, "wl"):
                set_android_background_mode.wl.release()
                del set_android_background_mode.wl
            if hasattr(set_android_background_mode, "wifi_lock"):
                set_android_background_mode.wifi_lock.release()
                del set_android_background_mode.wifi_lock
    except Exception:
        pass

class FallingCouponsBg(Widget):
    def __init__(self, top_coupon, cube_widget, count=8, **kwargs):
        super().__init__(**kwargs)
        self.top_coupon = top_coupon
        self.cube = cube_widget
        self.items = []
        for _ in range(count):
            depth = random.uniform(0.45, 1.0)
            self.items.append(self._make_item(depth, init_y=True))
        self.items.sort(key=lambda it: it["depth"])
        Clock.schedule_interval(self._step, 1.0 / 30.0)

    def _bounds(self):
        w = self.width if self.width > 10 else Window.width
        h = self.height if self.height > 10 else Window.height
        top_y = self.top_coupon.y + dp(8) if (self.top_coupon and self.top_coupon.width > 10) else h * 0.80
        bot_y = self.cube.top - dp(12) if (self.cube and self.cube.width > 10) else h * 0.62
        cx = self.cube.center_x if (self.cube and self.cube.width > 10) else w * 0.5
        return cx, top_y, bot_y

    def _make_item(self, depth, init_y=False):
        cx, top_y, bot_y = self._bounds()
        if top_y <= bot_y + dp(12):
            top_y = bot_y + dp(95)
        cw = dp(30) * depth
        ch = dp(13) * depth
        offset_top = random.uniform(-dp(64), dp(64))
        offset_bot = random.uniform(-dp(18), dp(18))
        return {
            "depth": depth, "w": cw, "h": ch,
            "off_top": offset_top, "off_bot": offset_bot,
            "x": cx + offset_top - cw * 0.5,
            "y": random.uniform(bot_y, top_y) if init_y else top_y - random.uniform(0, dp(5)),
            "vy": dp(9 + 12 * depth),
            "phase": random.uniform(0, math.tau),
            "freq": random.uniform(1.0, 1.6),
            "amp": dp(7 + 10 * depth),
        }

    def _step(self, dt):
        cx, top_y, bot_y = self._bounds()
        self.canvas.clear()
        with self.canvas:
            for it in self.items:
                it["phase"] += it["freq"] * dt
                it["y"] -= it["vy"] * dt
                if it["y"] <= bot_y or it["y"] > top_y + dp(6):
                    it.update(self._make_item(it["depth"], init_y=False))
                span = max(dp(18), top_y - bot_y)
                p = max(0.0, min(1.0, (top_y - it["y"]) / span))
                corridor = it["off_top"] * (1.0 - p) + it["off_bot"] * p
                sway = math.sin(it["phase"]) * it["amp"] * (1.0 - p)
                it["x"] = cx + corridor + sway - it["w"] * 0.5
                tilt = math.cos(it["phase"]) * (18.0 * (1.0 - 0.5 * p))
                d = it["depth"]
                cw, ch = it["w"], it["h"]
                fade_in = min(1.0, max(0.0, (top_y - it["y"]) / dp(16)))
                fade_out = min(1.0, max(0.0, (it["y"] - bot_y) / dp(14)))
                alpha = (0.18 + 0.48 * (d ** 1.4)) * fade_in * fade_out
                PushMatrix()
                Translate(it["x"] + cw * 0.5, it["y"] + ch * 0.5, 0)
                Rotate(angle=tilt, axis=(0, 0, 1))
                Color(0.96, 0.56, 0.10, alpha * 0.30)
                RoundedRectangle(pos=(-cw * 0.62, -ch * 0.65), size=(cw * 1.24, ch * 1.30), radius=[dp(6) * d])
                Color(0.95, 0.55, 0.09, alpha)
                RoundedRectangle(pos=(-cw * 0.5, -ch * 0.5), size=(cw, ch), radius=[dp(4) * d])
                Color(0.10, 0.07, 0.03, alpha * 0.85)
                lx = cw * 0.16
                Line(points=[lx, -ch * 0.36, lx, ch * 0.36], width=max(0.8, 1.0 * d))
                Color(1.0, 0.94, 0.80, alpha * 1.15)
                r = ch * 0.28
                bx = -cw * 0.24
                Line(circle=(bx, 0, r), width=max(0.9, 1.1 * d))
                PopMatrix()


class HangingCoupon(Widget):
    def __init__(self, **kwargs):
        super().__init__(size_hint=(None, None), size=(dp(236), dp(74)), pos_hint={"center_x": 0.5}, **kwargs)
        self.t = 0.0
        self.lbl_b = Label(text="B", bold=True, font_size="22sp", color=(1, 1, 1, 1))
        self.lbl_title = Label(text="LOT COUPON", bold=True, font_size="14.5sp", color=(1, 1, 1, 1))
        self.lbl_sub = Label(text="BTC BLOCK TICKET", font_size="8.5sp", color=(1, 0.94, 0.82, 0.95))
        self.lbl_val = Label(text="LOT\nTICKET", bold=True, font_size="9sp", halign="center", color=(1, 0.96, 0.85, 1))
        for w in (self.lbl_b, self.lbl_title, self.lbl_sub, self.lbl_val):
            self.add_widget(w)
        Clock.schedule_interval(self._animate, 1.0 / 30.0)

    def _animate(self, dt):
        self.t += dt
        sway_x = math.sin(self.t * 0.9) * dp(4)
        bob_y = math.cos(self.t * 1.3) * dp(2.5)
        tilt = math.sin(self.t * 0.9) * 1.6
        cx, cy = self.center_x + sway_x, self.center_y + bob_y
        cw, ch = dp(216), dp(62)
        self.canvas.before.clear()
        with self.canvas.before:
            PushMatrix()
            Translate(cx, cy, 0)
            Rotate(angle=tilt, axis=(0, 0, 1))
            Color(0.97, 0.58, 0.10, 0.06)
            RoundedRectangle(pos=(-cw * 0.57, -ch * 0.64), size=(cw * 1.14, ch * 1.28), radius=[dp(18)])
            Color(0.97, 0.58, 0.10, 0.11)
            RoundedRectangle(pos=(-cw * 0.53, -ch * 0.57), size=(cw * 1.06, ch * 1.14), radius=[dp(15)])
            Color(0.95, 0.55, 0.09, 1.0)
            RoundedRectangle(pos=(-cw * 0.5, -ch * 0.5), size=(cw, ch), radius=[dp(13)])
            Color(1.0, 0.86, 0.60, 0.65)
            Line(rounded_rectangle=(-cw * 0.5, -ch * 0.5, cw, ch, dp(13)), width=1.2)
            Color(0.14, 0.09, 0.03, 0.75)
            Line(points=[dp(48), -ch * 0.42, dp(48), ch * 0.42], width=1.3)
            Color(1, 1, 1, 0.22)
            Ellipse(pos=(-dp(92), -dp(19)), size=(dp(38), dp(38)))
            Color(1, 1, 1, 1)
            Line(circle=(-dp(73), 0, dp(18)), width=1.6)
            PopMatrix()
        self.lbl_b.center = (cx - dp(73), cy)
        self.lbl_title.center = (cx - dp(4), cy + dp(8))
        self.lbl_sub.center = (cx - dp(4), cy - dp(10))
        self.lbl_val.center = (cx + dp(78), cy)

class BlockCubeWidget(Widget):
    def __init__(self, **kwargs):
        super().__init__(size_hint=(None, None), size=(dp(150), dp(122)), pos_hint={"center_x": 0.5}, **kwargs)
        self.active = False
        self.t = 0.0
        self.lbl_tag = Label(text="BTC BLOCK", bold=True, font_size="10.5sp", color=(1, 0.94, 0.82, 0.95))
        self.add_widget(self.lbl_tag)
        Clock.schedule_interval(self._step, 1.0 / 30.0)

    def _step(self, dt):
        self.t += dt
        pulse = 0.5 + 0.5 * math.sin(self.t * (2.6 if self.active else 1.2))
        cx, cy = self.center_x, self.center_y
        w, h_top, h_side = dp(58), dp(24), dp(44)
        top_p = (cx, cy + h_side * 0.5 + h_top)
        left_p = (cx - w, cy + h_side * 0.5)
        right_p = (cx + w, cy + h_side * 0.5)
        mid_p = (cx, cy + h_side * 0.5 - h_top)
        bot_l = (cx - w, cy - h_side * 0.5)
        bot_r = (cx + w, cy - h_side * 0.5)
        bot_m = (cx, cy - h_side * 0.5 - h_top)
        c_main = (0.22, 0.85, 0.50) if self.active else (0.97, 0.58, 0.10)
        self.canvas.before.clear()
        with self.canvas.before:
            Color(c_main[0], c_main[1], c_main[2], 0.06 + 0.03 * pulse)
            Ellipse(pos=(cx - dp(86), cy - dp(68)), size=(dp(172), dp(136)))
            Color(c_main[0], c_main[1], c_main[2], 0.10 + 0.04 * pulse)
            Ellipse(pos=(cx - dp(66), cy - dp(52)), size=(dp(132), dp(104)))
            Color(0.26, 0.19, 0.11, 0.96) if not self.active else Color(0.12, 0.34, 0.23, 0.96)
            Quad(points=[top_p[0], top_p[1], right_p[0], right_p[1], mid_p[0], mid_p[1], left_p[0], left_p[1]])
            Color(0.14, 0.11, 0.07, 0.98) if not self.active else Color(0.08, 0.22, 0.15, 0.98)
            Quad(points=[left_p[0], left_p[1], mid_p[0], mid_p[1], bot_m[0], bot_m[1], bot_l[0], bot_l[1]])
            Color(0.10, 0.08, 0.05, 0.98) if not self.active else Color(0.06, 0.17, 0.12, 0.98)
            Quad(points=[mid_p[0], mid_p[1], right_p[0], right_p[1], bot_r[0], bot_r[1], bot_m[0], bot_m[1]])
            Color(c_main[0], c_main[1], c_main[2], 0.85)
            Line(points=[top_p[0], top_p[1], right_p[0], right_p[1], mid_p[0], mid_p[1], left_p[0], left_p[1], top_p[0], top_p[1]], width=1.4)
            Line(points=[left_p[0], left_p[1], bot_l[0], bot_l[1], bot_m[0], bot_m[1], bot_r[0], bot_r[1], right_p[0], right_p[1]], width=1.3)
            Line(points=[mid_p[0], mid_p[1], bot_m[0], bot_m[1]], width=1.3)
        self.lbl_tag.center = (cx, cy + h_side * 0.5)

class CrowdSilhouetteWidget(Widget):
    def __init__(self, **kwargs):
        super().__init__(size_hint_y=None, height=dp(88), **kwargs)
        self.people = [
            (-0.44, 0.96), (-0.36, 0.68), (-0.28, 1.02), (-0.20, 0.94),
            (-0.12, 0.64), (-0.04, 1.00), (0.04, 0.72), (0.12, 0.98),
            (0.20, 0.66), (0.28, 1.03), (0.36, 0.92), (0.44, 0.70),
        ]
        self.bind(pos=self._draw, size=self._draw)

    def _draw(self, *_):
        self.canvas.clear()
        w = Window.width
        cx, base_y = w * 0.5, self.y
        with self.canvas:
            Color(0.97, 0.58, 0.10, 0.06)
            Ellipse(pos=(cx - w * 0.48, base_y - dp(25)), size=(w * 0.96, dp(95)))
            for nx, scale in self.people:
                px = cx + nx * w
                arc_y = base_y + (abs(nx) ** 1.7) * dp(26)
                head_r, body_w, body_h = dp(8.5) * scale, dp(24) * scale, dp(44) * scale
                Color(0.97, 0.62, 0.16, 0.42)
                RoundedRectangle(pos=(px - body_w * 0.5 - dp(1), arc_y), size=(body_w + dp(2), body_h + dp(1.5)), radius=[dp(10) * scale])
                Ellipse(pos=(px - head_r - dp(1), arc_y + body_h + dp(1.5)), size=(head_r * 2 + dp(2), head_r * 2 + dp(2)))
                Color(0.03, 0.025, 0.02, 1.0)
                RoundedRectangle(pos=(px - body_w * 0.5, arc_y), size=(body_w, body_h), radius=[dp(10) * scale])
                Ellipse(pos=(px - head_r, arc_y + body_h + dp(1)), size=(head_r * 2, head_r * 2))

class CardBox(BoxLayout):
    def __init__(self, bg=(0.09, 0.075, 0.058, 0.94), border=(0.35, 0.24, 0.11, 0.85), glow=(0.95, 0.55, 0.09, 0.045), radius=14, **kwargs):
        super().__init__(**kwargs)
        self.rad = dp(radius)
        with self.canvas.before:
            self._c_gl1 = Color(glow[0], glow[1], glow[2], glow[3] * 0.55)
            self._r_gl1 = RoundedRectangle(pos=self.pos, size=self.size, radius=[self.rad + dp(8)])
            self._c_gl2 = Color(*glow)
            self._r_gl2 = RoundedRectangle(pos=self.pos, size=self.size, radius=[self.rad + dp(4)])
            self._c_bg = Color(*bg)
            self._r_bg = RoundedRectangle(pos=self.pos, size=self.size, radius=[self.rad])
            self._c_bd = Color(*border)
            self._r_bd = Line(rounded_rectangle=(self.x, self.y, self.width, self.height, self.rad), width=1.1)
        self.bind(pos=self._sync, size=self._sync)

    def set_colors(self, bg, border, glow=None):
        self._c_bg.rgba = bg
        self._c_bd.rgba = border
        if glow is not None:
            self._c_gl1.rgba = (glow[0], glow[1], glow[2], glow[3] * 0.55)
            self._c_gl2.rgba = glow

    def _sync(self, *_):
        self._r_gl1.pos = (self.x - dp(7), self.y - dp(7))
        self._r_gl1.size = (self.width + dp(14), self.height + dp(14))
        self._r_gl2.pos = (self.x - dp(3.5), self.y - dp(3.5))
        self._r_gl2.size = (self.width + dp(7), self.height + dp(7))
        self._r_bg.pos = self.pos
        self._r_bg.size = self.size
        self._r_bd.rounded_rectangle = (self.x, self.y, self.width, self.height, self.rad)

class RoundProgress(Widget):
    def __init__(self, **kwargs):
        super().__init__(size_hint_y=None, height=dp(4), **kwargs)
        self.value = 0.0
        with self.canvas:
            Color(0.16, 0.13, 0.09, 0.9)
            self._bg = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(2)])
            self._c_fg = Color(0.97, 0.58, 0.10, 0.9)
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

class CubeActionButton(ButtonBehavior, CardBox):
    def __init__(self, **kwargs):
        super().__init__(
            orientation="horizontal", bg=(0.24, 0.16, 0.07, 0.98), border=(0.95, 0.56, 0.10, 0.95),
            glow=(0.97, 0.58, 0.10, 0.08), radius=14, padding=[dp(14), dp(8)], spacing=dp(10),
            size_hint_y=None, height=dp(58), **kwargs
        )
        dot_box = Widget(size_hint=(None, None), size=(dp(12), dp(12)), pos_hint={"center_y": 0.5})
        with dot_box.canvas:
            self._dot_c = Color(0.97, 0.58, 0.10, 1)
            self._dot = Ellipse(pos=dot_box.pos, size=dot_box.size)
        dot_box.bind(pos=lambda w, _: setattr(self._dot, "pos", w.pos))
        self.add_widget(dot_box)

        txt_col = BoxLayout(orientation="vertical", spacing=dp(1))
        self.main_lbl = Label(text="ПОДКЛЮЧИТЬ BTC К БЛОКУ", bold=True, font_size="13.5sp", color=(0.98, 0.65, 0.15, 1), halign="left", valign="bottom")
        self.sub_lbl = Label(text="1 билет в P2P-кубышку LOT + соло-блок BTC", font_size="10.5sp", color=(0.76, 0.73, 0.68, 1), halign="left", valign="top")
        self.main_lbl.bind(size=self.main_lbl.setter("text_size"))
        self.sub_lbl.bind(size=self.sub_lbl.setter("text_size"))
        txt_col.add_widget(self.main_lbl)
        txt_col.add_widget(self.sub_lbl)
        self.add_widget(txt_col)

        self.state_lbl = Label(text="Пуск", bold=True, font_size="12.5sp", color=(0.98, 0.65, 0.15, 1), size_hint_x=None, width=dp(52), halign="right", valign="middle")
        self.state_lbl.bind(size=self.state_lbl.setter("text_size"))
        self.add_widget(self.state_lbl)

    def set_active(self, active: bool):
        if active:
            self.set_colors((0.08, 0.24, 0.16, 0.98), (0.18, 0.65, 0.40, 0.95), (0.20, 0.85, 0.50, 0.09))
            self._dot_c.rgba = (0.25, 0.88, 0.52, 1)
            self.main_lbl.text = "БЛОК В СЕТИ BITCOIN"
            self.main_lbl.color = (0.30, 0.90, 0.55, 1)
            self.state_lbl.text = "В игре"
            self.state_lbl.color = (0.30, 0.90, 0.55, 1)
        else:
            self.set_colors((0.24, 0.16, 0.07, 0.98), (0.95, 0.56, 0.10, 0.95), (0.97, 0.58, 0.10, 0.08))
            self._dot_c.rgba = (0.97, 0.58, 0.10, 1)
            self.main_lbl.text = "ПОДКЛЮЧИТЬ BTC К БЛОКУ"
            self.main_lbl.color = (0.98, 0.65, 0.15, 1)
            self.state_lbl.text = "Пуск"
            self.state_lbl.color = (0.98, 0.65, 0.15, 1)


class LOTMinerApp(App):
    def build(self):
        self.running = False
        self.shares_sent = 0
        self.won_lot = 0
        self.total_hashes = 0
        self.hash_lock = threading.Lock()
        self.current_job = None
        self.job_version = 0
        self.en1 = ""
        self.en2_size = 4
        self.pool_sock = None
        self.last_ticket_prevhash = ""
        self.core_choices = [1, 4, 8]
        self.active_cores = 4
        os.makedirs(self.user_data_dir, exist_ok=True)
        self.cfg_file = os.path.join(self.user_data_dir, "lot_cfg.json")

        self.p2p = MobileP2PNode(data_dir=self.user_data_dir)
        start_mobile_p2p_server(self.p2p, port=8545)

        root = FloatLayout()
        self.top_coupon = HangingCoupon()
        self.cube_widget = BlockCubeWidget()
        self.bg_coupons = FallingCouponsBg(top_coupon=self.top_coupon, cube_widget=self.cube_widget, count=8)
        root.add_widget(self.bg_coupons)

        screen = BoxLayout(orientation="vertical", padding=[dp(14), dp(10), dp(14), 0], spacing=dp(6))
        top_bar = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(28), spacing=dp(6))
        pill_t = CardBox(bg=(0.11, 0.09, 0.06, 0.92), border=(0.45, 0.30, 0.12, 0.85), glow=(0.95, 0.55, 0.09, 0.04), radius=14, padding=[dp(6), 0], size_hint_x=0.31)
        self.tickets_lbl = Label(text="Билетов: 0", bold=True, font_size="10.5sp", color=(0.98, 0.72, 0.22, 1))
        pill_t.add_widget(self.tickets_lbl)

        pill_w = CardBox(bg=(0.12, 0.09, 0.05, 0.94), border=(0.75, 0.48, 0.14, 0.9), glow=(0.97, 0.58, 0.10, 0.05), radius=14, padding=[dp(6), 0], size_hint_x=0.39)
        self.won_lbl = Label(text="Выиграно: 0 LOT", bold=True, font_size="10.5sp", color=(1.0, 0.82, 0.28, 1))
        pill_w.add_widget(self.won_lbl)

        pill_s = CardBox(bg=(0.07, 0.22, 0.16, 0.94), border=(0.16, 0.55, 0.38, 0.85), glow=(0.20, 0.85, 0.50, 0.045), radius=14, padding=[dp(6), 0], size_hint_x=0.30)
        self.speed_pill = Label(text="0.0 kH/s", bold=True, font_size="10.5sp", color=(0.25, 0.88, 0.55, 1))
        pill_s.add_widget(self.speed_pill)

        for p in (pill_t, pill_w, pill_s):
            top_bar.add_widget(p)
        screen.add_widget(top_bar)
        screen.add_widget(self.top_coupon)
        screen.add_widget(Widget(size_hint_y=0.18))
        screen.add_widget(self.cube_widget)

        wallet_card = CardBox(orientation="vertical", bg=(0.085, 0.070, 0.055, 0.93), border=(0.38, 0.26, 0.12, 0.85), glow=(0.95, 0.55, 0.09, 0.05), radius=14, padding=[dp(12), dp(8)], spacing=dp(5), size_hint_y=None, height=dp(78))
        cap_row = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(20), spacing=dp(4))
        addr_cap = Label(text="BTC-адрес:", font_size="11sp", color=(0.86, 0.82, 0.75, 1), halign="left", valign="middle")
        addr_cap.bind(size=addr_cap.setter("text_size"))

        self.core_btn = Button(text="Ядра: 4", font_size="10sp", bold=True, color=(0.98, 0.72, 0.22, 1), background_normal="", background_color=(0.22, 0.15, 0.06, 0.95), size_hint_x=None, width=dp(66))
        self.core_btn.bind(on_press=self.cycle_cores)

        self.node_btn = Button(text="P2P: 1 [+]", font_size="10sp", bold=True, color=(0.25, 0.88, 0.55, 1), background_normal="", background_color=(0.07, 0.22, 0.16, 0.95), size_hint_x=None, width=dp(82))
        self.node_btn.bind(on_press=self.open_p2p_popup)

        cap_row.add_widget(addr_cap)
        cap_row.add_widget(self.core_btn)
        cap_row.add_widget(self.node_btn)
        wallet_card.add_widget(cap_row)

        self.addr_input = TextInput(
            text=self.load_wallet(), hint_text="Вставьте BTC-адрес (1... или bc1...)", multiline=False, font_size="13sp",
            background_normal="", background_active="", background_disabled_normal="",
            background_color=(0.045, 0.040, 0.035, 0.96), foreground_color=(0.96, 0.94, 0.90, 1),
            disabled_foreground_color=(0.85, 0.80, 0.72, 1), hint_text_color=(0.48, 0.45, 0.40, 1),
            cursor_color=(0.97, 0.58, 0.10, 1), padding=[dp(10), dp(9)], size_hint_y=None, height=dp(38),
        )
        wallet_card.add_widget(self.addr_input)
        screen.add_widget(wallet_card)

        self.pilot_btn = CubeActionButton()
        self.pilot_btn.bind(on_press=self.toggle_mining)
        screen.add_widget(self.pilot_btn)
        self.prog_bar = RoundProgress()
        screen.add_widget(self.prog_bar)

        engine_tag = "C-ядро ARM" if C_MINER else "Python"
        log_box = CardBox(bg=(0.045, 0.040, 0.035, 0.90), border=(0.24, 0.18, 0.10, 0.75), glow=(0.95, 0.55, 0.09, 0.035), radius=10, padding=dp(8), size_hint_y=None, height=dp(58))
        self.log_lbl = Label(text=f"[{time.strftime('%H:%M:%S')}] Движок: {engine_tag} ({self.active_cores} яд.). Нажмите Пуск.", font_size="11.5sp", color=(0.86, 0.84, 0.80, 1), halign="left", valign="top")
        self.log_lbl.bind(size=self.log_lbl.setter("text_size"))
        log_box.add_widget(self.log_lbl)
        screen.add_widget(log_box)

        screen.add_widget(CrowdSilhouetteWidget())
        root.add_widget(screen)
        threading.Thread(target=self.sync_loop, daemon=True).start()
        return root

    def cycle_cores(self, _instance):
        idx = (self.core_choices.index(self.active_cores) + 1) % len(self.core_choices)
        self.active_cores = self.core_choices[idx]
        self.core_btn.text = f"Ядра: {self.active_cores}"
        self.ui_update(log_text=f"Выбрано потоков/ядер: {self.active_cores}")


    def open_p2p_popup(self, _instance):
        box = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))
        my_addr = f"{get_local_ip()}:8545"
        with self.p2p.lock:
            alive_cnt = len(self.p2p.active_peers)
            known_cnt = len(self.p2p.peers)

        info = Label(
            text=f"Ваш P2P-узел: {my_addr}\nАктивных соседей: {alive_cnt} (в базе: {known_cnt})\nДобавьте IP телефона друга или узла:",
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
            self.ui_update(log_text=f"Адрес узла {my_addr} скопирован!")
            pop.dismiss()

        def _add(_):
            val = peer_in.text.strip()
            if self.p2p.add_peer(val):
                self.ui_update(log_text=f"Добавлен новый сосед P2P: {val}")
            pop.dismiss()

        btn_copy.bind(on_press=_copy)
        btn_add.bind(on_press=_add)
        pop.open()

    def on_stop(self):
        self.running = False
        self.cube_widget.active = False
        set_android_background_mode(False)

    def sync_loop(self):
        while True:
            self.fetch_lot_stats()
            time.sleep(8)

    def fetch_lot_stats(self):
        addr = self.addr_input.text.strip() if hasattr(self, "addr_input") else self.load_wallet()
        with self.p2p.lock:
            peers_cnt = len(self.p2p.active_peers)
            acc = self.p2p.accounts.get(addr)
            val = round(int(acc.get("balance", "0")) / (10**18), 4) if acc else 0

        self.won_lot = val
        self.ui_update(won=val)
        Clock.schedule_once(lambda _: setattr(self.node_btn, "text", f"P2P: {peers_cnt + 1} [+]"), 0)

        if self.running and addr:
            khs_txt = self.speed_pill.text.split()[0] if hasattr(self, "speed_pill") else "0"
            try:
                khs_val = float(khs_txt)
            except Exception:
                khs_val = 0.0
            broadcast_gossip(self.p2p, {"type": "ping", "addr": addr, "khs": khs_val, "device": "Android P2P"})

    def load_wallet(self):
        try:
            if os.path.exists(self.cfg_file):
                with open(self.cfg_file, "r", encoding="utf-8") as f:
                    return json.load(f).get("wallet", "")
        except Exception:
            pass
        return ""

    def save_wallet(self, addr):
        try:
            os.makedirs(self.user_data_dir, exist_ok=True)
            with open(self.cfg_file, "w", encoding="utf-8") as f:
                json.dump({"wallet": addr}, f)
        except Exception:
            pass

    def ui_update(self, speed_text=None, log_text=None, tickets=None, prog=None, prog_col=None, won=None):
        def _upd(_dt):
            if speed_text is not None:
                self.speed_pill.text = speed_text
            if log_text is not None:
                self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] {log_text}"
            if tickets is not None:
                self.tickets_lbl.text = f"Билетов: {tickets}"
            if won is not None:
                self.won_lbl.text = f"Выиграно: {won} LOT"
            if prog is not None:
                self.prog_bar.set_progress(prog, prog_col)
        Clock.schedule_once(_upd, 0)

    def toggle_mining(self, _instance):
        if not self.running:
            addr = self.addr_input.text.strip()
            if not (addr.startswith("1") or addr.startswith("3") or addr.startswith("bc1")) or len(addr) < 26:
                self.ui_update(log_text="Ошибка: введите корректный BTC-адрес!")
                return
            self.save_wallet(addr)
            self.running = True
            self.cube_widget.active = True
            self.addr_input.disabled = True
            self.core_btn.disabled = True
            self.pilot_btn.set_active(True)
            set_android_background_mode(True)
            threading.Thread(target=self.fetch_lot_stats, daemon=True).start()
            threading.Thread(target=self.pool_reader_loop, args=(addr,), daemon=True).start()
            for tid in range(self.active_cores):
                threading.Thread(target=self.hash_worker_loop, args=(addr, tid), daemon=True).start()
        else:
            self.running = False
            self.cube_widget.active = False
            self.addr_input.disabled = False
            self.core_btn.disabled = False
            self.pilot_btn.set_active(False)
            set_android_background_mode(False)
            if self.pool_sock:
                try:
                    self.pool_sock.close()
                except Exception:
                    pass
            self.ui_update(speed_text="0.0 kH/s", log_text="Блок остановлен.", prog=0.0)

    def connect_pool(self):
        for host, port in POOLS:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(8)
                s.connect((host, port))
                s.settimeout(0.25)
                return s, host
            except Exception:
                continue
        return None, ""

    def pool_reader_loop(self, wallet):
        t0 = time.time()
        last_hashes = 0
        while self.running:
            p_sock, host = self.connect_pool()
            if not p_sock:
                self.ui_update(speed_text="Нет сети", log_text="Пул BTC недоступен, повтор через 15 сек...")
                for _ in range(15):
                    if not self.running:
                        return
                    time.sleep(1)
                continue

            self.pool_sock = p_sock
            eng = "C-ядро" if C_MINER else "Python"
            self.ui_update(log_text=f"{host} | {eng} ({self.active_cores} яд.)...", prog=0.05, prog_col=(0.97, 0.58, 0.10, 0.95))
            try:
                p_sock.sendall(b'{"id":1,"method":"mining.subscribe","params":["LOT_Android_C/1.4"]}\n')
                p_sock.sendall(f'{{"id":2,"method":"mining.authorize","params":["{wallet}","x"]}}\n'.encode())
            except Exception:
                continue

            buf = ""
            while self.running:
                now = time.time()
                if now - t0 >= 1.5:
                    with self.hash_lock:
                        cur_h = self.total_hashes
                    kh = ((cur_h - last_hashes) / (now - t0)) / 1000.0
                    last_hashes = cur_h
                    t0 = now
                    job = self.current_job
                    ticket_ready = bool(job and job[1] == self.last_ticket_prevhash)
                    spd = f"{kh/1000.0:.2f} MH/s" if kh >= 1000.0 else f"{kh:.1f} kH/s"
                    self.ui_update(
                        speed_text=spd,
                        prog=1.0 if ticket_ready else min(0.95, (cur_h % 2_000_000) / 2_000_000.0),
                        prog_col=(0.25, 0.88, 0.55, 0.95) if ticket_ready else (0.97, 0.58, 0.10, 0.95),
                    )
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
                        if self.current_job[1] != self.last_ticket_prevhash:
                            self.ui_update(log_text="Новый блок BTC! Ищем билет LOT...", prog=0.08, prog_col=(0.97, 0.58, 0.10, 0.95))
            try:
                p_sock.close()
            except Exception:
                pass

    def hash_worker_loop(self, wallet, tid):
        local_ver = -1
        prefix = b""
        btc_target = 0
        job_id = prevhash = en2 = ntime = ""
        nonce = tid * 500_000_000
        found_c = ctypes.c_uint32(0)

        while self.running:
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
                batch = 250000
                found_c.value = 0
                step = C_MINER.mine_batch(prefix, nonce, batch, ctypes.byref(found_c))
                if step > 0:
                    win_nonce = found_c.value
                    header = prefix + struct.pack("<I", win_nonce)
                    h = dsha(header)[::-1]
                    if int.from_bytes(h, "big") <= btc_target and self.pool_sock:
                        try:
                            n_hex = struct.pack("<I", win_nonce).hex()
                            sub = json.dumps({"id": 4, "method": "mining.submit", "params": [wallet, job_id, en2, ntime, n_hex]}) + "\n"
                            self.pool_sock.sendall(sub.encode())
                            self.ui_update(log_text="ДЖЕКПОТ! Отправлен блок в сеть Bitcoin!")
                        except Exception:
                            pass
                    if prevhash != self.last_ticket_prevhash:
                        self.last_ticket_prevhash = prevhash
                        ok, ans = self.p2p.submit_share(wallet, header.hex(), broadcast=True)
                        if ok:
                            self.shares_sent += 1
                        threading.Thread(target=self.fetch_lot_stats, daemon=True).start()
                        self.ui_update(tickets=self.shares_sent, log_text=f"Билет в P2P-сеть ({ans}).", prog=1.0, prog_col=(0.25, 0.88, 0.55, 0.95))
                    nonce = (win_nonce + 1) & 0xffffffff
                    with self.hash_lock:
                        self.total_hashes += step
                else:
                    nonce = (nonce + batch) & 0xffffffff
                    with self.hash_lock:
                        self.total_hashes += batch
                time.sleep(0.001)
            else:
                for _ in range(15000):
                    if not self.running or self.job_version != local_ver:
                        break
                    nonce = (nonce + 1) & 0xffffffff
                    header = prefix + struct.pack("<I", nonce)
                    h = dsha(header)[::-1]
                    if h[0] == 0 and h[1] == 0 and h[2] < 16:
                        if prevhash != self.last_ticket_prevhash:
                            self.last_ticket_prevhash = prevhash
                            ok, ans = self.p2p.submit_share(wallet, header.hex(), broadcast=True)
                            if ok:
                                self.shares_sent += 1
                            threading.Thread(target=self.fetch_lot_stats, daemon=True).start()
                            self.ui_update(tickets=self.shares_sent, log_text=f"Билет в P2P-сеть ({ans}).", prog=1.0, prog_col=(0.25, 0.88, 0.55, 0.95))
                with self.hash_lock:
                    self.total_hashes += 15000
                time.sleep(0.001)

if __name__ == "__main__":
    LOTMinerApp().run()

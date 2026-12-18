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
from kivy.graphics import Color, Ellipse, Line, PopMatrix, PushMatrix, Rotate, RoundedRectangle, Translate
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

Window.clearcolor = (0.025, 0.020, 0.018, 1)
Window.softinput_mode = "below_target"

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


def draw_btc_emblem(cx, cy, radius, lw=2.2):
    Line(circle=(cx, cy, radius), width=lw)
    x_stem = cx - radius * 0.14
    y_top = cy + radius * 0.44
    y_bot = cy - radius * 0.44
    tick = radius * 0.20
    dx = radius * 0.14
    Line(points=[x_stem - dx, y_top + tick, x_stem - dx, y_top], width=lw)
    Line(points=[x_stem + dx, y_top + tick, x_stem + dx, y_top], width=lw)
    Line(points=[x_stem - dx, y_bot, x_stem - dx, y_bot - tick], width=lw)
    Line(points=[x_stem + dx, y_bot, x_stem + dx, y_bot - tick], width=lw)
    Line(points=[x_stem - radius * 0.24, y_top, x_stem + radius * 0.22, y_top], width=lw)
    Line(points=[x_stem - radius * 0.24, y_bot, x_stem + radius * 0.25, y_bot], width=lw)
    Line(points=[x_stem - radius * 0.16, y_top, x_stem - radius * 0.16, y_bot], width=lw)
    Line(points=[x_stem - radius * 0.16, cy + radius * 0.02, x_stem + radius * 0.20, cy + radius * 0.02], width=lw * 0.9)
    Line(ellipse=(x_stem + radius * 0.02, cy + radius * 0.02, radius * 0.34, radius * 0.42, -90, 90), width=lw)
    Line(ellipse=(x_stem + radius * 0.02, y_bot, radius * 0.38, radius * 0.46, -90, 90), width=lw)


class RealisticBitcoinSunWidget(Widget):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.active = False
        self.paused = False
        self.t = 0.0
        self.flares = [
            {"ang": i * (math.tau / 14.0), "spd": random.uniform(0.8, 1.6), "ph": random.uniform(0, math.tau), "sz": random.uniform(0.8, 1.35)}
            for i in range(14)
        ]
        self.coupons = []
        self.spawn_timer = 0.0
        Clock.schedule_interval(self._step, 1.0 / 30.0)

    def _spawn_coupon(self, cx, cy, w, h):
        side = random.randint(0, 3)
        if side == 0:
            sx, sy = random.uniform(0, w), h + dp(24)
        elif side == 1:
            sx, sy = random.uniform(0, w), -dp(24)
        elif side == 2:
            sx, sy = -dp(30), random.uniform(h * 0.15, h * 0.85)
        else:
            sx, sy = w + dp(30), random.uniform(h * 0.15, h * 0.85)
        lbl = Label(text="LOT", bold=True, font_size="10sp", color=(1, 1, 1, 1))
        self.add_widget(lbl)
        self.coupons.append({
            "sx": sx, "sy": sy, "prog": 0.0,
            "speed": random.uniform(0.32, 0.55) if self.active else random.uniform(0.20, 0.34),
            "arc": random.uniform(-dp(24), dp(24)),
            "tilt": random.uniform(-18, 18),
            "lbl": lbl,
        })

    def _step(self, dt):
        if self.paused:
            return
        self.t += dt
        w = self.width if self.width > 10 else Window.width
        h = self.height if self.height > 10 else Window.height
        cx, cy = self.center_x, self.center_y - dp(12)
        pulse = 0.5 + 0.5 * math.sin(self.t * (2.6 if self.active else 1.3))

        self.spawn_timer += dt
        interval = 0.55 if self.active else 1.25
        if self.spawn_timer >= interval and len(self.coupons) < 10:
            self.spawn_timer = 0.0
            self._spawn_coupon(cx, cy, w, h)

        self.canvas.before.clear()
        with self.canvas.before:
            sun_r = dp(46) + dp(2.0) * pulse
            boost = 1.22 if self.active else 0.88

            for step_i in range(9, 0, -1):
                k = 1.0 + step_i * 0.24
                a = (0.014 * (10 - step_i)) * boost
                Color(0.98, 0.46 + step_i * 0.015, 0.05, a)
                Ellipse(pos=(cx - sun_r * k, cy - sun_r * k), size=(sun_r * 2 * k, sun_r * 2 * k))

            for fl in self.flares:
                ang = fl["ang"] + math.sin(self.t * 0.35 + fl["ph"]) * 0.14
                wave = 0.5 + 0.5 * math.sin(self.t * fl["spd"] + fl["ph"])
                dist = sun_r * (0.94 + 0.22 * wave * fl["sz"] * (1.25 if self.active else 0.85))
                fr = sun_r * (0.28 + 0.14 * wave)
                fx = cx + math.cos(ang) * dist
                fy = cy + math.sin(ang) * dist
                Color(0.99, 0.52, 0.06, (0.16 + 0.14 * wave) * boost)
                Ellipse(pos=(fx - fr, fy - fr), size=(fr * 2, fr * 2))

            Color(0.96, 0.48, 0.05, 1.0)
            Ellipse(pos=(cx - sun_r, cy - sun_r), size=(sun_r * 2, sun_r * 2))
            Color(0.99, 0.64, 0.10, 0.92)
            Ellipse(pos=(cx - sun_r * 0.88, cy - sun_r * 0.88), size=(sun_r * 1.76, sun_r * 1.76))
            Color(1.0, 0.78, 0.22, 0.65)
            Ellipse(pos=(cx - sun_r * 0.72, cy - sun_r * 0.72), size=(sun_r * 1.44, sun_r * 1.44))

            Color(1.0, 0.97, 0.88, 0.96)
            draw_btc_emblem(cx, cy, sun_r * 0.52, lw=2.8)

            alive = []
            for cp in self.coupons:
                cp["prog"] += cp["speed"] * dt
                tp = cp["prog"]
                if tp >= 1.0:
                    self.remove_widget(cp["lbl"])
                    continue
                alive.append(cp)
                mx = cp["sx"] * (1.0 - tp) + cx * tp
                my = cp["sy"] * (1.0 - tp) + cy * tp + math.sin(tp * math.pi) * cp["arc"]
                sc = 1.0 - 0.58 * tp
                cw, ch = dp(64) * sc, dp(28) * sc
                alpha = min(1.0, tp * 4.5) * (1.0 - max(0.0, (tp - 0.80) / 0.20))

                PushMatrix()
                Translate(mx, my, 0)
                Rotate(angle=cp["tilt"] * (1.0 - tp), axis=(0, 0, 1))
                Color(0.98, 0.56, 0.08, alpha * 0.30)
                RoundedRectangle(pos=(-cw * 0.56, -ch * 0.60), size=(cw * 1.12, ch * 1.20), radius=[dp(7) * sc])
                Color(0.94, 0.50, 0.06, alpha)
                RoundedRectangle(pos=(-cw * 0.5, -ch * 0.5), size=(cw, ch), radius=[dp(5) * sc])
                Color(1.0, 0.85, 0.55, alpha * 0.75)
                Line(rounded_rectangle=(-cw * 0.44, -ch * 0.40, cw * 0.88, ch * 0.80, dp(3) * sc), width=0.9)
                Color(0.03, 0.02, 0.02, alpha)
                notch_r = ch * 0.16
                Ellipse(pos=(-cw * 0.5 - notch_r, -notch_r), size=(notch_r * 2, notch_r * 2))
                Ellipse(pos=(cw * 0.5 - notch_r, -notch_r), size=(notch_r * 2, notch_r * 2))
                Color(1.0, 0.90, 0.65, alpha * 0.8)
                Line(points=[cw * 0.18, -ch * 0.34, cw * 0.18, ch * 0.34], width=0.9)
                Color(1.0, 0.96, 0.88, alpha)
                draw_btc_emblem(-cw * 0.24, 0, ch * 0.30, lw=max(1.0, 1.3 * sc))
                PopMatrix()

                cp["lbl"].center = (mx + cw * 0.01, my)
                cp["lbl"].font_size = f"{max(6.0, 10.5 * sc):.1f}sp"
                cp["lbl"].color = (1.0, 0.97, 0.90, alpha)
            self.coupons = alive

class CardBox(BoxLayout):
    def __init__(self, bg=(0.08, 0.065, 0.055, 0.92), border=(0.42, 0.26, 0.12, 0.85), glow=(0.95, 0.52, 0.08, 0.045), radius=14, **kwargs):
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
            Color(0.16, 0.12, 0.09, 0.9)
            self._bg = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(2)])
            self._c_fg = Color(0.97, 0.56, 0.08, 0.95)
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


class SunActionButton(ButtonBehavior, CardBox):
    def __init__(self, **kwargs):
        super().__init__(
            orientation="horizontal", bg=(0.24, 0.14, 0.06, 0.98), border=(0.96, 0.54, 0.08, 0.95),
            glow=(0.98, 0.56, 0.08, 0.08), radius=14, padding=[dp(14), dp(8)], spacing=dp(10),
            size_hint_y=None, height=dp(56), **kwargs
        )
        dot_box = Widget(size_hint=(None, None), size=(dp(12), dp(12)), pos_hint={"center_y": 0.5})
        with dot_box.canvas:
            self._dot_c = Color(0.98, 0.58, 0.10, 1)
            self._dot = Ellipse(pos=dot_box.pos, size=dot_box.size)
        dot_box.bind(pos=lambda w, _: setattr(self._dot, "pos", w.pos))
        self.add_widget(dot_box)

        txt_col = BoxLayout(orientation="vertical", spacing=dp(1))
        self.main_lbl = Label(text="ЗАЖЕЧЬ СОЛНЦЕ BITCOIN", bold=True, font_size="13.5sp", color=(0.99, 0.68, 0.18, 1), halign="left", valign="bottom")
        self.sub_lbl = Label(text="Сбор купонов в P2P-кубышку + соло-блок BTC", font_size="10.5sp", color=(0.78, 0.75, 0.72, 1), halign="left", valign="top")
        self.main_lbl.bind(size=self.main_lbl.setter("text_size"))
        self.sub_lbl.bind(size=self.sub_lbl.setter("text_size"))
        txt_col.add_widget(self.main_lbl)
        txt_col.add_widget(self.sub_lbl)
        self.add_widget(txt_col)

        self.state_lbl = Label(text="Пуск", bold=True, font_size="12.5sp", color=(0.99, 0.68, 0.18, 1), size_hint_x=None, width=dp(52), halign="right", valign="middle")
        self.state_lbl.bind(size=self.state_lbl.setter("text_size"))
        self.add_widget(self.state_lbl)

    def set_active(self, active: bool):
        if active:
            self.set_colors((0.08, 0.24, 0.17, 0.98), (0.18, 0.68, 0.42, 0.95), (0.20, 0.88, 0.52, 0.09))
            self._dot_c.rgba = (0.25, 0.90, 0.55, 1)
            self.main_lbl.text = "СОЛНЦЕ В СЕТИ BITCOIN"
            self.main_lbl.color = (0.30, 0.92, 0.58, 1)
            self.state_lbl.text = "В игре"
            self.state_lbl.color = (0.30, 0.92, 0.58, 1)
        else:
            self.set_colors((0.24, 0.14, 0.06, 0.98), (0.96, 0.54, 0.08, 0.95), (0.98, 0.56, 0.08, 0.08))
            self._dot_c.rgba = (0.98, 0.58, 0.10, 1)
            self.main_lbl.text = "ЗАЖЕЧЬ СОЛНЦЕ BITCOIN"
            self.main_lbl.color = (0.99, 0.68, 0.18, 1)
            self.state_lbl.text = "Пуск"
            self.state_lbl.color = (0.99, 0.68, 0.18, 1)



class LOTMinerApp(App):
    def build(self):
        self.running = False
        self.tickets_sent = 0
        self.shares_found = 0
        self.btc_blocks_found = 0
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
        self.solar_widget = RealisticBitcoinSunWidget()
        root.add_widget(self.solar_widget)

        screen = BoxLayout(orientation="vertical", padding=[dp(12), dp(10), dp(12), dp(10)], spacing=dp(6))

        top_grid = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(60), spacing=dp(4))
        row1 = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(28), spacing=dp(5))
        row2 = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(28), spacing=dp(5))

        pill_spd = CardBox(bg=(0.07, 0.20, 0.16, 0.92), border=(0.18, 0.60, 0.42, 0.85), radius=12, padding=[dp(6), 0], size_hint_x=0.34)
        self.speed_pill = Label(text="0.0 kH/s", bold=True, font_size="10.5sp", color=(0.25, 0.92, 0.58, 1))
        pill_spd.add_widget(self.speed_pill)

        pill_tkt = CardBox(bg=(0.14, 0.10, 0.06, 0.92), border=(0.65, 0.42, 0.14, 0.85), radius=12, padding=[dp(6), 0], size_hint_x=0.33)
        self.tickets_lbl = Label(text="Билетов: 0", bold=True, font_size="10.5sp", color=(0.99, 0.74, 0.24, 1))
        pill_tkt.add_widget(self.tickets_lbl)

        pill_shr = CardBox(bg=(0.12, 0.09, 0.07, 0.92), border=(0.55, 0.36, 0.16, 0.85), radius=12, padding=[dp(6), 0], size_hint_x=0.33)
        self.shares_lbl = Label(text="Шар: 0", bold=True, font_size="10.5sp", color=(0.95, 0.78, 0.48, 1))
        pill_shr.add_widget(self.shares_lbl)

        for p in (pill_spd, pill_tkt, pill_shr):
            row1.add_widget(p)

        pill_blk = CardBox(bg=(0.16, 0.08, 0.07, 0.92), border=(0.78, 0.32, 0.25, 0.85), radius=12, padding=[dp(6), 0], size_hint_x=0.46)
        self.blocks_lbl = Label(text="Блоков BTC: 0", bold=True, font_size="10.5sp", color=(1.0, 0.58, 0.45, 1))
        pill_blk.add_widget(self.blocks_lbl)

        pill_won = CardBox(bg=(0.14, 0.10, 0.05, 0.94), border=(0.82, 0.52, 0.15, 0.90), radius=12, padding=[dp(6), 0], size_hint_x=0.54)
        self.won_lbl = Label(text="Баланс: 0 LOT", bold=True, font_size="10.5sp", color=(1.0, 0.84, 0.30, 1))
        pill_won.add_widget(self.won_lbl)

        row2.add_widget(pill_blk)
        row2.add_widget(pill_won)
        top_grid.add_widget(row1)
        top_grid.add_widget(row2)
        screen.add_widget(top_grid)

        wallet_card = CardBox(orientation="vertical", bg=(0.08, 0.065, 0.052, 0.92), border=(0.48, 0.30, 0.13, 0.85), radius=14, padding=[dp(10), dp(6)], spacing=dp(4), size_hint_y=None, height=dp(74))
        cap_row = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(20), spacing=dp(4))
        addr_cap = Label(text="BTC-адрес:", font_size="11sp", color=(0.88, 0.84, 0.78, 1), halign="left", valign="middle")
        addr_cap.bind(size=addr_cap.setter("text_size"))

        self.core_btn = Button(text="Ядра: 4", font_size="10sp", bold=True, color=(0.99, 0.74, 0.24, 1), background_normal="", background_color=(0.24, 0.16, 0.07, 0.95), size_hint_x=None, width=dp(66))
        self.core_btn.bind(on_press=self.cycle_cores)

        self.node_btn = Button(text="P2P: 1 [+]", font_size="10sp", bold=True, color=(0.25, 0.92, 0.58, 1), background_normal="", background_color=(0.07, 0.22, 0.17, 0.95), size_hint_x=None, width=dp(82))
        self.node_btn.bind(on_press=self.open_p2p_popup)

        cap_row.add_widget(addr_cap)
        cap_row.add_widget(self.core_btn)
        cap_row.add_widget(self.node_btn)
        wallet_card.add_widget(cap_row)

        self.addr_input = TextInput(
            text=self.load_wallet(), hint_text="Вставьте BTC-адрес (1... или bc1...)", multiline=False, font_size="13sp",
            background_normal="", background_active="", background_disabled_normal="",
            background_color=(0.045, 0.038, 0.032, 0.96), foreground_color=(0.98, 0.95, 0.90, 1),
            disabled_foreground_color=(0.84, 0.80, 0.74, 1), hint_text_color=(0.52, 0.48, 0.42, 1),
            cursor_color=(0.98, 0.60, 0.12, 1), padding=[dp(10), dp(8)], size_hint_y=None, height=dp(36),
        )
        wallet_card.add_widget(self.addr_input)
        screen.add_widget(wallet_card)

        screen.add_widget(Widget(size_hint_y=1.0))

        self.pilot_btn = SunActionButton()
        self.pilot_btn.bind(on_press=self.toggle_mining)
        screen.add_widget(self.pilot_btn)
        self.prog_bar = RoundProgress()
        screen.add_widget(self.prog_bar)

        engine_tag = "ARMv8 Crypto" if C_MINER else "Python"
        log_box = CardBox(bg=(0.05, 0.04, 0.035, 0.92), border=(0.30, 0.20, 0.12, 0.78), radius=10, padding=dp(7), size_hint_y=None, height=dp(44))
        self.log_lbl = Label(text=f"[{time.strftime('%H:%M:%S')}] Движок: {engine_tag} ({self.active_cores} яд.). Нажмите Пуск.", font_size="11sp", color=(0.88, 0.85, 0.80, 1), halign="left", valign="middle")
        self.log_lbl.bind(size=self.log_lbl.setter("text_size"))
        log_box.add_widget(self.log_lbl)
        screen.add_widget(log_box)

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
            lot_h = self.p2p.lot_height

        info = Label(
            text=f"Ваш P2P-узел: {my_addr} | Блок LOT: #{lot_h}\nАктивных узлов: {alive_cnt} (в базе: {known_cnt})\nДобавьте IP телефона друга или узла:",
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
                self.ui_update(log_text=f"Добавлен новый узел P2P: {val}")
            pop.dismiss()

        btn_copy.bind(on_press=_copy)
        btn_add.bind(on_press=_add)
        pop.open()

    def on_pause(self):
        self.solar_widget.paused = True
        return True

    def on_resume(self):
        self.solar_widget.paused = False

    def on_stop(self):
        self.running = False
        self.solar_widget.active = False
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

    def ui_update(self, speed_text=None, log_text=None, tickets=None, shares=None, blocks=None, prog=None, prog_col=None, won=None):
        def _upd(_dt):
            if speed_text is not None:
                self.speed_pill.text = speed_text
            if log_text is not None:
                self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] {log_text}"
            if tickets is not None:
                self.tickets_lbl.text = f"Билетов: {tickets}"
            if shares is not None:
                self.shares_lbl.text = f"Шар: {shares}"
            if blocks is not None:
                self.blocks_lbl.text = f"Блоков BTC: {blocks}"
            if won is not None:
                self.won_lbl.text = f"Баланс: {won} LOT"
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
            self.solar_widget.active = True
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
            self.solar_widget.active = False
            self.addr_input.disabled = False
            self.core_btn.disabled = False
            self.pilot_btn.set_active(False)
            set_android_background_mode(False)
            if self.pool_sock:
                try:
                    self.pool_sock.close()
                except Exception:
                    pass
            self.ui_update(speed_text="0.0 kH/s", log_text="Солнце остановлено.", prog=0.0)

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
            eng = "ARMv8 Crypto" if C_MINER else "Python"
            self.ui_update(log_text=f"{host} | {eng} ({self.active_cores} яд.)...", prog=0.05, prog_col=(0.98, 0.60, 0.12, 0.95))
            try:
                p_sock.sendall(b'{"id":1,"method":"mining.subscribe","params":["LOT_Solar_HW/2.0"]}\n')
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
                        prog_col=(0.25, 0.92, 0.58, 0.95) if ticket_ready else (0.98, 0.60, 0.12, 0.95),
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
                            self.ui_update(log_text="Новый блок BTC! Купоны летят к Солнцу...", prog=0.08, prog_col=(0.98, 0.60, 0.12, 0.95))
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
                batch = 1000000
                found_c.value = 0
                step = C_MINER.mine_batch(prefix, nonce, batch, ctypes.byref(found_c))
                if step > 0:
                    win_nonce = found_c.value
                    header = prefix + struct.pack("<I", win_nonce)
                    h = dsha(header)[::-1]
                    self.shares_found += 1
                    if int.from_bytes(h, "big") <= btc_target and self.pool_sock:
                        try:
                            n_hex = struct.pack("<I", win_nonce).hex()
                            sub = json.dumps({"id": 4, "method": "mining.submit", "params": [wallet, job_id, en2, ntime, n_hex]}) + "\n"
                            self.pool_sock.sendall(sub.encode())
                            self.btc_blocks_found += 1
                            self.ui_update(blocks=self.btc_blocks_found, log_text="ДЖЕКПОТ! Найден соло-блок Bitcoin!")
                        except Exception:
                            pass
                    if prevhash != self.last_ticket_prevhash:
                        self.last_ticket_prevhash = prevhash
                        ok, ans = self.p2p.submit_share(wallet, header.hex(), broadcast=True)
                        if ok:
                            self.tickets_sent += 1
                        threading.Thread(target=self.fetch_lot_stats, daemon=True).start()
                        self.ui_update(
                            tickets=self.tickets_sent, shares=self.shares_found,
                            log_text=f"Купон у Солнца ({ans}).",
                            prog=1.0, prog_col=(0.25, 0.92, 0.58, 0.95),
                        )
                    else:
                        self.ui_update(shares=self.shares_found)
                    nonce = (win_nonce + 1) & 0xffffffff
                    with self.hash_lock:
                        self.total_hashes += step
                else:
                    nonce = (nonce + batch) & 0xffffffff
                    with self.hash_lock:
                        self.total_hashes += batch
                time.sleep(0.0001)
            else:
                for _ in range(15000):
                    if not self.running or self.job_version != local_ver:
                        break
                    nonce = (nonce + 1) & 0xffffffff
                    header = prefix + struct.pack("<I", nonce)
                    h = dsha(header)[::-1]
                    if h[0] == 0 and h[1] == 0 and h[2] < 16:
                        self.shares_found += 1
                        if prevhash != self.last_ticket_prevhash:
                            self.last_ticket_prevhash = prevhash
                            ok, ans = self.p2p.submit_share(wallet, header.hex(), broadcast=True)
                            if ok:
                                self.tickets_sent += 1
                            threading.Thread(target=self.fetch_lot_stats, daemon=True).start()
                            self.ui_update(tickets=self.tickets_sent, shares=self.shares_found, log_text=f"Купон у Солнца ({ans}).", prog=1.0, prog_col=(0.25, 0.92, 0.58, 0.95))
                        else:
                            self.ui_update(shares=self.shares_found)
                with self.hash_lock:
                    self.total_hashes += 15000
                time.sleep(0.001)

if __name__ == "__main__":
    LOTMinerApp().run()

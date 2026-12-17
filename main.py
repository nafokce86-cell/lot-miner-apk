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

Window.clearcolor = (0.025, 0.022, 0.032, 1)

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

class BitcoinSolarSystemWidget(Widget):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.active = False
        self.paused = False
        self.t = 0.0
        self.stars = [
            (random.random(), random.random(), random.uniform(0.8, 1.8), random.uniform(0, math.tau))
            for _ in range(36)
        ]
        self.planets = [
            {"rx": 0.24, "ry": 0.14, "speed": 0.55, "phase": 0.2, "r": 5.5, "col": (0.28, 0.85, 0.72)},
            {"rx": 0.31, "ry": 0.18, "speed": -0.40, "phase": 1.8, "r": 7.0, "col": (0.98, 0.65, 0.20)},
            {"rx": 0.38, "ry": 0.22, "speed": 0.32, "phase": 3.5, "r": 6.2, "col": (0.55, 0.68, 1.00)},
            {"rx": 0.44, "ry": 0.26, "speed": -0.25, "phase": 4.9, "r": 8.0, "col": (0.95, 0.42, 0.38)},
            {"rx": 0.48, "ry": 0.30, "speed": 0.20, "phase": 5.7, "r": 5.0, "col": (0.85, 0.58, 0.98)},
        ]
        self.coupons = []
        self.spawn_timer = 0.0
        self.lbl_btc = Label(
            text="₿", bold=True, font_size="34sp", color=(1.0, 0.97, 0.88, 1.0)
        )
        self.lbl_sub = Label(
            text="BITCOIN SUN", bold=True, font_size="8.5sp", color=(1.0, 0.92, 0.74, 0.92)
        )
        self.add_widget(self.lbl_btc)
        self.add_widget(self.lbl_sub)
        Clock.schedule_interval(self._step, 1.0 / 30.0)

    def _planet_pos(self, p, cx, cy, base_dim):
        ang = p["phase"] + self.t * p["speed"] * (1.35 if self.active else 0.75)
        px = cx + math.cos(ang) * (base_dim * p["rx"])
        py = cy + math.sin(ang) * (base_dim * p["ry"])
        return px, py

    def _spawn_coupon(self, cx, cy, base_dim):
        p = random.choice(self.planets)
        sx, sy = self._planet_pos(p, cx, cy, base_dim)
        self.coupons.append({
            "sx": sx, "sy": sy,
            "prog": 0.0,
            "speed": random.uniform(0.45, 0.75) if self.active else random.uniform(0.28, 0.45),
            "arc": random.uniform(-dp(28), dp(28)),
            "tilt0": random.uniform(-25, 25),
        })

    def _step(self, dt):
        if self.paused:
            return
        self.t += dt
        w = self.width if self.width > 10 else Window.width
        h = self.height if self.height > 10 else Window.height
        cx, cy = self.center_x, self.center_y + dp(6)
        base_dim = min(w, h * 1.15)
        pulse = 0.5 + 0.5 * math.sin(self.t * (3.2 if self.active else 1.5))

        self.spawn_timer += dt
        interval = 0.42 if self.active else 1.15
        if self.spawn_timer >= interval and len(self.coupons) < 14:
            self.spawn_timer = 0.0
            self._spawn_coupon(cx, cy, base_dim)

        self.canvas.before.clear()
        with self.canvas.before:
            for sx, sy, sr, sph in self.stars:
                tw = 0.25 + 0.55 * (0.5 + 0.5 * math.sin(self.t * 1.8 + sph))
                Color(0.95, 0.92, 1.0, tw * 0.45)
                Ellipse(pos=(self.x + sx * w, self.y + sy * h), size=(dp(sr), dp(sr)))

            for p in self.planets:
                rx = base_dim * p["rx"]
                ry = base_dim * p["ry"]
                Color(0.97, 0.58, 0.12, 0.14 if self.active else 0.08)
                Line(ellipse=(cx - rx, cy - ry, rx * 2, ry * 2), width=1.0)

            sun_r = dp(38) + dp(2.2) * pulse
            corona_boost = 1.25 if self.active else 0.85
            Color(0.98, 0.48, 0.06, 0.06 * corona_boost)
            Ellipse(pos=(cx - sun_r * 2.35, cy - sun_r * 2.35), size=(sun_r * 4.7, sun_r * 4.7))
            Color(0.98, 0.54, 0.08, 0.12 * corona_boost)
            Ellipse(pos=(cx - sun_r * 1.75, cy - sun_r * 1.75), size=(sun_r * 3.5, sun_r * 3.5))
            Color(0.99, 0.60, 0.10, 0.24 * corona_boost)
            Ellipse(pos=(cx - sun_r * 1.32, cy - sun_r * 1.32), size=(sun_r * 2.64, sun_r * 2.64))

            Color(0.96, 0.52, 0.06, 1.0)
            Ellipse(pos=(cx - sun_r, cy - sun_r), size=(sun_r * 2, sun_r * 2))
            Color(1.0, 0.72, 0.16, 0.92)
            Ellipse(pos=(cx - sun_r * 0.84, cy - sun_r * 0.84), size=(sun_r * 1.68, sun_r * 1.68))
            Color(1.0, 0.90, 0.60, 0.70)
            Line(circle=(cx, cy, sun_r * 1.04), width=1.3)

            for p in self.planets:
                px, py = self._planet_pos(p, cx, cy, base_dim)
                pr = dp(p["r"])
                c = p["col"]
                Color(c[0], c[1], c[2], 0.25)
                Ellipse(pos=(px - pr * 1.7, py - pr * 1.7), size=(pr * 3.4, pr * 3.4))
                Color(c[0], c[1], c[2], 0.95)
                Ellipse(pos=(px - pr, py - pr), size=(pr * 2, pr * 2))

            alive_coupons = []
            for cp in self.coupons:
                cp["prog"] += cp["speed"] * dt
                t_p = cp["prog"]
                if t_p >= 1.0:
                    continue
                alive_coupons.append(cp)
                mx = cp["sx"] * (1.0 - t_p) + cx * t_p
                my = cp["sy"] * (1.0 - t_p) + cy * t_p + math.sin(t_p * math.pi) * cp["arc"]
                sc = 1.0 - 0.52 * t_p
                cw, ch = dp(24) * sc, dp(11) * sc
                alpha = min(1.0, t_p * 4.0) * (1.0 - max(0.0, (t_p - 0.78) / 0.22))
                PushMatrix()
                Translate(mx, my, 0)
                Rotate(angle=cp["tilt0"] + t_p * 110.0, axis=(0, 0, 1))
                Color(1.0, 0.75, 0.18, alpha * 0.35)
                RoundedRectangle(pos=(-cw * 0.62, -ch * 0.65), size=(cw * 1.24, ch * 1.30), radius=[dp(4) * sc])
                Color(0.98, 0.62, 0.10, alpha)
                RoundedRectangle(pos=(-cw * 0.5, -ch * 0.5), size=(cw, ch), radius=[dp(3) * sc])
                Color(1.0, 0.95, 0.75, alpha)
                Line(circle=(-cw * 0.22, 0, ch * 0.25), width=0.9)
                PopMatrix()
            self.coupons = alive_coupons

        self.lbl_btc.center = (cx, cy + dp(4))
        self.lbl_sub.center = (cx, cy - dp(21))


class CardBox(BoxLayout):
    def __init__(self, bg=(0.08, 0.07, 0.10, 0.92), border=(0.35, 0.24, 0.14, 0.85), glow=(0.95, 0.55, 0.09, 0.045), radius=14, **kwargs):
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
            Color(0.14, 0.12, 0.18, 0.9)
            self._bg = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(2)])
            self._c_fg = Color(0.97, 0.58, 0.10, 0.95)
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
            orientation="horizontal", bg=(0.24, 0.15, 0.07, 0.98), border=(0.96, 0.56, 0.10, 0.95),
            glow=(0.98, 0.58, 0.10, 0.08), radius=14, padding=[dp(14), dp(8)], spacing=dp(10),
            size_hint_y=None, height=dp(56), **kwargs
        )
        dot_box = Widget(size_hint=(None, None), size=(dp(12), dp(12)), pos_hint={"center_y": 0.5})
        with dot_box.canvas:
            self._dot_c = Color(0.98, 0.60, 0.12, 1)
            self._dot = Ellipse(pos=dot_box.pos, size=dot_box.size)
        dot_box.bind(pos=lambda w, _: setattr(self._dot, "pos", w.pos))
        self.add_widget(dot_box)

        txt_col = BoxLayout(orientation="vertical", spacing=dp(1))
        self.main_lbl = Label(text="ЗАЖЕЧЬ СОЛНЦЕ BITCOIN", bold=True, font_size="13.5sp", color=(0.99, 0.68, 0.18, 1), halign="left", valign="bottom")
        self.sub_lbl = Label(text="Сбор купонов в P2P-кубышку + соло-блок BTC", font_size="10.5sp", color=(0.76, 0.74, 0.80, 1), halign="left", valign="top")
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
            self.set_colors((0.24, 0.15, 0.07, 0.98), (0.96, 0.56, 0.10, 0.95), (0.98, 0.58, 0.10, 0.08))
            self._dot_c.rgba = (0.98, 0.60, 0.12, 1)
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
        self.solar_widget = BitcoinSolarSystemWidget()
        root.add_widget(self.solar_widget)

        screen = BoxLayout(orientation="vertical", padding=[dp(12), dp(10), dp(12), dp(10)], spacing=dp(6))

        top_grid = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(62), spacing=dp(5))
        row1 = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(28), spacing=dp(5))
        row2 = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(28), spacing=dp(5))

        pill_spd = CardBox(bg=(0.07, 0.20, 0.16, 0.92), border=(0.18, 0.60, 0.42, 0.85), radius=12, padding=[dp(6), 0], size_hint_x=0.34)
        self.speed_pill = Label(text="0.0 kH/s", bold=True, font_size="10.5sp", color=(0.25, 0.92, 0.58, 1))
        pill_spd.add_widget(self.speed_pill)

        pill_tkt = CardBox(bg=(0.14, 0.10, 0.06, 0.92), border=(0.65, 0.42, 0.14, 0.85), radius=12, padding=[dp(6), 0], size_hint_x=0.33)
        self.tickets_lbl = Label(text="Билетов: 0", bold=True, font_size="10.5sp", color=(0.99, 0.74, 0.24, 1))
        pill_tkt.add_widget(self.tickets_lbl)

        pill_shr = CardBox(bg=(0.09, 0.10, 0.16, 0.92), border=(0.32, 0.45, 0.78, 0.85), radius=12, padding=[dp(6), 0], size_hint_x=0.33)
        self.shares_lbl = Label(text="Шар: 0", bold=True, font_size="10.5sp", color=(0.58, 0.76, 1.0, 1))
        pill_shr.add_widget(self.shares_lbl)

        for p in (pill_spd, pill_tkt, pill_shr):
            row1.add_widget(p)

        pill_blk = CardBox(bg=(0.16, 0.08, 0.10, 0.92), border=(0.78, 0.32, 0.35, 0.85), radius=12, padding=[dp(6), 0], size_hint_x=0.46)
        self.blocks_lbl = Label(text="Блоков BTC: 0", bold=True, font_size="10.5sp", color=(1.0, 0.55, 0.50, 1))
        pill_blk.add_widget(self.blocks_lbl)

        pill_won = CardBox(bg=(0.14, 0.10, 0.05, 0.94), border=(0.82, 0.52, 0.15, 0.90), radius=12, padding=[dp(6), 0], size_hint_x=0.54)
        self.won_lbl = Label(text="Баланс: 0 LOT", bold=True, font_size="10.5sp", color=(1.0, 0.84, 0.30, 1))
        pill_won.add_widget(self.won_lbl)

        row2.add_widget(pill_blk)
        row2.add_widget(pill_won)
        top_grid.add_widget(row1)
        top_grid.add_widget(row2)
        screen.add_widget(top_grid)

        screen.add_widget(Widget(size_hint_y=1.0))

        wallet_card = CardBox(orientation="vertical", bg=(0.075, 0.068, 0.095, 0.92), border=(0.42, 0.28, 0.15, 0.85), radius=14, padding=[dp(10), dp(7)], spacing=dp(5), size_hint_y=None, height=dp(76))
        cap_row = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(20), spacing=dp(4))
        addr_cap = Label(text="BTC-адрес:", font_size="11sp", color=(0.86, 0.84, 0.90, 1), halign="left", valign="middle")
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
            background_color=(0.04, 0.038, 0.055, 0.96), foreground_color=(0.96, 0.95, 0.98, 1),
            disabled_foreground_color=(0.82, 0.80, 0.86, 1), hint_text_color=(0.48, 0.46, 0.54, 1),
            cursor_color=(0.98, 0.60, 0.12, 1), padding=[dp(10), dp(8)], size_hint_y=None, height=dp(36),
        )
        wallet_card.add_widget(self.addr_input)
        screen.add_widget(wallet_card)

        self.pilot_btn = SunActionButton()
        self.pilot_btn.bind(on_press=self.toggle_mining)
        screen.add_widget(self.pilot_btn)
        self.prog_bar = RoundProgress()
        screen.add_widget(self.prog_bar)

        engine_tag = "C-ядро ARM" if C_MINER else "Python"
        log_box = CardBox(bg=(0.045, 0.042, 0.062, 0.92), border=(0.26, 0.20, 0.34, 0.78), radius=10, padding=dp(7), size_hint_y=None, height=dp(46))
        self.log_lbl = Label(text=f"[{time.strftime('%H:%M:%S')}] Движок: {engine_tag} ({self.active_cores} яд.). Нажмите Пуск.", font_size="11sp", color=(0.86, 0.85, 0.90, 1), halign="left", valign="middle")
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

        info = Label(
            text=f"Ваш P2P-узел: {my_addr}\nАктивных планет-соседей: {alive_cnt} (в базе: {known_cnt})\nДобавьте IP телефона друга или узла:",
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
                self.ui_update(log_text=f"Добавлена новая планета P2P: {val}")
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
            eng = "C-ядро" if C_MINER else "Python"
            self.ui_update(log_text=f"{host} | {eng} ({self.active_cores} яд.)...", prog=0.05, prog_col=(0.98, 0.60, 0.12, 0.95))
            try:
                p_sock.sendall(b'{"id":1,"method":"mining.subscribe","params":["LOT_Solar_C/1.6"]}\n')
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
                            self.ui_update(log_text="Новый блок BTC! Планеты шлют купоны...", prog=0.08, prog_col=(0.98, 0.60, 0.12, 0.95))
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
                time.sleep(0.001)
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

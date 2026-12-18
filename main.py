import json
import math
import os
import random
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

from lot_p2p import get_local_ip

Window.clearcolor = (0.020, 0.015, 0.012, 1)
Window.softinput_mode = "below_target"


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


def _draw_btc_glyph_strokes(cx, cy, r, lw):
    x_left = cx - r * 0.25
    x_bar = cx - r * 0.14
    y_top = cy + r * 0.44
    y_bot = cy - r * 0.44
    y_mid = cy + r * 0.03
    tick = r * 0.18
    t1_x = cx - r * 0.07
    t2_x = cx + r * 0.11

    Line(points=[t1_x, y_top + tick, t1_x, y_top], width=lw, cap="square")
    Line(points=[t2_x, y_top + tick, t2_x, y_top], width=lw, cap="square")
    Line(points=[t1_x, y_bot, t1_x, y_bot - tick], width=lw, cap="square")
    Line(points=[t2_x, y_bot, t2_x, y_bot - tick], width=lw, cap="square")

    Line(points=[x_left, y_top, cx + r * 0.14, y_top], width=lw, cap="square")
    Line(points=[x_left, y_bot, cx + r * 0.18, y_bot], width=lw, cap="square")
    Line(points=[x_bar, y_top, x_bar, y_bot], width=lw * 1.15, cap="square")
    Line(points=[x_bar, y_mid, cx + r * 0.16, y_mid], width=lw, cap="square")

    top_h = y_top - y_mid
    bot_h = y_mid - y_bot
    Line(ellipse=(cx - r * 0.02, y_mid, r * 0.34, top_h, -90, 90), width=lw)
    Line(ellipse=(cx - r * 0.02, y_bot, r * 0.40, bot_h, -90, 90), width=lw)


def draw_glowing_btc_emblem(cx, cy, radius, pulse=0.5, is_coupon=False):
    if is_coupon:
        Color(1.0, 0.96, 0.88, 0.95)
        _draw_btc_glyph_strokes(cx, cy, radius, lw=max(1.1, radius * 0.15))
        return

    base_lw = max(2.8, radius * 0.145)
    glow_boost = 0.85 + 0.30 * pulse
    for mult, alpha in ((3.4, 0.08), (2.4, 0.16), (1.65, 0.30)):
        Color(1.0, 0.44, 0.04, alpha * glow_boost)
        _draw_btc_glyph_strokes(cx, cy, radius, lw=base_lw * mult)

    Color(1.0, 0.60, 0.10, 0.98)
    _draw_btc_glyph_strokes(cx, cy, radius, lw=base_lw)

    Color(1.0, 0.84, 0.35, 0.95)
    _draw_btc_glyph_strokes(cx, cy, radius, lw=base_lw * 0.42)

class BlackHoleBitcoinWidget(Widget):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.active = False
        self.paused = False
        self.t = 0.0
        self.vortex = [
            {
                "ang": i * (math.tau / 16.0),
                "spd": random.uniform(1.1, 2.2),
                "ph": random.uniform(0, math.tau),
                "sz": random.uniform(0.85, 1.35),
            }
            for i in range(16)
        ]
        self.coupons = []
        self.spawn_timer = 0.0
        Clock.schedule_interval(self._step, 1.0 / 30.0)

    def _spawn_coupon(self, cx, cy, w, h):
        ang = random.uniform(0, math.tau)
        dist = max(w, h) * 0.56
        lbl = Label(text="LOT", bold=True, font_size="10sp", color=(1, 1, 1, 1))
        self.add_widget(lbl)
        self.coupons.append({
            "ang": ang,
            "dist0": dist,
            "prog": 0.0,
            "speed": random.uniform(0.30, 0.48) if self.active else random.uniform(0.18, 0.30),
            "spin_dir": random.choice([-1.0, 1.0]),
            "swirl": random.uniform(2.6, 4.2),
            "lbl": lbl,
        })

    def _step(self, dt):
        if self.paused:
            return
        self.t += dt
        w = self.width if self.width > 10 else Window.width
        h = self.height if self.height > 10 else Window.height
        cx, cy = self.center_x, self.center_y - dp(10)
        pulse = 0.5 + 0.5 * math.sin(self.t * (2.8 if self.active else 1.4))

        self.spawn_timer += dt
        interval = 0.50 if self.active else 1.20
        if self.spawn_timer >= interval and len(self.coupons) < 12:
            self.spawn_timer = 0.0
            self._spawn_coupon(cx, cy, w, h)

        self.canvas.before.clear()
        with self.canvas.before:
            bh_r = dp(52) + dp(1.8) * pulse
            boost = 1.25 if self.active else 0.85

            for step_i in range(10, 0, -1):
                k = 1.0 + step_i * 0.22
                a = (0.015 * (11 - step_i)) * boost
                Color(0.98, 0.42 + step_i * 0.014, 0.04, a)
                Ellipse(pos=(cx - bh_r * k, cy - bh_r * k), size=(bh_r * 2 * k, bh_r * 2 * k))

            spin_spd = 1.4 if self.active else 0.45
            for fl in self.vortex:
                ang = fl["ang"] + self.t * spin_spd + math.sin(self.t * 0.5 + fl["ph"]) * 0.2
                wave = 0.5 + 0.5 * math.sin(self.t * fl["spd"] + fl["ph"])
                dist = bh_r * (1.02 + 0.24 * wave * fl["sz"] * (1.2 if self.active else 0.8))
                fr = bh_r * (0.24 + 0.12 * wave)
                fx = cx + math.cos(ang) * dist
                fy = cy + math.sin(ang) * dist
                Color(1.0, 0.50, 0.05, (0.18 + 0.16 * wave) * boost)
                Ellipse(pos=(fx - fr, fy - fr), size=(fr * 2, fr * 2))

            Color(1.0, 0.58, 0.10, 0.85 * boost)
            Line(circle=(cx, cy, bh_r * 1.06), width=2.2)
            Color(1.0, 0.78, 0.28, 0.65 * boost)
            Line(circle=(cx, cy, bh_r * 1.01), width=1.2)

            Color(0.015, 0.012, 0.010, 1.0)
            Ellipse(pos=(cx - bh_r, cy - bh_r), size=(bh_r * 2, bh_r * 2))
            Color(0.06, 0.045, 0.035, 0.65)
            Ellipse(pos=(cx - bh_r * 0.84, cy - bh_r * 0.84), size=(bh_r * 1.68, bh_r * 1.68))
            Color(0.01, 0.008, 0.006, 0.98)
            Ellipse(pos=(cx - bh_r * 0.72, cy - bh_r * 0.72), size=(bh_r * 1.44, bh_r * 1.44))

            draw_glowing_btc_emblem(cx, cy, bh_r * 0.56, pulse=pulse, is_coupon=False)

            alive = []
            for cp in self.coupons:
                cp["prog"] += cp["speed"] * dt
                tp = cp["prog"]
                if tp >= 1.0:
                    self.remove_widget(cp["lbl"])
                    continue
                alive.append(cp)

                ease_in = tp * tp
                cur_dist = cp["dist0"] * (1.0 - ease_in)
                cur_ang = cp["ang"] + cp["spin_dir"] * cp["swirl"] * ease_in
                mx = cx + math.cos(cur_ang) * cur_dist
                my = cy + math.sin(cur_ang) * cur_dist

                sc = max(0.12, 1.0 - 0.85 * ease_in)
                cw, ch = dp(64) * sc, dp(28) * sc
                alpha = min(1.0, tp * 4.5) * (1.0 - max(0.0, (tp - 0.82) / 0.18))
                rot_deg = math.degrees(cur_ang) + 90.0 * cp["spin_dir"]

                PushMatrix()
                Translate(mx, my, 0)
                Rotate(angle=rot_deg, axis=(0, 0, 1))
                Color(0.98, 0.52, 0.06, alpha * 0.32)
                RoundedRectangle(pos=(-cw * 0.56, -ch * 0.60), size=(cw * 1.12, ch * 1.20), radius=[dp(7) * sc])
                Color(0.94, 0.48, 0.05, alpha)
                RoundedRectangle(pos=(-cw * 0.5, -ch * 0.5), size=(cw, ch), radius=[dp(5) * sc])
                Color(1.0, 0.85, 0.55, alpha * 0.78)
                Line(rounded_rectangle=(-cw * 0.44, -ch * 0.40, cw * 0.88, ch * 0.80, dp(3) * sc), width=0.9)
                Color(0.02, 0.015, 0.012, alpha)
                notch_r = ch * 0.16
                Ellipse(pos=(-cw * 0.5 - notch_r, -notch_r), size=(notch_r * 2, notch_r * 2))
                Ellipse(pos=(cw * 0.5 - notch_r, -notch_r), size=(notch_r * 2, notch_r * 2))
                Color(1.0, 0.90, 0.65, alpha * 0.8)
                Line(points=[cw * 0.18, -ch * 0.34, cw * 0.18, ch * 0.34], width=0.9)
                draw_glowing_btc_emblem(-cw * 0.24, 0, ch * 0.32, is_coupon=True)
                PopMatrix()

                cp["lbl"].center = (mx, my)
                cp["lbl"].font_size = f"{max(5.0, 10.5 * sc):.1f}sp"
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
        self.main_lbl = Label(text="ЗАЖЕЧЬ ЧЁРНУЮ ДЫРУ BTC", bold=True, font_size="13sp", color=(0.99, 0.68, 0.18, 1), halign="left", valign="bottom")
        self.sub_lbl = Label(text="Фоновый майнинг 24/7 + засасывание купонов LOT", font_size="10sp", color=(0.78, 0.75, 0.72, 1), halign="left", valign="top")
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
            self.main_lbl.text = "ЧЁРНАЯ ДЫРА В СЕТИ BTC"
            self.main_lbl.color = (0.30, 0.92, 0.58, 1)
            self.state_lbl.text = "В игре"
            self.state_lbl.color = (0.30, 0.92, 0.58, 1)
        else:
            self.set_colors((0.24, 0.14, 0.06, 0.98), (0.96, 0.54, 0.08, 0.95), (0.98, 0.56, 0.08, 0.08))
            self._dot_c.rgba = (0.98, 0.58, 0.10, 1)
            self.main_lbl.text = "ЗАЖЕЧЬ ЧЁРНУЮ ДЫРУ BTC"
            self.main_lbl.color = (0.99, 0.68, 0.18, 1)
            self.state_lbl.text = "Пуск"
            self.state_lbl.color = (0.99, 0.68, 0.18, 1)



class LOTMinerApp(App):
    def build(self):
        self.running = False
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

        root = FloatLayout()
        self.bh_widget = BlackHoleBitcoinWidget()
        root.add_widget(self.bh_widget)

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

        self.core_btn = Button(text=f"Ядра: {self.active_cores}", font_size="10sp", bold=True, color=(0.99, 0.74, 0.24, 1), background_normal="", background_color=(0.24, 0.16, 0.07, 0.95), size_hint_x=None, width=dp(64))
        self.core_btn.bind(on_press=self.cycle_cores)

        self.node_btn = Button(text="P2P: 1 [+]", font_size="10sp", bold=True, color=(0.25, 0.92, 0.58, 1), background_normal="", background_color=(0.07, 0.22, 0.17, 0.95), size_hint_x=None, width=dp(78))
        self.node_btn.bind(on_press=self.open_p2p_popup)

        self.exit_btn = Button(text="Выйти", font_size="10sp", bold=True, color=(1.0, 0.55, 0.50, 1), background_normal="", background_color=(0.30, 0.10, 0.09, 0.95), size_hint_x=None, width=dp(54))
        self.exit_btn.bind(on_press=self.full_exit)

        cap_row.add_widget(addr_cap)
        cap_row.add_widget(self.core_btn)
        cap_row.add_widget(self.node_btn)
        cap_row.add_widget(self.exit_btn)
        wallet_card.add_widget(cap_row)

        self.addr_input = TextInput(
            text=saved_cfg.get("wallet", ""), hint_text="Вставьте BTC-адрес (1... или bc1...)", multiline=False, font_size="13sp",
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

        log_box = CardBox(bg=(0.05, 0.04, 0.035, 0.92), border=(0.30, 0.20, 0.12, 0.78), radius=10, padding=dp(7), size_hint_y=None, height=dp(44))
        self.log_lbl = Label(text=f"[{time.strftime('%H:%M:%S')}] Фоновый движок готов. Нажмите Пуск.", font_size="11sp", color=(0.88, 0.85, 0.80, 1), halign="left", valign="middle")
        self.log_lbl.bind(size=self.log_lbl.setter("text_size"))
        log_box.add_widget(self.log_lbl)
        screen.add_widget(log_box)

        root.add_widget(screen)
        set_android_background_mode(True)
        Clock.schedule_interval(self.poll_service_stats, 1.0)
        self.poll_service_stats(0)
        return root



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
        self.save_cfg(self.addr_input.text.strip(), self.running)
        self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] Выбрано ядер: {self.active_cores}"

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
                self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] Узел передан в фон: {val}"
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
            self.bh_widget.active = True
            self.addr_input.disabled = True
            self.core_btn.disabled = True
            self.pilot_btn.set_active(True)
        else:
            addr = self.addr_input.text.strip()
            self.save_cfg(addr, False)
            self.send_service_cmd({"action": "stop"})
            self.running = False
            self.bh_widget.active = False
            self.addr_input.disabled = False
            self.core_btn.disabled = False
            self.pilot_btn.set_active(False)
            self.speed_pill.text = "0.0 kH/s"
            self.prog_bar.set_progress(0.0)

    def full_exit(self, _instance):
        self.save_cfg(self.addr_input.text.strip(), False)
        self.send_service_cmd({"action": "exit"})
        set_android_background_mode(False)
        App.get_running_app().stop()

    def poll_service_stats(self, _dt):
        try:
            if not os.path.exists(self.stats_file):
                return
            with open(self.stats_file, "r", encoding="utf-8") as f:
                st = json.load(f)

            srv_run = bool(st.get("running", False))
            if srv_run != self.running:
                self.running = srv_run
                self.bh_widget.active = srv_run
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

            self.tickets_lbl.text = f"Билетов: {st.get('tickets_sent', 0)}"
            self.shares_lbl.text = f"Шар: {st.get('shares_found', 0)}"
            self.blocks_lbl.text = f"Блоков BTC: {st.get('btc_blocks_found', 0)}"
            self.won_lbl.text = f"Баланс: {st.get('won_lot', 0)} LOT"

            peers_cnt = int(st.get("peers_cnt", 0))
            self._last_peers_cnt = peers_cnt
            self._last_lot_h = int(st.get("lot_height", 0))
            self.node_btn.text = f"P2P: {peers_cnt + 1} [+]"

            t_ready = bool(st.get("ticket_ready", False))
            col = (0.25, 0.92, 0.58, 0.95) if t_ready else (0.98, 0.60, 0.12, 0.95)
            self.prog_bar.set_progress(float(st.get("prog", 0.0)), col)

            log_msg = st.get("log_text", "")
            if log_msg:
                self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] {log_msg}"
        except Exception:
            pass

    def on_pause(self):
        self.bh_widget.paused = True
        return True

    def on_resume(self):
        self.bh_widget.paused = False
        self.poll_service_stats(0)

if __name__ == "__main__":
    LOTMinerApp().run()

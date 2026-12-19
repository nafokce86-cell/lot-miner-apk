import json
import math
import os
import random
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
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget

from lot_p2p import get_local_ip
from miner_core import MinerEngine, get_android_data_dir

Window.clearcolor = (0.032, 0.038, 0.048, 1)
Window.softinput_mode = "below_target"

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
    die_buf = bytearray(96 * 96 * 4)
    inv = 2.0 / (sz - 1)
    for y in range(sz):
        ny = y * inv - 1.0
        for x in range(sz):
            nx = x * inv - 1.0
            sd = _btc_sdf(nx, ny)
            idx = (y * sz + x) * 4
            dist_out = max(0.0, sd)
            g_val = math.exp(-dist_out * 9.0) * max(0.0, 1.0 - dist_out * 1.40)
            glow_buf[idx] = 255
            glow_buf[idx + 1] = 172
            glow_buf[idx + 2] = 44
            glow_buf[idx + 3] = int(min(255, 225 * g_val))
            cov = max(0.0, min(1.0, 0.5 - sd / 0.014))
            if cov > 0.0:
                shine = max(0.0, min(1.0, 0.55 + ny * 0.48 - nx * 0.22))
                edge_hi = max(0.0, min(1.0, 1.0 + sd * 15.0))
                glyph_buf[idx] = int(min(255, 232 + 23 * shine + 14 * edge_hi))
                glyph_buf[idx + 1] = int(min(255, 146 + 64 * shine + 24 * edge_hi))
                glyph_buf[idx + 2] = int(min(255, 28 + 56 * shine + 32 * edge_hi))
                glyph_buf[idx + 3] = int(255 * cov)

    rng = random.Random(42)
    for y in range(96):
        for x in range(96):
            idx = (y * 96 + x) * 4
            grain = rng.randint(-10, 12)
            grad = int((y / 96.0) * 14 - (x / 96.0) * 8)
            die_buf[idx] = max(14, min(68, 30 + grain + grad))
            die_buf[idx + 1] = max(18, min(76, 36 + grain + grad))
            die_buf[idx + 2] = max(24, min(88, 46 + grain + grad))
            die_buf[idx + 3] = 255

    t_glyph = Texture.create(size=(sz, sz), colorfmt="rgba")
    t_glyph.blit_buffer(bytes(glyph_buf), colorfmt="rgba", bufferfmt="ubyte")
    t_glow = Texture.create(size=(sz, sz), colorfmt="rgba")
    t_glow.blit_buffer(bytes(glow_buf), colorfmt="rgba", bufferfmt="ubyte")
    t_die = Texture.create(size=(96, 96), colorfmt="rgba")
    t_die.blit_buffer(bytes(die_buf), colorfmt="rgba", bufferfmt="ubyte")
    return t_glyph, t_glow, t_die

BTC_GLYPH_TEX, BTC_GLOW_TEX, CHIP_DIE_TEX = build_hq_btc_textures()

def request_ignore_battery_opt(activity, Context):
    try:
        from jnius import autoclass
        Build = autoclass("android.os.Build")
        if Build.VERSION.SDK_INT < 23:
            return
        pm = activity.getSystemService(Context.POWER_SERVICE)
        pkg = activity.getPackageName()
        if not pm.isIgnoringBatteryOptimizations(pkg):
            Settings = autoclass("android.provider.Settings")
            Intent = autoclass("android.content.Intent")
            Uri = autoclass("android.net.Uri")
            intent = Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS)
            intent.setData(Uri.parse("package:" + pkg))
            activity.startActivity(intent)
    except Exception:
        pass

def set_android_background_mode(enable: bool, ask_battery: bool = False):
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
            if ask_battery:
                request_ignore_battery_opt(activity, Context)
            if not hasattr(set_android_background_mode, "wl"):
                pm = activity.getSystemService(Context.POWER_SERVICE)
                wl = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "BLTMiner::CPUWakeLock")
                wl.acquire()
                set_android_background_mode.wl = wl
            if not hasattr(set_android_background_mode, "wifi_lock"):
                wm = activity.getApplicationContext().getSystemService(Context.WIFI_SERVICE)
                wlock = wm.createWifiLock(3, "BLTMiner::WifiHighPerfLock")
                wlock.acquire()
                set_android_background_mode.wifi_lock = wlock
            if not hasattr(set_android_background_mode, "mcast_lock"):
                wm = activity.getApplicationContext().getSystemService(Context.WIFI_SERVICE)
                mlock = wm.createMulticastLock("BLTMiner::P2PMulticastLock")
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
        self.aux_pulses = []
        self.spawn_timer = 0.0
        self.pwr_timer = 0.0
        self.aux_timer = 0.0
        Clock.schedule_interval(self._step, 1.0 / 30.0)

    def trigger_share_wave(self):
        self.share_flash = 1.0
        for side in range(4):
            for pin in range(6):
                self.pulses.append({
                    "side": side,
                    "pin": pin,
                    "prog": 0.0,
                    "speed": random.uniform(1.3, 1.9),
                    "is_share": True,
                })

    def _trace_points(self, side, pin, cx, cy, half, pin_len, w, h):
        offset = (pin - 2.5) * dp(18)
        if side == 0:
            targets_x = [w * 0.14, w * 0.30, w * 0.45, w * 0.58, w * 0.72, w * 0.86]
            tx = targets_x[pin % len(targets_x)]
            x0, y0 = cx + offset, cy + half + pin_len
            mid_y = y0 + dp(22) + (pin % 3) * dp(7)
            top_y = h - dp(215)
            return [(x0, y0), (x0, mid_y), (tx, mid_y), (tx, top_y)]
        elif side == 1:
            spread = (pin - 2.5) * dp(36)
            x0, y0 = cx + offset, cy - half - pin_len
            x1, y1 = x0, y0 - dp(22)
            x2, y2 = cx + spread, -dp(8)
            return [(x0, y0), (x1, y1), (x2, y2)]
        elif side == 2:
            spread = (pin - 2.5) * dp(34)
            x0, y0 = cx - half - pin_len, cy + offset
            x1, y1 = x0 - dp(22), y0
            x2, y2 = -dp(8), cy + spread
            return [(x0, y0), (x1, y1), (x2, y2)]
        else:
            spread = (pin - 2.5) * dp(34)
            x0, y0 = cx + half + pin_len, cy + offset
            x1, y1 = x0 + dp(22), y0
            x2, y2 = w + dp(8), cy + spread
            return [(x0, y0), (x1, y1), (x2, y2)]

    def _aux_chips(self, cx, cy, half, w, h):
        top_lim = h - dp(215)
        return [
            {
                "x": cx - half - dp(54), "y": cy + half + dp(22), "w": dp(32), "h": dp(24), "pins": 4,
                "traces": [
                    [(cx - half - dp(54), cy + half + dp(34)), (dp(14), cy + half + dp(34)), (dp(14), top_lim)],
                    [(cx - half - dp(38), cy + half + dp(46)), (cx - half - dp(38), top_lim)],
                ],
            },
            {
                "x": cx + half + dp(22), "y": cy + half + dp(22), "w": dp(32), "h": dp(24), "pins": 4,
                "traces": [
                    [(cx + half + dp(54), cy + half + dp(34)), (w - dp(14), cy + half + dp(34)), (w - dp(14), top_lim)],
                    [(cx + half + dp(38), cy + half + dp(46)), (cx + half + dp(38), top_lim)],
                ],
            },
            {
                "x": cx - half - dp(58), "y": cy - dp(14), "w": dp(28), "h": dp(28), "pins": 3,
                "traces": [
                    [(cx - half - dp(58), cy), (-dp(6), cy)],
                    [(cx - half - dp(44), cy - dp(14)), (cx - half - dp(44), cy - half - dp(42)), (-dp(6), cy - half - dp(42))],
                ],
            },
            {
                "x": cx + half + dp(30), "y": cy - dp(14), "w": dp(28), "h": dp(28), "pins": 3,
                "traces": [
                    [(cx + half + dp(58), cy), (w + dp(6), cy)],
                    [(cx + half + dp(44), cy - dp(14)), (cx + half + dp(44), cy - half - dp(42)), (w + dp(6), cy - half - dp(42))],
                ],
            },
            {
                "x": cx - half - dp(50), "y": cy - half - dp(48), "w": dp(30), "h": dp(22), "pins": 4,
                "traces": [
                    [(cx - half - dp(50), cy - half - dp(37)), (-dp(6), cy - half - dp(37))],
                    [(cx - half - dp(35), cy - half - dp(48)), (cx - half - dp(35), dp(72))],
                ],
            },
            {
                "x": cx + half + dp(20), "y": cy - half - dp(48), "w": dp(30), "h": dp(22), "pins": 4,
                "traces": [
                    [(cx + half + dp(50), cy - half - dp(37)), (w + dp(6), cy - half - dp(37))],
                    [(cx + half + dp(35), cy - half - dp(48)), (cx + half + dp(35), dp(72))],
                ],
            },
        ]

    def _interp_poly(self, pts, t):
        segs = []
        tot = 0.0
        for i in range(len(pts) - 1):
            d = math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
            segs.append((pts[i], pts[i + 1], d))
            tot += d
        dist = max(1.0, tot) * max(0.0, min(1.0, t))
        acc = 0.0
        for p0, p1, d in segs:
            if acc + d >= dist or d <= 0.001:
                k = (dist - acc) / max(0.001, d)
                return p0[0] + (p1[0] - p0[0]) * k, p0[1] + (p1[1] - p0[1]) * k
            acc += d
        return pts[-1]

    def _step(self, dt):
        if self.paused:
            return
        self.t += dt
        self.share_flash = max(0.0, self.share_flash - dt * 1.8)
        w = self.width if self.width > 10 else Window.width
        h = self.height if self.height > 10 else Window.height
        cx, cy = self.center_x, self.center_y - dp(38)
        half = dp(64)
        pin_len = dp(16)
        pin_w = dp(7.5)
        btn_top_y = dp(72)
        aux_list = self._aux_chips(cx, cy, half, w, h)

        self.spawn_timer += dt
        rate = 0.06 if self.active else 0.35
        if self.spawn_timer >= rate and len(self.pulses) < 48:
            self.spawn_timer = 0.0
            self.pulses.append({
                "side": random.randint(0, 3),
                "pin": random.randint(0, 5),
                "prog": 0.0,
                "speed": random.uniform(0.75, 1.35),
                "is_share": False,
            })

        self.aux_timer += dt
        aux_rate = 0.14 if self.active else 0.55
        if self.aux_timer >= aux_rate and len(self.aux_pulses) < 24:
            self.aux_timer = 0.0
            c_idx = random.randint(0, len(aux_list) - 1)
            t_idx = random.randint(0, len(aux_list[c_idx]["traces"]) - 1)
            self.aux_pulses.append({
                "c_idx": c_idx,
                "t_idx": t_idx,
                "prog": 0.0,
                "speed": random.uniform(0.85, 1.5),
            })

        if self.active:
            self.pwr_timer += dt
            if self.pwr_timer >= 0.20 and len(self.pwr_pulses) < 12:
                self.pwr_timer = 0.0
                self.pwr_pulses.append({"lane": random.choice([-1, 1]), "prog": 0.0})

        self.canvas.before.clear()
        with self.canvas.before:
            # 1. Шины данных от главного процессора ко всем контроллерам
            for side in range(4):
                for pin in range(6):
                    pts = self._trace_points(side, pin, cx, cy, half, pin_len, w, h)
                    flat = [coord for p in pts for coord in p]
                    base_a = 0.24 if self.active else 0.11
                    Color(0.86, 0.55, 0.14, base_a + 0.28 * self.share_flash)
                    Line(points=flat, width=1.15)
                    for vx, vy in pts[1:-1]:
                        Color(0.96, 0.68, 0.20, base_a + 0.18)
                        Ellipse(pos=(vx - dp(2.0), vy - dp(2.0)), size=(dp(4.0), dp(4.0)))

            # 2. Каналы от вспомогательных 3D-чипов и сами 3D-микроконтроллеры
            for idx_c, chip in enumerate(aux_list):
                for tr in chip["traces"]:
                    flat_tr = [c for p in tr for c in p]
                    Color(0.32, 0.68, 0.88, 0.22 if self.active else 0.10)
                    Line(points=flat_tr, width=1.05)
                    vx, vy = tr[-1]
                    Color(0.45, 0.85, 0.98, 0.35 if self.active else 0.15)
                    Ellipse(pos=(vx - dp(2.2), vy - dp(2.2)), size=(dp(4.4), dp(4.4)))

                ax, ay, aw, ah = chip["x"], chip["y"], chip["w"], chip["h"]
                # Тень 3D-корпуса
                Color(0.01, 0.012, 0.016, 0.85)
                RoundedRectangle(pos=(ax + dp(2), ay - dp(3)), size=(aw, ah), radius=[dp(4)])
                # Ножки чипа
                p_cnt = chip["pins"]
                for pi in range(p_cnt):
                    px_pin = ax + (aw / (p_cnt + 1)) * (pi + 1) - dp(1.5)
                    Color(0.72, 0.76, 0.82, 0.95)
                    Rectangle(pos=(px_pin, ay - dp(3.5)), size=(dp(3.0), dp(3.5)))
                    Rectangle(pos=(px_pin, ay + ah), size=(dp(3.0), dp(3.5)))
                # Фаска и верхняя крышка 3D-чипа
                Color(0.22, 0.26, 0.32, 1.0)
                RoundedRectangle(pos=(ax, ay), size=(aw, ah), radius=[dp(4)])
                Color(0.08, 0.095, 0.12, 1.0)
                RoundedRectangle(pos=(ax + dp(2), ay + dp(2)), size=(aw - dp(4), ah - dp(4)), radius=[dp(3)])
                # Мерцающий SMD-диод активности на чипе
                blink = 0.5 + 0.5 * math.sin(self.t * (5.5 if self.active else 1.5) + idx_c * 1.7)
                if self.active:
                    Color(1.0, 0.65, 0.15, 0.35 + 0.65 * blink)
                else:
                    Color(0.35, 0.55, 0.65, 0.25 + 0.35 * blink)
                Ellipse(pos=(ax + dp(4.5), ay + ah - dp(7.5)), size=(dp(3.4), dp(3.4)))

            # 3. Силовая шина от кнопки питания к главному чипу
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

            # 4. Бегущие мерцающие импульсы по всем каналам
            alive_pwr = []
            for pp in self.pwr_pulses:
                pp["prog"] += dt * 1.5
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
                Color(1.0, 0.88, 0.42, 0.98)
                Ellipse(pos=(px - dp(3.5), py - dp(3.5)), size=(dp(7.0), dp(7.0)))
            self.pwr_pulses = alive_pwr

            alive_aux = []
            for ap in self.aux_pulses:
                ap["prog"] += ap["speed"] * dt
                if ap["prog"] >= 1.0:
                    continue
                alive_aux.append(ap)
                tr = aux_list[ap["c_idx"]]["traces"][ap["t_idx"]]
                px, py = self._interp_poly(tr, ap["prog"])
                Color(0.45, 0.90, 1.0, 0.85 if self.active else 0.38)
                Ellipse(pos=(px - dp(2.3), py - dp(2.3)), size=(dp(4.6), dp(4.6)))
            self.aux_pulses = alive_aux

            alive = []
            for p in self.pulses:
                p["prog"] += p["speed"] * dt
                if p["prog"] >= 1.0:
                    continue
                alive.append(p)
                pts = self._trace_points(p["side"], p["pin"], cx, cy, half, pin_len, w, h)
                t_pos = p["prog"] if (p["side"] == 0 or p["is_share"]) else (1.0 - p["prog"])
                px, py = self._interp_poly(pts, t_pos)
                if p["is_share"]:
                    Color(1.0, 0.88, 0.38, 0.98)
                    Ellipse(pos=(px - dp(3.6), py - dp(3.6)), size=(dp(7.2), dp(7.2)))
                else:
                    Color(1.0, 0.68, 0.18, 0.85 if self.active else 0.35)
                    Ellipse(pos=(px - dp(2.3), py - dp(2.3)), size=(dp(4.6), dp(4.6)))
            self.pulses = alive

            # 5. Главный 3D-процессор: выводы (ножки), нижний разъём, корпус и текстура кристалла
            for side in range(4):
                for pin in range(6):
                    off = (pin - 2.5) * dp(18)
                    if side == 0:
                        px, py, pw, ph = cx + off - pin_w * 0.5, cy + half - dp(2), pin_w, pin_len
                    elif side == 1:
                        px, py, pw, ph = cx + off - pin_w * 0.5, cy - half - pin_len + dp(2), pin_w, pin_len
                    elif side == 2:
                        px, py, pw, ph = cx - half - pin_len + dp(2), cy + off - pin_w * 0.5, pin_len, pin_w
                    else:
                        px, py, pw, ph = cx + half - dp(2), cy + off - pin_w * 0.5, pin_len, pin_w
                    Color(0.62, 0.38, 0.08, 1.0)
                    RoundedRectangle(pos=(px, py), size=(pw, ph), radius=[dp(2.5)])
                    Color(0.96, 0.68, 0.20, 1.0)
                    RoundedRectangle(pos=(px + dp(1), py + dp(1)), size=(pw - dp(2), ph - dp(2)), radius=[dp(2)])

            # Нижний 3D-коннектор (как на референсе)
            Color(0.14, 0.17, 0.21, 1.0)
            RoundedRectangle(pos=(cx - dp(22), cy - half - dp(19)), size=(dp(44), dp(14)), radius=[dp(3)])
            for k_pin in range(5):
                kx = cx - dp(17) + k_pin * dp(7.5)
                Color(0.95, 0.68, 0.18, 1.0)
                Rectangle(pos=(kx, cy - half - dp(22)), size=(dp(4.5), dp(5)))

            # Глубокая 3D-тень и многослойный металлический корпус
            Color(0.01, 0.014, 0.020, 0.92)
            RoundedRectangle(pos=(cx - half - dp(1), cy - half - dp(7)), size=(half * 2 + dp(6), half * 2 + dp(6)), radius=[dp(16)])
            Color(0.24, 0.28, 0.34, 1.0)
            RoundedRectangle(pos=(cx - half, cy - half), size=(half * 2, half * 2), radius=[dp(14)])
            in1 = half * 0.88
            Color(0.055, 0.068, 0.085, 1.0)
            RoundedRectangle(pos=(cx - in1, cy - in1), size=(in1 * 2, in1 * 2), radius=[dp(11)])
            # Позолоченные контактные площадки (via) по углам подложки
            for vx_s in (-1, 1):
                for vy_s in (-1, 1):
                    vx = cx + vx_s * (in1 - dp(7))
                    vy = cy + vy_s * (in1 - dp(7))
                    Color(0.95, 0.68, 0.18, 0.90)
                    Ellipse(pos=(vx - dp(3.5), vy - dp(3.5)), size=(dp(7), dp(7)))
                    Color(0.08, 0.10, 0.12, 1.0)
                    Ellipse(pos=(vx - dp(1.5), vy - dp(1.5)), size=(dp(3), dp(3)))

            # Шероховатая текстурированная крышка кристалла
            in2 = half * 0.76
            Color(1.0, 1.0, 1.0, 1.0)
            RoundedRectangle(texture=CHIP_DIE_TEX, pos=(cx - in2, cy - in2 + dp(2)), size=(in2 * 2, in2 * 2), radius=[dp(8)])
            Color(0.45, 0.50, 0.58, 0.65)
            Line(rounded_rectangle=(cx - in2, cy - in2 + dp(2), in2 * 2, in2 * 2, dp(8)), width=1.1)

            for c_i in range(8):
                lx = cx - dp(28) + c_i * dp(8)
                ly = cy - in1 + dp(5)
                lit = self.active and (c_i < self.active_cores)
                Color(1.0, 0.65, 0.14, 0.98) if lit else Color(0.20, 0.24, 0.30, 0.75)
                Ellipse(pos=(lx - dp(1.8), ly - dp(1.8)), size=(dp(3.6), dp(3.6)))

            pulse = 0.5 + 0.5 * math.sin(self.t * (3.0 if self.active else 1.4))
            g_alpha = (0.74 + 0.22 * pulse) if self.active else 0.44
            g_alpha = min(1.0, g_alpha + 0.35 * self.share_flash)
            logo_sz = half * 1.32
            Color(1.0, 0.60, 0.12, g_alpha)
            Rectangle(texture=BTC_GLOW_TEX, pos=(cx - logo_sz * 0.5, cy + dp(3) - logo_sz * 0.5), size=(logo_sz, logo_sz))
            Color(1.0, 1.0, 1.0, 1.0)
            Rectangle(texture=BTC_GLYPH_TEX, pos=(cx - logo_sz * 0.5, cy + dp(3) - logo_sz * 0.5), size=(logo_sz, logo_sz))

class InstrumentPanel(BoxLayout):
    def __init__(self, bg=(0.065, 0.075, 0.095, 0.96), border=(0.28, 0.33, 0.42, 0.92), led=(0.96, 0.60, 0.14, 1.0), radius=8, pins_bottom=True, **kwargs):
        super().__init__(**kwargs)
        self.rad = dp(radius)
        self.pins_bottom = pins_bottom
        with self.canvas.before:
            self._c_sh = Color(0.01, 0.014, 0.020, 0.85)
            self._r_sh = RoundedRectangle(pos=(self.x + dp(1.5), self.y - dp(2.5)), size=self.size, radius=[self.rad])
            self._c_pins = Color(0.75, 0.56, 0.22, 0.90)
            self._pins = []
            for _ in range(5):
                self._pins.append(Rectangle(pos=self.pos, size=(dp(4), dp(3.5))))
            self._c_bg = Color(*bg)
            self._r_bg = RoundedRectangle(pos=self.pos, size=self.size, radius=[self.rad])
            self._c_in = Color(0.035, 0.042, 0.055, 0.65)
            self._r_in = RoundedRectangle(pos=(self.x + dp(2), self.y + dp(2)), size=(max(1, self.width - dp(4)), max(1, self.height - dp(4))), radius=[max(1, self.rad - dp(2))])
            self._c_bd = Color(*border)
            self._r_bd = Line(rounded_rectangle=(self.x, self.y, self.width, self.height, self.rad), width=1.2)
            self._c_led = Color(*led)
            self._r_led = Rectangle(pos=(self.x + dp(6), self.top - dp(4)), size=(dp(14), dp(2.2)))
        self.bind(pos=self._sync, size=self._sync)

    def set_style(self, bg, border, led=None):
        self._c_bg.rgba = bg
        self._c_bd.rgba = border
        if led is not None:
            self._c_led.rgba = led

    def _sync(self, *_):
        self._r_sh.pos = (self.x + dp(1.5), self.y - dp(2.5))
        self._r_sh.size = self.size
        self._r_bg.pos = self.pos
        self._r_bg.size = self.size
        self._r_in.pos = (self.x + dp(2), self.y + dp(2))
        self._r_in.size = (max(1, self.width - dp(4)), max(1, self.height - dp(4)))
        self._r_bd.rounded_rectangle = (self.x, self.y, self.width, self.height, self.rad)
        self._r_led.pos = (self.x + dp(8), self.top - dp(3.5))
        cnt = len(self._pins)
        if self.pins_bottom and self.width > dp(20):
            for idx, p in enumerate(self._pins):
                px = self.x + (self.width / (cnt + 1)) * (idx + 1) - dp(2)
                p.pos = (px, self.y - dp(3.2))
                p.size = (dp(4), dp(3.2))
        else:
            for p in self._pins:
                p.size = (0, 0)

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
            led=(0.45, 0.50, 0.58, 0.8), radius=10, pins_bottom=False, padding=[dp(14), dp(8)], spacing=dp(10),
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
        self.sub_lbl = Label(text="Линия 12V • Вычисление SHA-256 + P2P реестр BLT", font_size="9.5sp", color=(0.56, 0.62, 0.70, 1), halign="left", valign="top")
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

class BLTMinerApp(App):
    def build(self):
        self.title = "Bitcoin Luck Terminal"
        self.running = False
        self.core_choices = [1, 4, 8]
        self.active_cores = 4
        self.thermal_mode = "ECO"
        shared_dir = get_android_data_dir()
        os.makedirs(shared_dir, exist_ok=True)
        self.cfg_file = os.path.join(shared_dir, "lot_cfg.json")
        self.stats_file = os.path.join(shared_dir, "lot_miner_stats.json")
        self.cmd_file = os.path.join(shared_dir, "lot_miner_cmd.json")
        self.fb_engine = None
        self.last_srv_stats = {}
        saved_cfg = self.load_cfg()
        self.active_cores = int(saved_cfg.get("cores", 4))
        if self.active_cores not in self.core_choices:
            self.active_cores = 4
        self.thermal_mode = "FARM" if str(saved_cfg.get("thermal_mode", "ECO")).upper() == "FARM" else "ECO"
        root = FloatLayout()
        self.chip_widget = CryptoChipWidget()
        self.chip_widget.active_cores = self.active_cores
        root.add_widget(self.chip_widget)
        screen = BoxLayout(orientation="vertical", padding=[dp(11), dp(8), dp(11), dp(8)], spacing=dp(5))
        rack = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(84), spacing=dp(5))
        row1 = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(40), spacing=dp(5))
        row2 = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(39), spacing=dp(5))
        self.mod_speed = MetricModule("МОЩНОСТЬ ЧИПА", "0.0 kH/s", val_color=(1.0, 0.72, 0.22, 1), led=(0.45, 0.50, 0.58, 0.8), size_hint_x=0.36)
        self.mod_shares = MetricModule("ШАРЫ BTC", "0", val_color=(0.90, 0.94, 0.98, 1), led=(0.35, 0.65, 0.95, 0.9), size_hint_x=0.22)
        self.mod_record = MetricModule("РЕКОРД DIFF", "0", val_color=(0.45, 0.95, 0.65, 1), led=(0.25, 0.88, 0.52, 0.9), size_hint_x=0.22)
        self.mod_tickets = MetricModule("БИЛЕТЫ BLT", "0", val_color=(0.99, 0.74, 0.24, 1), led=(0.98, 0.62, 0.14, 0.9), size_hint_x=0.20)
        row1.add_widget(self.mod_speed)
        row1.add_widget(self.mod_shares)
        row1.add_widget(self.mod_record)
        row1.add_widget(self.mod_tickets)
        self.mod_blocks = MetricModule("СОЛО-ПУЛ / БЛОКИ", "OFFLINE (0)", val_color=(0.45, 0.88, 1.0, 1), led=(0.35, 0.75, 0.95, 0.9), size_hint_x=0.48)
        self.mod_won = MetricModule("РЕЕСТР БАЛАНСА BLT", "0 BLT", val_color=(1.0, 0.84, 0.32, 1), led=(1.0, 0.72, 0.18, 1.0), size_hint_x=0.52)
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
        self.term_lbl = Label(text="SYS // BLT_TERMINAL [UNLOCKED]", font_size="9sp", bold=True, color=(0.64, 0.70, 0.78, 1), halign="left", valign="middle")
        self.term_lbl.bind(size=self.term_lbl.setter("text_size"))

        mode_col = (0.98, 0.45, 0.22, 1) if self.thermal_mode == "FARM" else (0.35, 0.92, 0.62, 1)
        mode_bg = (0.24, 0.11, 0.06, 0.96) if self.thermal_mode == "FARM" else (0.07, 0.20, 0.14, 0.96)
        self.mode_btn = Button(text=self.thermal_mode, font_size="9.5sp", bold=True, color=mode_col, background_normal="", background_color=mode_bg, size_hint_x=None, width=dp(44))
        self.mode_btn.bind(on_press=self.toggle_thermal_mode)

        self.core_btn = Button(text=f"CORE:{self.active_cores}", font_size="9.5sp", bold=True, color=(0.99, 0.74, 0.24, 1), background_normal="", background_color=(0.16, 0.13, 0.08, 0.96), size_hint_x=None, width=dp(54))
        self.core_btn.bind(on_press=self.cycle_cores)

        self.node_btn = Button(text="P2P:1 [+]", font_size="9.5sp", bold=True, color=(0.35, 0.85, 0.98, 1), background_normal="", background_color=(0.07, 0.16, 0.22, 0.96), size_hint_x=None, width=dp(64))
        self.node_btn.bind(on_press=self.open_p2p_popup)

        self.exit_btn = Button(text="ВЫКЛ", font_size="9.5sp", bold=True, color=(1.0, 0.55, 0.50, 1), background_normal="", background_color=(0.24, 0.09, 0.09, 0.96), size_hint_x=None, width=dp(44))
        self.exit_btn.bind(on_press=self.full_exit)

        cap_row.add_widget(self.term_lbl)
        cap_row.add_widget(self.mode_btn)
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

        # Панель статуса и рекордов теперь наверху — сразу под терминалом кошелька
        log_box = InstrumentPanel(
            orientation="vertical", bg=(0.048, 0.056, 0.070, 0.96), border=(0.26, 0.32, 0.42, 0.90),
            led=(0.96, 0.60, 0.14, 0.95), radius=8, padding=[dp(8), dp(4)], spacing=dp(3), size_hint_y=None, height=dp(44)
        )
        self.log_lbl = Label(text=f"[{time.strftime('%H:%M:%S')}] Контроллер в режиме ожидания. Подайте питание.", font_size="10.5sp", color=(0.86, 0.90, 0.96, 1), halign="left", valign="middle")
        self.log_lbl.bind(size=self.log_lbl.setter("text_size"))
        log_box.add_widget(self.log_lbl)
        self.prog_bar = RoundProgress()
        log_box.add_widget(self.prog_bar)
        screen.add_widget(log_box)

        screen.add_widget(Widget(size_hint_y=1.0))
        self.pilot_btn = PowerSupplyButton()
        self.pilot_btn.bind(on_press=self.toggle_mining)
        screen.add_widget(self.pilot_btn)
        root.add_widget(screen)
        set_android_background_mode(True, ask_battery=False)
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
            self.term_lbl.text = "SYS // BLT_TERMINAL [LOCKED]"
            self.term_lbl.color = (1.0, 0.74, 0.26, 1)
            self.wallet_slot.set_style((0.12, 0.085, 0.045, 0.96), (0.96, 0.58, 0.14, 0.95), (1.0, 0.65, 0.16, 1.0))
            self.mod_speed.set_style((0.12, 0.085, 0.045, 0.96), (0.96, 0.58, 0.14, 0.90), (1.0, 0.65, 0.16, 1.0))
        else:
            self.term_lbl.text = "SYS // BLT_TERMINAL [UNLOCKED]"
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
                json.dump({
                    "wallet": wallet,
                    "cores": self.active_cores,
                    "thermal_mode": self.thermal_mode,
                    "auto_run": auto_run
                }, f)
        except Exception:
            pass

    def toggle_thermal_mode(self, _instance):
        self.thermal_mode = "FARM" if self.thermal_mode == "ECO" else "ECO"
        if self.thermal_mode == "FARM":
            self.mode_btn.text = "FARM"
            self.mode_btn.color = (0.98, 0.45, 0.22, 1)
            self.mode_btn.background_color = (0.24, 0.11, 0.06, 0.96)
            desc = "ФЕРМА (без лимита АКБ, порог 48°C)"
        else:
            self.mode_btn.text = "ECO"
            self.mode_btn.color = (0.35, 0.92, 0.62, 1)
            self.mode_btn.background_color = (0.07, 0.20, 0.14, 0.96)
            desc = "СМАРТФОН (порог 41°C и АКБ >20%)"
        self.save_cfg(self.addr_input.text.strip(), self.running)
        self.send_service_cmd({"action": "set_mode", "thermal_mode": self.thermal_mode})
        if self.fb_engine:
            self.fb_engine.set_thermal_mode(self.thermal_mode)
        self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] Режим: {desc}"

    def cycle_cores(self, _instance):
        idx = (self.core_choices.index(self.active_cores) + 1) % len(self.core_choices)
        self.active_cores = self.core_choices[idx]
        self.core_btn.text = f"CORE:{self.active_cores}"
        self.chip_widget.active_cores = self.active_cores
        self.save_cfg(self.addr_input.text.strip(), self.running)
        self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] Конфигурация ядер: {self.active_cores}"

    def open_p2p_popup(self, _instance):
        st = self.last_srv_stats or {}
        my_addr = f"{get_local_ip()}:8545"
        lot_h = int(st.get("lot_height", 0))
        peers_cnt = int(st.get("peers_cnt", 0))
        pot_cnt = int(st.get("pot_cnt", 0))
        luck = float(st.get("luck", 1.0))
        in_pot = bool(st.get("in_pot", False))

        cd_left = int(st.get("cd_left", 0))
        bat_temp = float(st.get("bat_temp", 0.0))
        bat_pct = int(st.get("bat_pct", 100))
        active_pool = st.get("active_pool", "OFFLINE")
        pool_diff = int(st.get("pool_diff", 0))
        pool_sh = int(st.get("pool_shares_sent", 0))
        best_diff = st.get("best_diff_fmt", "0")
        active_peers = st.get("active_peers", [])
        recent_tickets = st.get("recent_tickets", [])
        if cd_left > 0:
            pot_status = f"ОТДЫХ ({cd_left} бл. BTC)"
        elif in_pot:
            pot_status = "БИЛЕТ В КУБЫШКЕ"
        else:
            pot_status = "ОЖИДАНИЕ ШАРЫ"
        peers_txt = "\n".join([f"• {p}" for p in active_peers]) if active_peers else "• Локальный режим (нет внешних пиров)"
        if recent_tickets:
            tk_lines = []
            for t in recent_tickets:
                w_short = str(t.get("winner", ""))[:10] + "..."
                t_code = str(t.get("ticket", "")).replace("LOT-", "BLT-")
                tk_lines.append(f"• {t_code} | +{t.get('reward')} BLT ({w_short})")
            tickets_txt = "\n".join(tk_lines)
        else:
            tickets_txt = "• Розыгрышей пока не зафиксировано"
        summary = (
            f"Мой узел: {my_addr} | Блок BLT: #{lot_h}\n"
            f"BTC-пул: {active_pool} (сложн. {pool_diff} | шар: {pool_sh})\n"
            f"Личный рекорд сложности: {best_diff}\n"
            f"Статус: {pot_status} | В кубышке: {pot_cnt} уч.\n"
            f"Удача: x{luck:.2f} | АКБ: {bat_temp}°C ({bat_pct}%) | Режим: {self.thermal_mode}\n\n"
            f"АКТИВНЫЕ УЗЛЫ ({peers_cnt + 1}):\n{peers_txt}\n\n"
            f"ПОСЛЕДНИЕ ВЫИГРЫШИ BLT:\n{tickets_txt}"
        )

        box = BoxLayout(orientation="vertical", padding=dp(10), spacing=dp(6))
        scroll = ScrollView(size_hint=(1, 1))
        info = Label(text=summary, font_size="11.5sp", halign="left", valign="top", size_hint_y=None)
        info.bind(width=lambda inst, val: setattr(inst, "text_size", (val, None)))
        info.bind(texture_size=lambda inst, val: setattr(inst, "height", val[1] + dp(8)))
        scroll.add_widget(info)
        box.add_widget(scroll)

        peer_in = TextInput(hint_text="Внешний узел: IP:8545", multiline=False, font_size="12.5sp", size_hint_y=None, height=dp(36))
        box.add_widget(peer_in)

        row = BoxLayout(orientation="horizontal", spacing=dp(8), size_hint_y=None, height=dp(38))
        btn_copy = Button(text="Копировать мой IP", font_size="11.5sp", background_color=(0.18, 0.36, 0.58, 1))
        btn_add = Button(text="Подключить", font_size="11.5sp", background_color=(0.75, 0.42, 0.08, 1))
        row.add_widget(btn_copy)
        row.add_widget(btn_add)
        box.add_widget(row)

        pop = Popup(title="Bitcoin Luck Terminal • Сеть P2P", content=box, size_hint=(0.92, 0.78))

        def _copy(_):
            Clipboard.copy(my_addr)
            self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] Адрес {my_addr} скопирован в буфер"
            pop.dismiss()

        def _add(_):
            val = peer_in.text.strip()
            if val:
                self.send_service_cmd({"action": "add_peer", "peer": val})
                if self.fb_engine:
                    self.fb_engine.p2p.add_peer(val)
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
            set_android_background_mode(True, ask_battery=True)
            self.send_service_cmd({
                "action": "start",
                "wallet": addr,
                "cores": self.active_cores,
                "thermal_mode": self.thermal_mode
            })
            self._set_running_visuals(True)
            self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] Питание подано ({self.active_cores} яд. | {self.thermal_mode})..."
            Clock.schedule_once(lambda _dt: self._verify_service_alive(addr), 3.0)
        else:
            addr = self.addr_input.text.strip()
            self.save_cfg(addr, False)
            self.send_service_cmd({"action": "stop"})
            if self.fb_engine:
                self.fb_engine.stop_mining()
            self._set_running_visuals(False)
            self.mod_speed.val_lbl.text = "0.0 kH/s"
            self.prog_bar.set_progress(0.0)

    def _verify_service_alive(self, wallet):
        if not self.running:
            return
        try:
            if os.path.exists(self.stats_file):
                with open(self.stats_file, "r", encoding="utf-8") as f:
                    st = json.load(f)
                if st.get("running") and (time.time() - float(st.get("ts", 0))) < 5.0:
                    return
        except Exception:
            pass
        if self.fb_engine is None:
            self.fb_engine = MinerEngine(data_dir=get_android_data_dir(), client_tag="NerdMinerV2")
        self.fb_engine.start_mining(wallet, self.active_cores, thermal_mode=self.thermal_mode)

    def full_exit(self, _instance):
        self.save_cfg(self.addr_input.text.strip(), False)
        self.send_service_cmd({"action": "exit"})
        if self.fb_engine:
            self.fb_engine.stop_mining()
        set_android_background_mode(False)
        App.get_running_app().stop()

    def poll_service_stats(self, _dt):
        try:
            if not os.path.exists(self.stats_file):
                return
            with open(self.stats_file, "r", encoding="utf-8") as f:
                st = json.load(f)
            self.last_srv_stats = st
            srv_run = bool(st.get("running", False))
            if srv_run != self.running:
                self._set_running_visuals(srv_run)
                if srv_run and st.get("wallet") and not self.addr_input.text.strip():
                    self.addr_input.text = st["wallet"]
            eff_cores = int(st.get("effective_cores", self.active_cores))
            self.chip_widget.active_cores = eff_cores if srv_run else self.active_cores
            kh = float(st.get("khs", 0.0))
            if srv_run:
                self.mod_speed.val_lbl.text = f"{kh / 1000.0:.2f} MH/s" if kh >= 1000.0 else f"{kh:.1f} kH/s"
            else:
                self.mod_speed.val_lbl.text = "0.0 kH/s"
            pool_shares = int(st.get("pool_shares_sent", 0))
            prev_sh = getattr(self, "_prev_srv_shares", 0)
            if pool_shares > prev_sh and prev_sh > 0:
                self.chip_widget.trigger_share_wave()
            self._prev_srv_shares = pool_shares
            self.mod_tickets.val_lbl.text = str(st.get("tickets_sent", 0))
            self.mod_shares.val_lbl.text = str(pool_shares)
            self.mod_record.val_lbl.text = str(st.get("best_diff_fmt", "0"))
            pool_name = str(st.get("active_pool", "OFFLINE")).split(":")[0]
            blocks_cnt = int(st.get("btc_blocks_found", 0))
            self.mod_blocks.val_lbl.text = f"{pool_name} ({blocks_cnt})" if srv_run else f"OFFLINE ({blocks_cnt})"
            self.mod_won.val_lbl.text = f"{st.get('won_lot', 0)} BLT"
            peers_cnt = int(st.get("peers_cnt", 0))
            self.node_btn.text = f"P2P:{peers_cnt + 1} [+]"
            t_ready = bool(st.get("ticket_ready", False))
            col = (0.25, 0.94, 0.60, 0.95) if t_ready else (1.0, 0.62, 0.14, 0.98)
            self.prog_bar.set_progress(float(st.get("prog", 0.0)), col)
            log_msg = st.get("log_text", "")
            bat_t = float(st.get("bat_temp", 0.0))
            t_tag = f" [{bat_t}°C]" if bat_t > 0 else ""
            if log_msg:
                self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}]{t_tag} {log_msg}"
        except Exception:
            pass

    def on_pause(self):
        self.chip_widget.paused = True
        return True

    def on_resume(self):
        self.chip_widget.paused = False
        self.poll_service_stats(0)

if __name__ == "__main__":
    BLTMinerApp().run()

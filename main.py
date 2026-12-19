import json
import math
import os
import random
import socket
import struct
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
from miner_core import MinerEngine, get_android_data_dir

Window.clearcolor = (0.015, 0.020, 0.028, 1)

def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

def set_android_background_mode(enable: bool, ask_battery: bool = False):
    try:
        from jnius import autoclass
        PythonActivity = autoclass("org.kivy.android.PythonActivity")
        activity = PythonActivity.mActivity
        if not activity:
            return
        ctx = activity.getApplicationContext()
        pkg = ctx.getPackageName()
        service_cls = autoclass("org.lotnetwork.lotminer.ServiceMinerservice")
        if enable:
            service_cls.start(activity, "")
            if ask_battery:
                PowerManager = autoclass("android.os.PowerManager")
                Context = autoclass("android.content.Context")
                pm = ctx.getSystemService(Context.POWER_SERVICE)
                if pm and not pm.isIgnoringBatteryOptimizations(pkg):
                    Settings = autoclass("android.provider.Settings")
                    Uri = autoclass("android.net.Uri")
                    Intent = autoclass("android.content.Intent")
                    intent = Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS)
                    intent.setData(Uri.parse("package:" + pkg))
                    activity.startActivity(intent)
        else:
            service_cls.stop(activity)
    except Exception:
        pass

def make_btc_textures():
    sz = 160
    glow = bytearray(sz * sz * 4)
    glyph = bytearray(sz * sz * 4)
    cx = sz * 0.5
    cy = sz * 0.5
    r_coin = sz * 0.36
    bars = [
        (0.455, 0.480, 0.23, 0.77),
        (0.515, 0.540, 0.23, 0.77),
        (0.395, 0.555, 0.685, 0.720),
        (0.395, 0.565, 0.280, 0.315),
        (0.415, 0.445, 0.30, 0.70),
        (0.430, 0.550, 0.485, 0.515),
    ]
    for y in range(sz):
        for x in range(sz):
            dx = x - cx
            dy = y - cy
            d = math.hypot(dx, dy)
            idx = (y * sz + x) * 4
            if d < sz * 0.49:
                t = max(0.0, 1.0 - d / (sz * 0.49))
                ga = int(215 * (t ** 2.3))
                glow[idx:idx + 4] = bytes((255, 165, 38, ga))
            if d <= r_coin:
                nx = x / sz
                ny = y / sz
                in_b = False
                for x0, x1, y0, y1 in bars:
                    if x0 <= nx <= x1 and y0 <= ny <= y1:
                        in_b = True
                        break
                if not in_b:
                    d_top = math.hypot(nx - 0.535, ny - 0.595)
                    if 0.055 <= d_top <= 0.105 and nx >= 0.525:
                        in_b = True
                    d_bot = math.hypot(nx - 0.545, ny - 0.395)
                    if 0.062 <= d_bot <= 0.115 and nx >= 0.525:
                        in_b = True
                if in_b:
                    glyph[idx:idx + 4] = bytes((255, 248, 225, 255))
                elif d >= r_coin - 3.2:
                    glyph[idx:idx + 4] = bytes((255, 215, 110, 255))
                else:
                    shade = max(0.0, min(1.0, 1.0 - (d / r_coin) * 0.25))
                    glyph[idx:idx + 4] = bytes((int(250 * shade), int(152 * shade), int(26 * shade), 255))
    t_glow = Texture.create(size=(sz, sz), colorfmt="rgba")
    t_glow.blit_buffer(bytes(glow), colorfmt="rgba", bufferfmt="ubyte")
    t_glyph = Texture.create(size=(sz, sz), colorfmt="rgba")
    t_glyph.blit_buffer(bytes(glyph), colorfmt="rgba", bufferfmt="ubyte")
    return t_glow, t_glyph

def make_die_texture():
    sz = 128
    buf = bytearray(sz * sz * 4)
    rng = random.Random(42)
    for y in range(sz):
        for x in range(sz):
            idx = (y * sz + x) * 4
            grain = rng.randint(-9, 9)
            bevel = int(14 * (1.0 - abs(x - sz * 0.5) / (sz * 0.5)) * (y / sz))
            r = max(18, min(70, 32 + grain + bevel))
            g = max(22, min(78, 37 + grain + bevel))
            b = max(28, min(90, 45 + grain + bevel))
            buf[idx:idx + 4] = bytes((r, g, b, 255))
    tex = Texture.create(size=(sz, sz), colorfmt="rgba")
    tex.blit_buffer(bytes(buf), colorfmt="rgba", bufferfmt="ubyte")
    return tex

BTC_GLOW_TEX, BTC_GLYPH_TEX = make_btc_textures()
CHIP_DIE_TEX = make_die_texture()

class CryptoChipWidget(Widget):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.active = False
        self.paused = False
        self.active_cores = 4
        self.phase = 0.0
        self.share_flash = 0.0
        self.bind(pos=self._build_scene, size=self._build_scene)
        Clock.schedule_interval(self._animate, 1.0 / 24.0)

    def trigger_share_wave(self):
        self.share_flash = 1.0

    def _animate(self, dt):
        if self.paused:
            return
        self.phase = (self.phase + dt * (2.6 if self.active else 0.7)) % 628.318
        if self.share_flash > 0.0:
            self.share_flash = max(0.0, self.share_flash - dt * 1.4)
        self._update_dynamic_colors()

    def _update_dynamic_colors(self):
        if not hasattr(self, "_dyn_buses"):
            return
        p = self.phase
        fl = self.share_flash
        if self.active:
            pulse = 0.5 + 0.5 * math.sin(p)
            for idx, c in enumerate(self._dyn_buses):
                wave = 0.5 + 0.5 * math.sin(p * 1.6 - idx * 0.45)
                c.rgba = (1.0, 0.58 + 0.22 * wave, 0.12 + 0.25 * fl, 0.24 + 0.42 * wave + 0.25 * fl)
            for idx, (c, r_node, base_pt) in enumerate(self._dyn_pulses):
                t = ((p * 0.36) + idx * 0.142) % 1.0
                x0, y0, x1, y1 = base_pt
                r_node.pos = (x0 + (x1 - x0) * t - dp(2.4), y0 + (y1 - y0) * t - dp(2.4))
                c.rgba = (1.0, 0.78, 0.26, 0.85)
            for idx, c in enumerate(self._dyn_cores):
                if idx < self.active_cores:
                    w = 0.5 + 0.5 * math.sin(p * 1.8 - idx * 0.65)
                    c.rgba = (0.98, 0.58 + 0.20 * w, 0.14, 0.32 + 0.45 * w)
                else:
                    c.rgba = (0.14, 0.18, 0.24, 0.30)
            self._c_glow.rgba = (1.0, 0.65, 0.18, 0.24 + 0.16 * pulse + 0.35 * fl)
            self._c_ring.rgba = (1.0, 0.68, 0.18, 0.45 + 0.35 * pulse)
        else:
            for c in self._dyn_buses:
                c.rgba = (0.20, 0.30, 0.44, 0.22)
            for c, _, _ in self._dyn_pulses:
                c.rgba = (0.25, 0.40, 0.60, 0.0)
            for idx, c in enumerate(self._dyn_cores):
                c.rgba = (0.22, 0.45, 0.72, 0.24) if idx < self.active_cores else (0.12, 0.15, 0.20, 0.25)
            self._c_glow.rgba = (0.30, 0.55, 0.90, 0.10)
            self._c_ring.rgba = (0.32, 0.52, 0.78, 0.30)

    def _draw_3d_ic(self, x, y, w, h, pins_horiz=True):
        Color(0.006, 0.008, 0.012, 0.88)
        RoundedRectangle(pos=(x + dp(2.5), y - dp(3.5)), size=(w, h), radius=[dp(4)])
        Color(0.76, 0.58, 0.24, 0.85)
        if pins_horiz:
            cnt = max(3, int(h / dp(7)))
            for i in range(cnt):
                py = y + dp(4) + (h - dp(8)) * (i / max(1, cnt - 1)) - dp(1)
                Rectangle(pos=(x - dp(3.5), py), size=(dp(3.5), dp(2)))
                Rectangle(pos=(x + w, py), size=(dp(3.5), dp(2)))
        else:
            cnt = max(3, int(w / dp(7)))
            for i in range(cnt):
                px = x + dp(4) + (w - dp(8)) * (i / max(1, cnt - 1)) - dp(1)
                Rectangle(pos=(px, y - dp(3.5)), size=(dp(2), dp(3.5)))
                Rectangle(pos=(px, y + h), size=(dp(2), dp(3.5)))
        Color(0.075, 0.085, 0.105, 1)
        RoundedRectangle(pos=(x, y), size=(w, h), radius=[dp(4)])
        Color(0.16, 0.19, 0.24, 0.95)
        RoundedRectangle(pos=(x + dp(1.5), y + dp(2)), size=(w - dp(3), h - dp(3)), radius=[dp(3)])
        Color(0.26, 0.30, 0.38, 0.85)
        Line(rounded_rectangle=(x, y, w, h, dp(4)), width=1.0)

    def _draw_smd_cap(self, x, y, w, h):
        Color(0.006, 0.008, 0.012, 0.85)
        RoundedRectangle(pos=(x + dp(1.5), y - dp(2)), size=(w, h), radius=[dp(2)])
        Color(0.78, 0.80, 0.84, 0.95)
        RoundedRectangle(pos=(x, y), size=(w, h), radius=[dp(2)])
        Color(0.42, 0.26, 0.14, 1)
        Rectangle(pos=(x + w * 0.22, y + dp(0.5)), size=(w * 0.56, h - dp(1)))

    def _build_scene(self, *_args):
        self.canvas.clear()
        self._dyn_buses = []
        self._dyn_pulses = []
        self._dyn_cores = []
        w, h = self.size
        if w < 10 or h < 10:
            return
        cx = self.x + w * 0.5
        cy = self.y + h * 0.34
        chip_sz = min(w * 0.44, h * 0.23, dp(164))
        half = chip_sz * 0.5

        with self.canvas:
            # Подложка текстолита с глубиной
            Color(0.014, 0.020, 0.028, 1)
            Rectangle(pos=self.pos, size=self.size)

            # Микротекстура печатной платы и переходные отверстия (vias)
            Color(0.035, 0.055, 0.075, 0.30)
            step = dp(24)
            gx = self.x + step * 0.5
            while gx < self.right:
                Line(points=[gx, self.y, gx, self.top], width=0.6)
                gx += step
            gy = self.y + step * 0.5
            while gy < self.top:
                Line(points=[self.x, gy, self.right, gy], width=0.6)
                gy += step

            # Шины передачи данных от центрального чипа к верхним модулям и периферии
            top_bus_y = self.top - dp(215)
            bus_paths = [
                [(cx - half * 0.65, cy + half), (cx - half * 0.65, cy + half + dp(26)), (self.x + w * 0.18, top_bus_y)],
                [(cx - half * 0.22, cy + half), (cx - half * 0.22, cy + half + dp(34)), (self.x + w * 0.38, top_bus_y)],
                [(cx + half * 0.22, cy + half), (cx + half * 0.22, cy + half + dp(34)), (self.x + w * 0.62, top_bus_y)],
                [(cx + half * 0.65, cy + half), (cx + half * 0.65, cy + half + dp(26)), (self.x + w * 0.82, top_bus_y)],
                [(cx - half, cy + half * 0.45), (self.x + dp(28), cy + half * 0.45), (self.x + dp(28), cy + half + dp(45))],
                [(cx + half, cy + half * 0.45), (self.right - dp(28), cy + half * 0.45), (self.right - dp(28), cy + half + dp(45))],
                [(cx - half, cy - half * 0.45), (self.x + dp(28), cy - half * 0.45), (self.x + dp(28), cy - half - dp(42))],
                [(cx + half, cy - half * 0.45), (self.right - dp(28), cy - half * 0.45), (self.right - dp(28), cy - half - dp(42))],
            ]
            for pts in bus_paths:
                flat = [coord for p in pts for coord in p]
                Color(0.08, 0.12, 0.17, 0.85)
                Line(points=flat, width=dp(2.4))
                c_bus = Color(0.20, 0.30, 0.44, 0.22)
                Line(points=flat, width=dp(1.2))
                self._dyn_buses.append(c_bus)
                # Контактные площадки (via pads) на концах дорожек
                ex, ey = pts[-1]
                Color(0.75, 0.56, 0.22, 0.75)
                Ellipse(pos=(ex - dp(3.2), ey - dp(3.2)), size=(dp(6.4), dp(6.4)))
                Color(0.02, 0.03, 0.04, 1)
                Ellipse(pos=(ex - dp(1.4), ey - dp(1.4)), size=(dp(2.8), dp(2.8)))

            # Импульсы пакетов, бегущие от чипа вверх к индикаторам
            for i in range(4):
                pts = bus_paths[i]
                x0, y0 = pts[1]
                x1, y1 = pts[2]
                c_p = Color(1.0, 0.78, 0.26, 0.0)
                r_p = Ellipse(pos=(x0, y0), size=(dp(4.8), dp(4.8)))
                self._dyn_pulses.append((c_p, r_p, (x0, y0, x1, y1)))

            # Боковые 3D-микроконтроллеры и SMD-конденсаторы на плате (объёмные, с фасками и выводами)
            self._draw_3d_ic(self.x + dp(14), cy + half + dp(26), dp(28), dp(42), pins_horiz=True)
            self._draw_3d_ic(self.right - dp(42), cy + half + dp(26), dp(28), dp(42), pins_horiz=True)
            self._draw_3d_ic(self.x + dp(16), cy - half - dp(54), dp(34), dp(24), pins_horiz=False)
            self._draw_3d_ic(self.right - dp(50), cy - half - dp(54), dp(34), dp(24), pins_horiz=False)

            for dy_off in (-dp(18), dp(12)):
                self._draw_smd_cap(cx - half - dp(24), cy + dy_off, dp(12), dp(6))
                self._draw_smd_cap(cx + half + dp(12), cy + dy_off, dp(12), dp(6))

            # Мягкое ореольное свечение под главным 3D-процессором
            self._c_glow = Color(0.30, 0.55, 0.90, 0.10)
            Ellipse(pos=(cx - chip_sz * 0.78, cy - chip_sz * 0.78), size=(chip_sz * 1.56, chip_sz * 1.56))

            # Многослойная 3D-тень и золотые выводы BGA/QFP вокруг главного процессора
            Color(0.004, 0.006, 0.010, 0.92)
            RoundedRectangle(pos=(cx - half - dp(3), cy - half - dp(9)), size=(chip_sz + dp(10), chip_sz + dp(10)), radius=[dp(14)])

            pin_cnt = 14
            pin_span = chip_sz * 0.78
            pin_start = -pin_span * 0.5
            pin_step = pin_span / (pin_cnt - 1)
            for i in range(pin_cnt):
                off = pin_start + i * pin_step
                Color(0.84, 0.65, 0.25, 0.95)
                Rectangle(pos=(cx + off - dp(1.3), cy + half - dp(1)), size=(dp(2.6), dp(7)))
                Rectangle(pos=(cx + off - dp(1.3), cy - half - dp(6)), size=(dp(2.6), dp(7)))
                Rectangle(pos=(cx - half - dp(6), cy + off - dp(1.3)), size=(dp(7), dp(2.6)))
                Rectangle(pos=(cx + half - dp(1), cy + off - dp(1.3)), size=(dp(7), dp(2.6)))

            # 3D-подложка чипа (зелёно-графитовый текстолит с объёмной нижней гранью)
            Color(0.025, 0.045, 0.055, 1)
            RoundedRectangle(pos=(cx - half, cy - half - dp(3)), size=(chip_sz, chip_sz), radius=[dp(12)])
            Color(0.050, 0.075, 0.090, 1)
            RoundedRectangle(pos=(cx - half, cy - half), size=(chip_sz, chip_sz), radius=[dp(12)])
            Color(0.24, 0.30, 0.38, 0.9)
            Line(rounded_rectangle=(cx - half, cy - half, chip_sz, chip_sz, dp(12)), width=1.2)

            # Металлическая теплораспределительная крышка (IHS) с текстурой и фаской
            lid_sz = chip_sz * 0.80
            lid_half = lid_sz * 0.5
            Color(0.01, 0.015, 0.02, 0.9)
            RoundedRectangle(pos=(cx - lid_half + dp(1), cy - lid_half - dp(2.5)), size=(lid_sz, lid_sz), radius=[dp(9)])
            Color(1, 1, 1, 1)
            RoundedRectangle(pos=(cx - lid_half, cy - lid_half), size=(lid_sz, lid_sz), radius=[dp(9)], texture=CHIP_DIE_TEX)
            # Верхний световой блик на металлической крышке для эффекта 3D-объёма
            Color(0.85, 0.92, 1.0, 0.14)
            Line(points=[cx - lid_half + dp(6), cy + lid_half - dp(1), cx + lid_half - dp(6), cy + lid_half - dp(1)], width=1.4)
            self._c_ring = Color(0.32, 0.52, 0.78, 0.30)
            Line(rounded_rectangle=(cx - lid_half, cy - lid_half, lid_sz, lid_sz, dp(9)), width=1.3)

            # 8 индикаторов вычислительных ядер внутри кристалла
            core_w = lid_sz * 0.16
            core_h = lid_sz * 0.11
            for row_idx, y_mult in enumerate((0.64, -0.64)):
                for col_idx in range(4):
                    kx = cx - lid_half * 0.74 + col_idx * (lid_sz * 0.49 / 3.0)
                    ky = cy + lid_half * y_mult - core_h * 0.5
                    c_core = Color(0.22, 0.45, 0.72, 0.24)
                    RoundedRectangle(pos=(kx, ky), size=(core_w, core_h), radius=[dp(2)])
                    self._dyn_cores.append(c_core)

            # Неподвижная 3D-эмблема Bitcoin в центре кристалла (без вращения)
            btc_sz = lid_sz * 0.50
            Color(1, 1, 1, 0.92)
            Rectangle(pos=(cx - btc_sz * 0.72, cy - btc_sz * 0.72), size=(btc_sz * 1.44, btc_sz * 1.44), texture=BTC_GLOW_TEX)
            Color(1, 1, 1, 1)
            Rectangle(pos=(cx - btc_sz * 0.5, cy - btc_sz * 0.5), size=(btc_sz, btc_sz), texture=BTC_GLYPH_TEX)

        self._update_dynamic_colors()

class ChipModuleCard(ButtonBehavior, BoxLayout):
    def __init__(self, title_txt, val_txt, accent_rgba=(0.45, 0.72, 0.98, 1), **kwargs):
        super().__init__(orientation="vertical", padding=(dp(6), dp(3)), spacing=dp(1), **kwargs)
        self.accent_rgba = accent_rgba
        self.title_lbl = Label(
            text=title_txt,
            font_size="8.5sp",
            bold=True,
            color=(0.56, 0.68, 0.82, 0.95),
            halign="center",
            valign="middle",
        )
        self.val_lbl = Label(
            text=val_txt,
            font_size="12.5sp",
            bold=True,
            color=accent_rgba,
            halign="center",
            valign="middle",
        )
        self.title_lbl.bind(size=lambda inst, val: setattr(inst, "text_size", val))
        self.val_lbl.bind(size=lambda inst, val: setattr(inst, "text_size", val))
        self.add_widget(self.title_lbl)
        self.add_widget(self.val_lbl)
        self.bind(pos=self._redraw, size=self._redraw)

    def _redraw(self, *_args):
        self.canvas.before.clear()
        with self.canvas.before:
            Color(0.005, 0.008, 0.012, 0.85)
            RoundedRectangle(pos=(self.x + dp(1.5), self.y - dp(2)), size=self.size, radius=[dp(7)])
            Color(0.032, 0.048, 0.072, 0.94)
            RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(7)])
            Color(self.accent_rgba[0], self.accent_rgba[1], self.accent_rgba[2], 0.35)
            Line(rounded_rectangle=(self.x, self.y, self.width, self.height, dp(7)), width=1.0)
            Color(self.accent_rgba[0], self.accent_rgba[1], self.accent_rgba[2], 0.88)
            Rectangle(pos=(self.x + dp(8), self.top - dp(1.6)), size=(self.width - dp(16), dp(1.6)))

class TraceProgressBar(Widget):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.progress = 0.0
        self.bar_color = (1.0, 0.62, 0.14, 0.95)
        self.bind(pos=self._redraw, size=self._redraw)

    def set_progress(self, val, color=None):
        self.progress = max(0.0, min(1.0, float(val)))
        if color:
            self.bar_color = color
        self._redraw()

    def _redraw(self, *_args):
        self.canvas.clear()
        with self.canvas:
            Color(0.05, 0.08, 0.12, 0.92)
            RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(3)])
            w = self.width * self.progress
            if w > dp(2):
                Color(*self.bar_color)
                RoundedRectangle(pos=self.pos, size=(w, self.height), radius=[dp(3)])

class LotMinerApp(App):
    def build(self):
        self.title = "Bitcoin Luck Terminal"
        self.data_dir = get_android_data_dir()
        self.cfg_file = os.path.join(self.data_dir, "lot_cfg.json")
        self.stats_file = os.path.join(self.data_dir, "lot_miner_stats.json")
        self.cmd_file = os.path.join(self.data_dir, "lot_miner_cmd.json")
        self.engine = None
        self.active_cores = 4
        self.thermal_mode = "ECO"
        self.local_ip = get_local_ip()
        self.last_stats = {}
        self.last_share_count = 0

        root = FloatLayout()
        self.chip_bg = CryptoChipWidget(size_hint=(1, 1), pos_hint={"x": 0, "y": 0})
        root.add_widget(self.chip_bg)

        # 1. Верхний терминальный блок (заголовок + адрес BTC + статус и рекорды вверху)
        top_box = BoxLayout(
            orientation="vertical",
            size_hint=(0.94, None),
            height=dp(194),
            pos_hint={"center_x": 0.5, "top": 0.992},
            padding=(dp(8), dp(5)),
            spacing=dp(4),
        )
        with top_box.canvas.before:
            self._top_shadow = Color(0.005, 0.008, 0.012, 0.85)
            self._top_shadow_rect = RoundedRectangle(pos=top_box.pos, size=top_box.size, radius=[dp(9)])
            self._top_bg = Color(0.028, 0.042, 0.065, 0.92)
            self._top_rect = RoundedRectangle(pos=top_box.pos, size=top_box.size, radius=[dp(9)])
            self._top_line_c = Color(0.28, 0.48, 0.72, 0.35)
            self._top_line = Line(rounded_rectangle=(0, 0, 10, 10, dp(9)), width=1.0)
        top_box.bind(pos=self._upd_top_box, size=self._upd_top_box)

        hdr_row = BoxLayout(size_hint_y=None, height=dp(26), spacing=dp(4))
        self.sys_lbl = Label(
            text="SYS // BLT",
            font_size="10.5sp",
            bold=True,
            color=(0.98, 0.72, 0.24, 1),
            halign="left",
            valign="middle",
            size_hint_x=0.36,
        )
        self.sys_lbl.bind(size=lambda inst, val: setattr(inst, "text_size", val))

        self.mode_btn = Button(
            text="ECO",
            font_size="10sp",
            bold=True,
            size_hint_x=0.20,
            background_normal="",
            background_color=(0.14, 0.36, 0.24, 0.92),
            color=(0.72, 1.0, 0.84, 1),
        )
        self.mode_btn.bind(on_press=self.toggle_thermal_mode)

        self.p2p_btn = Button(
            text="P2P:1 [+]",
            font_size="10sp",
            bold=True,
            size_hint_x=0.24,
            background_normal="",
            background_color=(0.12, 0.26, 0.42, 0.92),
            color=(0.75, 0.90, 1.0, 1),
        )
        self.p2p_btn.bind(on_press=self.open_p2p_popup)

        self.exit_btn = Button(
            text="ВЫКЛ",
            font_size="10sp",
            bold=True,
            size_hint_x=0.20,
            background_normal="",
            background_color=(0.35, 0.14, 0.16, 0.90),
            color=(1.0, 0.72, 0.72, 1),
        )
        self.exit_btn.bind(on_press=self.full_shutdown)
        hdr_row.add_widget(self.sys_lbl)
        hdr_row.add_widget(self.mode_btn)
        hdr_row.add_widget(self.p2p_btn)
        hdr_row.add_widget(self.exit_btn)

        addr_row = BoxLayout(size_hint_y=None, height=dp(32), spacing=dp(5))
        self.wallet_input = TextInput(
            hint_text="BTC адрес (bc1q... или 1...)",
            multiline=False,
            font_size="11.5sp",
            padding=(dp(8), dp(7)),
            background_normal="",
            background_active="",
            background_color=(0.014, 0.022, 0.034, 0.95),
            foreground_color=(0.94, 0.97, 1.0, 1),
            hint_text_color=(0.42, 0.54, 0.68, 0.8),
            cursor_color=(1.0, 0.70, 0.22, 1),
        )
        self.paste_btn = Button(
            text="ВСТАВИТЬ",
            font_size="10sp",
            bold=True,
            size_hint_x=None,
            width=dp(68),
            background_normal="",
            background_color=(0.14, 0.28, 0.45, 0.95),
            color=(0.82, 0.94, 1.0, 1),
        )
        self.paste_btn.bind(on_press=self.paste_wallet)
        addr_row.add_widget(self.wallet_input)
        addr_row.add_widget(self.paste_btn)

        # Сводка телеметрии и рекордов прямо в верхнем блоке
        self.top_meta_lbl = Label(
            text="ШЛЮЗ: OFFLINE  |  ПУЛ ШАР: 0  |  РЕКОРД: 0",
            font_size="9.5sp",
            bold=True,
            color=(0.68, 0.82, 0.96, 0.95),
            halign="left",
            valign="middle",
            size_hint_y=None,
            height=dp(18),
        )
        self.top_meta_lbl.bind(size=lambda inst, val: setattr(inst, "text_size", val))

        self.progress_bar = TraceProgressBar(size_hint_y=None, height=dp(5))

        # Крупное читаемое окно свежего лога внутри верхнего блока
        self.log_lbl = Label(
            text="Контроллер в режиме ожидания. Подайте питание.",
            font_size="11sp",
            bold=True,
            color=(0.96, 0.92, 0.80, 1),
            halign="left",
            valign="top",
        )
        self.log_lbl.bind(size=lambda inst, val: setattr(inst, "text_size", val))

        top_box.add_widget(hdr_row)
        top_box.add_widget(addr_row)
        top_box.add_widget(self.top_meta_lbl)
        top_box.add_widget(self.progress_bar)
        top_box.add_widget(self.log_lbl)
        root.add_widget(top_box)

        # 2. Верхняя панель 3D-микросхем телеметрии (прямо под верхним терминалом)
        metrics_row = BoxLayout(
            size_hint=(0.94, None),
            height=dp(44),
            pos_hint={"center_x": 0.5, "top": 0.720},
            spacing=dp(6),
        )
        self.card_rate = ChipModuleCard("МОЩНОСТЬ ЧИПА", "0.00 MH/s", accent_rgba=(0.45, 0.85, 1.0, 1))
        self.card_shares = ChipModuleCard("ШАРЫ / БИЛЕТЫ", "0 / 0", accent_rgba=(1.0, 0.72, 0.24, 1))
        self.card_won = ChipModuleCard("БАЛАНС BLT", "0.00 BLT", accent_rgba=(0.35, 0.92, 0.62, 1))
        self.card_won.bind(on_press=self.open_p2p_popup)
        metrics_row.add_widget(self.card_rate)
        metrics_row.add_widget(self.card_shares)
        metrics_row.add_widget(self.card_won)
        root.add_widget(metrics_row)

        # 3. Нижняя компактная панель управления питанием и ядрами
        ctrl_row = BoxLayout(
            size_hint=(0.94, None),
            height=dp(38),
            pos_hint={"center_x": 0.5, "y": 0.015},
            spacing=dp(6),
        )
        self.cores_btn = Button(
            text="CORE:4",
            font_size="10.5sp",
            bold=True,
            size_hint_x=0.26,
            background_normal="",
            background_color=(0.10, 0.17, 0.26, 0.95),
            color=(0.75, 0.88, 1.0, 1),
        )
        self.cores_btn.bind(on_press=self.cycle_cores)

        self.power_btn = Button(
            text="ПОДАТЬ ПИТАНИЕ НА ЧИП",
            font_size="11sp",
            bold=True,
            size_hint_x=0.74,
            background_normal="",
            background_color=(0.14, 0.44, 0.28, 0.96),
            color=(0.90, 1.0, 0.94, 1),
        )
        self.power_btn.bind(on_press=self.toggle_power)
        ctrl_row.add_widget(self.cores_btn)
        ctrl_row.add_widget(self.power_btn)
        root.add_widget(ctrl_row)

        self.load_saved_config()
        Clock.schedule_once(self._boot_engine, 0.2)
        Clock.schedule_interval(self.poll_service_stats, 0.6)
        return root

    def _upd_top_box(self, inst, _val):
        self._top_shadow_rect.pos = (inst.x + dp(1.5), inst.y - dp(2))
        self._top_shadow_rect.size = inst.size
        self._top_rect.pos = inst.pos
        self._top_rect.size = inst.size
        self._top_line.rounded_rectangle = (inst.x, inst.y, inst.width, inst.height, dp(9))

    def _boot_engine(self, _dt):
        set_android_background_mode(True, ask_battery=False)
        if not os.path.exists(self.stats_file):
            self.engine = MinerEngine(data_dir=self.data_dir)
            self.engine.save_stats()

    def _send_cmd(self, payload: dict):
        try:
            payload["ts"] = time.time()
            tmp = self.cmd_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f)
            os.replace(tmp, self.cmd_file)
        except Exception:
            pass
        if self.engine:
            act = payload.get("action")
            if act == "start":
                self.engine.start_mining(
                    payload.get("wallet", ""),
                    int(payload.get("cores", 4)),
                    payload.get("thermal_mode", self.thermal_mode),
                )
            elif act == "stop":
                self.engine.stop_mining()
            elif act == "set_mode":
                self.engine.set_thermal_mode(payload.get("thermal_mode", "ECO"))

    def load_saved_config(self):
        try:
            if os.path.exists(self.cfg_file):
                with open(self.cfg_file, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                self.wallet_input.text = cfg.get("wallet", "")
                self.active_cores = int(cfg.get("cores", 4))
                self.thermal_mode = "FARM" if str(cfg.get("thermal_mode", "ECO")).upper() == "FARM" else "ECO"
                self.cores_btn.text = f"CORE:{self.active_cores}"
                self.chip_bg.active_cores = self.active_cores
                self._apply_mode_btn_style()
        except Exception:
            pass

    def save_config(self):
        try:
            with open(self.cfg_file, "w", encoding="utf-8") as f:
                json.dump({
                    "wallet": self.wallet_input.text.strip(),
                    "cores": self.active_cores,
                    "thermal_mode": self.thermal_mode,
                }, f)
        except Exception:
            pass

    def _apply_mode_btn_style(self):
        if self.thermal_mode == "FARM":
            self.mode_btn.text = "FARM"
            self.mode_btn.background_color = (0.45, 0.24, 0.08, 0.94)
            self.mode_btn.color = (1.0, 0.80, 0.42, 1)
        else:
            self.mode_btn.text = "ECO"
            self.mode_btn.background_color = (0.14, 0.36, 0.24, 0.92)
            self.mode_btn.color = (0.72, 1.0, 0.84, 1)

    def toggle_thermal_mode(self, _inst):
        self.thermal_mode = "FARM" if self.thermal_mode == "ECO" else "ECO"
        self._apply_mode_btn_style()
        self.save_config()
        self._send_cmd({"action": "set_mode", "thermal_mode": self.thermal_mode})

    def paste_wallet(self, _inst):
        try:
            txt = Clipboard.paste()
            if txt:
                self.wallet_input.text = txt.strip()
                self.save_config()
        except Exception:
            pass

    def cycle_cores(self, _inst):
        order = [1, 4, 8]
        nxt = order[(order.index(self.active_cores) + 1) % len(order)] if self.active_cores in order else 4
        self.active_cores = nxt
        self.cores_btn.text = f"CORE:{nxt}"
        self.chip_bg.active_cores = nxt
        self.save_config()

    def toggle_power(self, _inst):
        is_running = bool(self.last_stats.get("running", False))
        if not is_running:
            w = self.wallet_input.text.strip()
            if len(w) < 14:
                self.log_lbl.text = "Ошибка: вставьте корректный BTC-адрес перед подачей питания."
                return
            self.save_config()
            set_android_background_mode(True, ask_battery=True)
            self._send_cmd({
                "action": "start",
                "wallet": w,
                "cores": self.active_cores,
                "thermal_mode": self.thermal_mode,
            })
        else:
            self._send_cmd({"action": "stop"})

    def full_shutdown(self, _inst):
        self._send_cmd({"action": "stop"})
        set_android_background_mode(False, ask_battery=False)
        App.get_running_app().stop()

    def open_p2p_popup(self, _inst):
        st = self.last_stats
        peers = st.get("active_peers", [])
        tickets = st.get("recent_tickets", [])
        in_pot = "ДА (В КУБЫШКЕ)" if st.get("in_pot") else "ОЖИДАЕТ БИЛЕТ"
        gpu_line = "GPU MALI-G57: АКТИВЕН" if st.get("gpu_active") else f"GPU: {st.get('gpu_status', 'ОЖИДАНИЕ')}"
        peers_txt = "\n".join(f"• {p}" for p in peers) if peers else "• Поиск активных узлов..."
        tk_txt = "\n".join(
            f"• {t.get('wallet', '')[:10]}... | {t.get('pool', '')} ({t.get('ts', '')})"
            for t in tickets
        ) if tickets else "• Пока нет подписанных билетов"

        body = BoxLayout(orientation="vertical", padding=dp(10), spacing=dp(8))
        info = Label(
            text=(
                f"IP УЗЛА: {self.local_ip}:8545  |  ВЫСОТА BLT: {st.get('lot_height', 0)}\n"
                f"СТАТУС: {in_pot}  |  УДАЧА: x{st.get('luck', 1.0):.2f}\n"
                f"{gpu_line}  |  ТЕМП.: {st.get('bat_temp', 0.0)}°C ({st.get('bat_pct', 100)}%)\n"
                f"РЕКОРД СЛОЖНОСТИ: {st.get('best_diff_fmt', '0')}  |  БЛОКОВ BTC: {st.get('btc_blocks_found', 0)}\n\n"
                f"АКТИВНЫЕ ПИРЫ ({st.get('peers_cnt', 1)}):\n{peers_txt}\n\n"
                f"ПОСЛЕДНИЕ БИЛЕТЫ В СЕТИ:\n{tk_txt}"
            ),
            font_size="10.5sp",
            color=(0.88, 0.95, 1.0, 1),
            halign="left",
            valign="top",
            size_hint_y=None,
        )
        info.bind(size=lambda inst, val: setattr(inst, "text_size", (val[0], None)))
        info.bind(texture_size=lambda inst, val: setattr(inst, "height", val[1] + dp(10)))

        scroll = ScrollView()
        scroll.add_widget(info)

        close_btn = Button(
            text="ЗАКРЫТЬ",
            size_hint_y=None,
            height=dp(36),
            font_size="11sp",
            bold=True,
            background_normal="",
            background_color=(0.16, 0.30, 0.48, 1),
            color=(0.9, 0.96, 1, 1),
        )
        body.add_widget(scroll)
        body.add_widget(close_btn)

        popup = Popup(
            title="P2P СЕТЬ & РЕЕСТР BLT",
            content=body,
            size_hint=(0.92, 0.72),
            background_color=(0.03, 0.05, 0.08, 0.98),
        )
        close_btn.bind(on_press=popup.dismiss)
        popup.open()

    def poll_service_stats(self, _dt):
        try:
            if not os.path.exists(self.stats_file):
                return
            with open(self.stats_file, "r", encoding="utf-8") as f:
                st = json.load(f)
            self.last_stats = st
        except Exception:
            return

        is_run = bool(st.get("running", False))
        khs = float(st.get("khs", 0.0))
        shares = int(st.get("shares_found", 0))
        pool_ok = int(st.get("pool_shares_sent", 0))
        tickets = int(st.get("tickets_sent", 0))
        best_fmt = st.get("best_diff_fmt", "0")
        won_lot = float(st.get("won_lot", 0.0))
        peers_cnt = int(st.get("peers_cnt", 1))
        pool_name = st.get("active_pool", "OFFLINE")
        log_txt = st.get("log_text", "")
        prog = float(st.get("prog", 0.0))
        t_ready = bool(st.get("ticket_ready", False))
        t_state = st.get("thermal_state", "OK")
        bat_temp = float(st.get("bat_temp", 0.0))
        bat_pct = int(st.get("bat_pct", 100))
        gpu_on = bool(st.get("gpu_active", False))
        gpu_st = st.get("gpu_status", "")

        if is_run and gpu_on:
            self.sys_lbl.text = "BLT [CPU+GPU]"
            self.sys_lbl.color = (0.35, 0.96, 0.65, 1)
        elif is_run:
            self.sys_lbl.text = f"BLT [CPU|{gpu_st}]" if gpu_st else "BLT [CPU]"
            self.sys_lbl.color = (0.98, 0.72, 0.24, 1)
        else:
            self.sys_lbl.text = "SYS // BLT"
            self.sys_lbl.color = (0.98, 0.72, 0.24, 1)

        if khs >= 1000.0:
            self.card_rate.val_lbl.text = f"{khs / 1000.0:.2f} MH/s"
        else:
            self.card_rate.val_lbl.text = f"{khs:.1f} kH/s"

        self.card_shares.val_lbl.text = f"{shares} / {tickets}"
        self.card_won.val_lbl.text = f"{won_lot:.2f} BLT"
        self.p2p_btn.text = f"P2P:{peers_cnt} [+]"

        temp_tag = f"  [{bat_temp:.1f}°C | {bat_pct}%]" if bat_temp > 0 else ""
        self.top_meta_lbl.text = f"ШЛЮЗ: {pool_name}  |  ШАР: {pool_ok}  |  РЕК: {best_fmt}{temp_tag}"
        self.log_lbl.text = log_txt

        if t_state == "PAUSE":
            self.log_lbl.color = (1.0, 0.42, 0.35, 1)
        elif t_state == "THROTTLE":
            self.log_lbl.color = (1.0, 0.78, 0.28, 1)
        else:
            self.log_lbl.color = (0.96, 0.92, 0.80, 1)

        if shares > self.last_share_count:
            self.chip_bg.trigger_share_wave()
        self.last_share_count = shares

        self.chip_bg.active = is_run
        if is_run:
            self.power_btn.text = "ОТКЛЮЧИТЬ ПИТАНИЕ"
            self.power_btn.background_color = (0.46, 0.16, 0.18, 0.96)
            self.power_btn.color = (1.0, 0.82, 0.82, 1)
            bar_col = (0.30, 0.95, 0.58, 0.98) if t_ready else (1.0, 0.65, 0.15, 0.95)
            self.progress_bar.set_progress(prog, color=bar_col)
        else:
            self.power_btn.text = "ПОДАТЬ ПИТАНИЕ НА ЧИП"
            self.power_btn.background_color = (0.14, 0.44, 0.28, 0.96)
            self.power_btn.color = (0.90, 1.0, 0.94, 1)
            self.progress_bar.set_progress(0.0)

    def on_pause(self):
        self.chip_bg.paused = True
        return True

    def on_resume(self):
        self.chip_bg.paused = False

if __name__ == "__main__":
    LotMinerApp().run()

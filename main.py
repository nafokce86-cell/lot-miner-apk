import hashlib
import json
import math
import os
import random
import socket
import struct
import threading
import time
import urllib.error
import urllib.request

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Ellipse, Line, PopMatrix, PushMatrix, Rotate, RoundedRectangle, Translate
from kivy.metrics import dp
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget

Window.clearcolor = (0.043, 0.036, 0.028, 1)

SERVER_URL = "http://192.168.1.3:8545"
POOLS = [("public-pool.io", 21496), ("solo.ckpool.org", 3333)]
dsha = lambda b: hashlib.sha256(hashlib.sha256(b).digest()).digest()

def set_android_wakelock(enable: bool):
    try:
        from jnius import autoclass
        PythonActivity = autoclass("org.kivy.android.PythonActivity")
        activity = PythonActivity.mActivity
        Context = autoclass("android.content.Context")
        PowerManager = autoclass("android.os.PowerManager")
        pm = activity.getSystemService(Context.POWER_SERVICE)
        if enable and not hasattr(set_android_wakelock, "wl"):
            wl = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "LOTMiner::WakeLock")
            wl.acquire()
            set_android_wakelock.wl = wl
        elif not enable and hasattr(set_android_wakelock, "wl"):
            set_android_wakelock.wl.release()
            del set_android_wakelock.wl
    except Exception:
        pass

class FallingCouponsBg(Widget):
    def __init__(self, cloud_widget, drum_widget, count=9, **kwargs):
        super().__init__(**kwargs)
        self.cloud = cloud_widget
        self.drum = drum_widget
        self.items = []
        for _ in range(count):
            depth = random.uniform(0.45, 1.0)
            self.items.append(self._make_item(depth, init_y=True))
        self.items.sort(key=lambda it: it["depth"])
        Clock.schedule_interval(self._step, 1.0 / 30.0)

    def _bounds(self):
        w = self.width if self.width > 10 else Window.width
        h = self.height if self.height > 10 else Window.height
        top_y = self.cloud.y + dp(14) if (self.cloud and self.cloud.width > 10) else h * 0.78
        bot_y = self.drum.center_y + dp(72) if (self.drum and self.drum.width > 10) else h * 0.56
        cx = self.drum.center_x if (self.drum and self.drum.width > 10) else w * 0.5
        return cx, top_y, bot_y

    def _make_item(self, depth, init_y=False):
        cx, top_y, bot_y = self._bounds()
        if top_y <= bot_y + dp(15):
            top_y = bot_y + dp(110)
        cw = dp(32) * depth
        ch = dp(14) * depth
        offset_top = random.uniform(-dp(52), dp(52))
        offset_bot = random.uniform(-dp(11), dp(11))
        return {
            "depth": depth,
            "w": cw,
            "h": ch,
            "off_top": offset_top,
            "off_bot": offset_bot,
            "x": cx + offset_top - cw * 0.5,
            "y": random.uniform(bot_y, top_y) if init_y else top_y - random.uniform(0, dp(6)),
            "vy": dp(11 + 14 * depth),
            "phase": random.uniform(0, math.tau),
            "freq": random.uniform(1.1, 1.8),
            "amp": dp(8 + 12 * depth),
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

                span = max(dp(20), top_y - bot_y)
                p = max(0.0, min(1.0, (top_y - it["y"]) / span))
                corridor = it["off_top"] * (1.0 - p) + it["off_bot"] * p
                sway = math.sin(it["phase"]) * it["amp"] * (1.0 - p)
                it["x"] = cx + corridor + sway - it["w"] * 0.5
                tilt = math.cos(it["phase"]) * (20.0 * (1.0 - 0.6 * p))

                d = it["depth"]
                cw, ch = it["w"], it["h"]
                fade_in = min(1.0, max(0.0, (top_y - it["y"]) / dp(18)))
                fade_out = min(1.0, max(0.0, (it["y"] - bot_y) / dp(14)))
                alpha = (0.16 + 0.44 * (d ** 1.4)) * fade_in * fade_out

                PushMatrix()
                Translate(it["x"] + cw * 0.5, it["y"] + ch * 0.5, 0)
                Rotate(angle=tilt, axis=(0, 0, 1))

                Color(0.96, 0.56, 0.10, alpha * 0.30)
                RoundedRectangle(pos=(-cw * 0.62, -ch * 0.65), size=(cw * 1.24, ch * 1.30), radius=[dp(7) * d])

                Color(0.95, 0.55, 0.09, alpha)
                RoundedRectangle(pos=(-cw * 0.5, -ch * 0.5), size=(cw, ch), radius=[dp(4.5) * d])

                Color(0.10, 0.07, 0.03, alpha * 0.85)
                lx = cw * 0.16
                Line(points=[lx, -ch * 0.38, lx, ch * 0.38], width=max(0.8, 1.1 * d))

                Color(1.0, 0.94, 0.80, alpha * 1.15)
                r = ch * 0.28
                bx = -cw * 0.24
                Line(circle=(bx, 0, r), width=max(0.9, 1.2 * d))
                Line(points=[bx - r * 0.25, -r * 0.45, bx - r * 0.25, r * 0.45], width=max(0.9, 1.1 * d))

                PopMatrix()

class BtcCloudCoupon(Widget):
    def __init__(self, **kwargs):
        super().__init__(size_hint=(None, None), size=(dp(246), dp(96)), pos_hint={"center_x": 0.5}, **kwargs)
        self.t = 0.0
        self.lbl_b = Label(text="B", bold=True, font_size="24sp", color=(1, 1, 1, 1))
        self.lbl_title = Label(text="LOT CLOUD", bold=True, font_size="15sp", color=(1, 1, 1, 1))
        self.lbl_sub = Label(text="BTC POW GENERATOR", font_size="8.5sp", color=(1, 0.94, 0.82, 0.95))
        self.add_widget(self.lbl_b)
        self.add_widget(self.lbl_title)
        self.add_widget(self.lbl_sub)
        Clock.schedule_interval(self._animate, 1.0 / 30.0)

    def _animate(self, dt):
        self.t += dt
        sway_x = math.sin(self.t * 1.0) * dp(4)
        bob_y = math.cos(self.t * 1.4) * dp(2.5)
        tilt = math.sin(self.t * 1.0) * 1.5

        cx = self.center_x + sway_x
        cy = self.center_y + bob_y

        self.canvas.before.clear()
        with self.canvas.before:
            PushMatrix()
            Translate(cx, cy, 0)
            Rotate(angle=tilt, axis=(0, 0, 1))

            Color(0.97, 0.58, 0.10, 0.06)
            Ellipse(pos=(-dp(136), -dp(50)), size=(dp(272), dp(100)))
            Color(0.97, 0.58, 0.10, 0.11)
            Ellipse(pos=(-dp(118), -dp(40)), size=(dp(236), dp(80)))

            Color(0.95, 0.55, 0.09, 1.0)
            Ellipse(pos=(-dp(92), -dp(20)), size=(dp(72), dp(60)))
            Ellipse(pos=(-dp(44), -dp(10)), size=(dp(88), dp(66)))
            Ellipse(pos=(dp(22), -dp(20)), size=(dp(70), dp(58)))

            RoundedRectangle(pos=(-dp(102), -dp(32)), size=(dp(204), dp(54)), radius=[dp(24)])

            Color(1.0, 0.84, 0.55, 0.55)
            Line(rounded_rectangle=(-dp(102), -dp(32), dp(204), dp(54), dp(24)), width=1.2)

            Color(0.14, 0.09, 0.03, 0.65)
            Line(points=[dp(50), -dp(25), dp(50), dp(16)], width=1.3)

            Color(1, 1, 1, 0.22)
            Ellipse(pos=(-dp(86), -dp(22)), size=(dp(38), dp(38)))
            Color(1, 1, 1, 1)
            Line(circle=(-dp(67), -dp(3), dp(18)), width=1.6)
            PopMatrix()

        self.lbl_b.center = (cx - dp(67), cy - dp(3))
        self.lbl_title.center = (cx + dp(3), cy + dp(4))
        self.lbl_sub.center = (cx + dp(3), cy - dp(12))
class LotteryDrum(Widget):
    def __init__(self, **kwargs):
        super().__init__(size_hint=(None, None), size=(dp(240), dp(168)), pos_hint={"center_x": 0.5}, **kwargs)
        self.angle = 0.0
        self.spinning = False
        self.inner_tickets = []
        for i in range(7):
            self.inner_tickets.append({
                "ang": (math.tau / 7.0) * i,
                "rad": random.uniform(dp(18), dp(46)),
                "spd": random.uniform(0.22, 0.38),
                "w": dp(26),
                "h": dp(12),
            })
        Clock.schedule_interval(self._step, 1.0 / 30.0)

    def _step(self, dt):
        speed = 0.32 if self.spinning else 0.06
        self.angle += speed * dt
        cx, cy = self.center_x, self.center_y + dp(8)
        r_drum = dp(68)

        self.canvas.before.clear()
        with self.canvas.before:
            glow_c = (0.22, 0.85, 0.50) if self.spinning else (0.97, 0.58, 0.10)
            Color(glow_c[0], glow_c[1], glow_c[2], 0.06)
            Ellipse(pos=(cx - r_drum * 1.32, cy - r_drum * 1.32), size=(r_drum * 2.64, r_drum * 2.64))
            Color(glow_c[0], glow_c[1], glow_c[2], 0.10)
            Ellipse(pos=(cx - r_drum * 1.14, cy - r_drum * 1.14), size=(r_drum * 2.28, r_drum * 2.28))

            Color(0.08, 0.065, 0.05, 0.88)
            Ellipse(pos=(cx - r_drum, cy - r_drum), size=(r_drum * 2, r_drum * 2))

            for tk in self.inner_tickets:
                tk["ang"] += tk["spd"] * (1.0 if self.spinning else 0.25) * dt
                tx = cx + math.cos(tk["ang"]) * tk["rad"]
                ty = cy + math.sin(tk["ang"]) * tk["rad"] * 0.82
                PushMatrix()
                Translate(tx, ty, 0)
                Rotate(angle=math.degrees(tk["ang"]) * 1.2, axis=(0, 0, 1))
                Color(0.95, 0.55, 0.09, 0.78 if self.spinning else 0.45)
                RoundedRectangle(pos=(-tk["w"] * 0.5, -tk["h"] * 0.5), size=(tk["w"], tk["h"]), radius=[dp(3.5)])
                Color(1.0, 0.92, 0.75, 0.85)
                Line(circle=(-tk["w"] * 0.22, 0, dp(3.2)), width=1.0)
                PopMatrix()

            Color(glow_c[0], glow_c[1], glow_c[2], 0.45)
            for k in range(4):
                a = self.angle + (math.pi / 4.0) * k
                x1, y1 = cx + math.cos(a) * r_drum, cy + math.sin(a) * r_drum
                x2, y2 = cx - math.cos(a) * r_drum, cy - math.sin(a) * r_drum
                Line(points=[x1, y1, x2, y2], width=1.0)

            Color(glow_c[0], glow_c[1], glow_c[2], 0.85)
            Line(circle=(cx, cy, r_drum), width=1.8)
            Color(0.14, 0.11, 0.07, 1.0)
            RoundedRectangle(pos=(cx - dp(26), cy + r_drum - dp(6)), size=(dp(52), dp(11)), radius=[dp(5)])
            Color(glow_c[0], glow_c[1], glow_c[2], 0.9)
            Line(rounded_rectangle=(cx - dp(26), cy + r_drum - dp(6), dp(52), dp(11), dp(5)), width=1.2)

class CardBox(BoxLayout):
    def __init__(self, bg=(0.09, 0.075, 0.058, 0.94), border=(0.35, 0.24, 0.11, 0.85), glow=(0.95, 0.55, 0.09, 0.045), radius=14, **kwargs):
        super().__init__(**kwargs)
        self.bg_color = bg
        self.border_color = border
        self.glow_color = glow
        self.rad = dp(radius)
        with self.canvas.before:
            self._c_gl1 = Color(glow[0], glow[1], glow[2], glow[3] * 0.55)
            self._r_gl1 = RoundedRectangle(pos=self.pos, size=self.size, radius=[self.rad + dp(8)])
            self._c_gl2 = Color(*self.glow_color)
            self._r_gl2 = RoundedRectangle(pos=self.pos, size=self.size, radius=[self.rad + dp(4)])
            self._c_bg = Color(*self.bg_color)
            self._r_bg = RoundedRectangle(pos=self.pos, size=self.size, radius=[self.rad])
            self._c_bd = Color(*self.border_color)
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
        super().__init__(size_hint_y=None, height=dp(5), **kwargs)
        self.value = 0.0
        self.bar_color = (0.97, 0.58, 0.10, 0.9)
        with self.canvas:
            Color(0.16, 0.13, 0.09, 0.9)
            self._bg = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(2.5)])
            self._c_fg = Color(*self.bar_color)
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

class DrumConnectButton(ButtonBehavior, CardBox):
    def __init__(self, **kwargs):
        super().__init__(
            orientation="horizontal",
            bg=(0.24, 0.16, 0.07, 0.98),
            border=(0.95, 0.56, 0.10, 0.95),
            glow=(0.97, 0.58, 0.10, 0.08),
            radius=15,
            padding=[dp(14), dp(10)],
            spacing=dp(10),
            size_hint_y=None,
            height=dp(64),
            **kwargs
        )
        dot_box = Widget(size_hint=(None, None), size=(dp(14), dp(14)), pos_hint={"center_y": 0.5})
        with dot_box.canvas:
            self._dot_c = Color(0.97, 0.58, 0.10, 1)
            self._dot = Ellipse(pos=dot_box.pos, size=dot_box.size)
        dot_box.bind(pos=lambda w, _: setattr(self._dot, "pos", w.pos))
        self.add_widget(dot_box)

        txt_col = BoxLayout(orientation="vertical", spacing=dp(2))
        self.main_lbl = Label(text="ЗАРЯДИТЬ BTC В БАРАБАН", bold=True, font_size="14sp", color=(0.98, 0.65, 0.15, 1), halign="left", valign="bottom")
        self.sub_lbl = Label(text="Участие в лотерее LOT и соло-блоках BTC", font_size="11sp", color=(0.76, 0.73, 0.68, 1), halign="left", valign="top")
        self.main_lbl.bind(size=self.main_lbl.setter("text_size"))
        self.sub_lbl.bind(size=self.sub_lbl.setter("text_size"))
        txt_col.add_widget(self.main_lbl)
        txt_col.add_widget(self.sub_lbl)
        self.add_widget(txt_col)

        self.state_lbl = Label(text="Пуск", bold=True, font_size="13sp", color=(0.98, 0.65, 0.15, 1), size_hint_x=None, width=dp(58), halign="right", valign="middle")
        self.state_lbl.bind(size=self.state_lbl.setter("text_size"))
        self.add_widget(self.state_lbl)

    def set_active(self, active: bool):
        if active:
            self.set_colors((0.08, 0.24, 0.16, 0.98), (0.18, 0.65, 0.40, 0.95), (0.20, 0.85, 0.50, 0.09))
            self._dot_c.rgba = (0.25, 0.88, 0.52, 1)
            self.main_lbl.text = "БАРАБАН В СЕТИ BTC"
            self.main_lbl.color = (0.30, 0.90, 0.55, 1)
            self.state_lbl.text = "В игре"
            self.state_lbl.color = (0.30, 0.90, 0.55, 1)
        else:
            self.set_colors((0.24, 0.16, 0.07, 0.98), (0.95, 0.56, 0.10, 0.95), (0.97, 0.58, 0.10, 0.08))
            self._dot_c.rgba = (0.97, 0.58, 0.10, 1)
            self.main_lbl.text = "ЗАРЯДИТЬ BTC В БАРАБАН"
            self.main_lbl.color = (0.98, 0.65, 0.15, 1)
            self.state_lbl.text = "Пуск"
            self.state_lbl.color = (0.98, 0.65, 0.15, 1)

class LOTMinerApp(App):
    def build(self):
        self.running = False
        self.shares_sent = 0
        self.total_hashes = 0
        self.last_ticket_prevhash = ""
        self.cfg_file = os.path.join(self.user_data_dir, "lot_cfg.json")

        root = FloatLayout()
        self.cloud_widget = BtcCloudCoupon()
        self.drum_widget = LotteryDrum()
        self.bg_coupons = FallingCouponsBg(cloud_widget=self.cloud_widget, drum_widget=self.drum_widget, count=9)
        root.add_widget(self.bg_coupons)

        screen = BoxLayout(orientation="vertical", padding=[dp(16), dp(12), dp(16), dp(16)], spacing=dp(8))

        top_bar = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(30), spacing=dp(8))
        pill_t = CardBox(bg=(0.11, 0.09, 0.06, 0.92), border=(0.45, 0.30, 0.12, 0.85), glow=(0.95, 0.55, 0.09, 0.04), radius=14, padding=[dp(8), 0])
        self.tickets_lbl = Label(text="Билетов: 0", bold=True, font_size="11.5sp", color=(0.98, 0.72, 0.22, 1))
        pill_t.add_widget(self.tickets_lbl)

        pill_h = CardBox(bg=(0.10, 0.08, 0.06, 0.92), border=(0.35, 0.25, 0.12, 0.85), glow=(0.95, 0.55, 0.09, 0.035), radius=14, padding=[dp(8), 0])
        self.hashes_lbl = Label(text="Хеши: 0.0M", bold=True, font_size="11.5sp", color=(0.86, 0.80, 0.70, 1))
        pill_h.add_widget(self.hashes_lbl)

        pill_s = CardBox(bg=(0.07, 0.22, 0.16, 0.94), border=(0.16, 0.55, 0.38, 0.85), glow=(0.20, 0.85, 0.50, 0.045), radius=14, padding=[dp(8), 0])
        self.speed_pill = Label(text="0.0 kH/s", bold=True, font_size="11.5sp", color=(0.25, 0.88, 0.55, 1))
        pill_s.add_widget(self.speed_pill)

        top_bar.add_widget(pill_t)
        top_bar.add_widget(pill_h)
        top_bar.add_widget(pill_s)
        screen.add_widget(top_bar)

        screen.add_widget(self.cloud_widget)
        screen.add_widget(Widget(size_hint_y=0.14))
        screen.add_widget(self.drum_widget)

        self.pilot_btn = DrumConnectButton()
        self.pilot_btn.bind(on_press=self.toggle_mining)
        screen.add_widget(self.pilot_btn)
                for nonce in range(250_000):
                    if not self.running:
                        break
                    hashes += 1
                    self.total_hashes += 1
                    header = prefix + struct.pack("<I", nonce)
                    h = dsha(header)[::-1]

                    if hashes % 25000 == 0:
                        time.sleep(0.002)
                        kh = (hashes / max(0.1, time.time() - t0)) / 1000.0
                        ticket_ready = (prevhash == self.last_ticket_prevhash)
                        self.ui_update(
                            speed_text=f"{kh:.1f} kH/s",
                            hashes_m=self.total_hashes / 1_000_000.0,
                            prog=1.0 if ticket_ready else min(0.95, (hashes % 1_200_000) / 1_200_000.0),
                            prog_col=(0.25, 0.88, 0.55, 0.95) if ticket_ready else (0.97, 0.58, 0.10, 0.95),
                        )

                    if h[:8] == b"\x00" * 8:
                        try:
                            sub_msg = f'{{"id":4,"method":"mining.submit","params":["{wallet}","{job_id}","{en2}","{ntime}","{nonce:08x}"]}}\n'
                            p_sock.sendall(sub_msg.encode())
                            self.ui_update(log_text="ДЖЕКПОТ! Отправлена шара блока в сеть Bitcoin!")
                        except Exception:
                            pass

                    if h[0] == 0 and h[1] == 0 and h[2] < 16 and prevhash != self.last_ticket_prevhash:
                        self.last_ticket_prevhash = prevhash
                        ok, ans = self.send_share(wallet, header.hex())
                        if ok:
                            self.shares_sent += 1
                        self.ui_update(
                            tickets=self.shares_sent,
                            log_text=f"Билет за блок отправлен ({ans}).\nПродолжаем соло-майнинг BTC до нового блока...",
                            prog=1.0,
                            prog_col=(0.25, 0.88, 0.55, 0.95),
                        )

            try:
                p_sock.close()
            except Exception:
                pass

if __name__ == "__main__":
    LOTMinerApp().run()

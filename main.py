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

Window.clearcolor = (0.047, 0.039, 0.031, 1)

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
    def __init__(self, count=10, **kwargs):
        super().__init__(**kwargs)
        self.items = []
        for _ in range(count):
            depth = random.uniform(0.32, 1.0)
            self.items.append(self._make_item(depth, init_y=True))
        self.items.sort(key=lambda it: it["depth"])
        Clock.schedule_interval(self._step, 1.0 / 30.0)

    def _cloud_bounds(self):
        w = self.width if self.width > 10 else Window.width
        h = self.height if self.height > 10 else Window.height
        return w * 0.5, h - dp(125)

    def _make_item(self, depth, init_y=False):
        cx, spawn_y = self._cloud_bounds()
        cw = dp(42) * depth
        ch = dp(19) * depth
        spread = dp(95)
        start_x = cx + random.uniform(-spread, spread) - cw * 0.5
        return {
            "depth": depth,
            "w": cw,
            "h": ch,
            "base_x": start_x,
            "x": start_x,
            "y": random.uniform(dp(40), spawn_y) if init_y else spawn_y - random.uniform(0, dp(20)),
            "vy": dp(15 + 22 * depth),
            "phase": random.uniform(0, math.tau),
            "freq": random.uniform(1.0, 1.7),
            "amp": dp(14 + 24 * depth),
        }

    def _step(self, dt):
        self.canvas.clear()
        with self.canvas:
            for it in self.items:
                it["phase"] += it["freq"] * dt
                it["y"] -= it["vy"] * dt
                it["x"] = it["base_x"] + math.sin(it["phase"]) * it["amp"]
                tilt = math.cos(it["phase"]) * 24.0

                if it["y"] < -dp(45):
                    it.update(self._make_item(it["depth"], init_y=False))

                d = it["depth"]
                cw, ch = it["w"], it["h"]
                alpha = 0.09 + 0.36 * (d ** 1.5)

                PushMatrix()
                Translate(it["x"] + cw * 0.5, it["y"] + ch * 0.5, 0)
                Rotate(angle=tilt, axis=(0, 0, 1))

                Color(0.96, 0.56, 0.10, alpha * 0.28)
                RoundedRectangle(pos=(-cw * 0.58, -ch * 0.62), size=(cw * 1.16, ch * 1.24), radius=[dp(7) * d])

                Color(0.95, 0.55, 0.09, alpha)
                RoundedRectangle(pos=(-cw * 0.5, -ch * 0.5), size=(cw, ch), radius=[dp(4.5) * d])

                Color(0.10, 0.07, 0.03, alpha * 0.85)
                lx = cw * 0.16
                Line(points=[lx, -ch * 0.38, lx, ch * 0.38], width=max(0.8, 1.1 * d))

                Color(1.0, 0.94, 0.80, alpha * 1.15)
                r = ch * 0.28
                cx = -cw * 0.24
                Line(circle=(cx, 0, r), width=max(0.9, 1.2 * d))
                Line(points=[cx - r * 0.25, -r * 0.45, cx - r * 0.25, r * 0.45], width=max(0.9, 1.1 * d))

                PopMatrix()
class BtcCloudCoupon(Widget):
    def __init__(self, **kwargs):
        super().__init__(size_hint=(None, None), size=(dp(250), dp(112)), pos_hint={"center_x": 0.5}, **kwargs)
        self.t = 0.0
        self.lbl_b = Label(text="B", bold=True, font_size="28sp", color=(1, 1, 1, 1))
        self.lbl_title = Label(text="LOT CLOUD", bold=True, font_size="17sp", color=(1, 1, 1, 1))
        self.lbl_sub = Label(text="BTC POW GENERATOR", font_size="10sp", color=(1, 0.94, 0.82, 0.95))
        self.add_widget(self.lbl_b)
        self.add_widget(self.lbl_title)
        self.add_widget(self.lbl_sub)
        Clock.schedule_interval(self._animate, 1.0 / 30.0)

    def _animate(self, dt):
        self.t += dt
        sway_x = math.sin(self.t * 1.3) * dp(6)
        bob_y = math.cos(self.t * 1.8) * dp(4)
        tilt = math.sin(self.t * 1.3) * 2.5

        cx = self.center_x + sway_x
        cy = self.center_y + bob_y

        self.canvas.before.clear()
        with self.canvas.before:
            PushMatrix()
            Translate(cx, cy, 0)
            Rotate(angle=tilt, axis=(0, 0, 1))

            # Мягкое золотистое свечение вокруг облака
            Color(0.97, 0.58, 0.10, 0.16)
            Ellipse(pos=(-dp(118), -dp(44)), size=(dp(236), dp(88)))

            # Пышные верхние клубы облака
            Color(0.95, 0.55, 0.09, 1.0)
            Ellipse(pos=(-dp(96), -dp(24)), size=(dp(76), dp(68)))
            Ellipse(pos=(-dp(46), -dp(12)), size=(dp(92), dp(74)))
            Ellipse(pos=(dp(22), -dp(24)), size=(dp(74), dp(66)))

            # Основная база купона-облака
            RoundedRectangle(pos=(-dp(106), -dp(36)), size=(dp(212), dp(62)), radius=[dp(26)])

            # Тонкая светлая обводка облака
            Color(1.0, 0.84, 0.55, 0.55)
            Line(rounded_rectangle=(-dp(106), -dp(36), dp(212), dp(62), dp(26)), width=1.2)

            # Пунктирная линия отрыва купона справа
            Color(0.14, 0.09, 0.03, 0.65)
            Line(points=[dp(48), -dp(28), dp(48), dp(20)], width=1.3)

            # Круг монеты Биткоина слева
            Color(1, 1, 1, 0.22)
            Ellipse(pos=(-dp(86), -dp(25)), size=(dp(44), dp(44)))
            Color(1, 1, 1, 1)
            Line(circle=(-dp(64), -dp(3), dp(21)), width=1.7)
            PopMatrix()

        self.lbl_b.center = (cx - dp(64), cy - dp(3))
        self.lbl_title.center = (cx - dp(4), cy + dp(5))
        self.lbl_sub.center = (cx - dp(4), cy - dp(14))

class CardBox(BoxLayout):
    def __init__(self, bg=(0.09, 0.075, 0.058, 0.94), border=(0.35, 0.24, 0.11, 0.85), radius=14, **kwargs):
        super().__init__(**kwargs)
        self.bg_color = bg
        self.border_color = border
        self.rad = dp(radius)
        with self.canvas.before:
            self._c_bg = Color(*self.bg_color)
            self._r_bg = RoundedRectangle(pos=self.pos, size=self.size, radius=[self.rad])
            self._c_bd = Color(*self.border_color)
            self._r_bd = Line(rounded_rectangle=(self.x, self.y, self.width, self.height, self.rad), width=1.1)
        self.bind(pos=self._sync, size=self._sync)

    def set_colors(self, bg, border):
        self._c_bg.rgba = bg
        self._c_bd.rgba = border

    def _sync(self, *_):
        self._r_bg.pos = self.pos
        self._r_bg.size = self.size
        self._r_bd.rounded_rectangle = (self.x, self.y, self.width, self.height, self.rad)
class PilotButton(ButtonBehavior, CardBox):
    def __init__(self, **kwargs):
        super().__init__(
            orientation="horizontal",
            bg=(0.24, 0.16, 0.07, 0.96),
            border=(0.95, 0.56, 0.10, 0.95),
            radius=15,
            padding=[dp(16), dp(12)],
            spacing=dp(12),
            size_hint_y=None,
            height=dp(72),
            **kwargs
        )
        dot_box = Widget(size_hint=(None, None), size=(dp(14), dp(14)), pos_hint={"center_y": 0.5})
        with dot_box.canvas:
            self._dot_c = Color(0.97, 0.58, 0.10, 1)
            self._dot = Ellipse(pos=dot_box.pos, size=dot_box.size)
        dot_box.bind(pos=lambda w, _: setattr(self._dot, "pos", w.pos))
        self.add_widget(dot_box)

        txt_col = BoxLayout(orientation="vertical", spacing=dp(2))
        self.main_lbl = Label(text="ВКЛЮЧИТЬ АВТОПИЛОТ", bold=True, font_size="15sp", color=(0.98, 0.65, 0.15, 1), halign="left", valign="bottom")
        self.sub_lbl = Label(text="Отправляет 1 билет каждый раунд", font_size="11.5sp", color=(0.75, 0.72, 0.68, 1), halign="left", valign="top")
        self.main_lbl.bind(size=self.main_lbl.setter("text_size"))
        self.sub_lbl.bind(size=self.sub_lbl.setter("text_size"))
        txt_col.add_widget(self.main_lbl)
        txt_col.add_widget(self.sub_lbl)
        self.add_widget(txt_col)

        self.state_lbl = Label(text="Старт", bold=True, font_size="13.5sp", color=(0.98, 0.65, 0.15, 1), size_hint_x=None, width=dp(68), halign="right", valign="middle")
        self.state_lbl.bind(size=self.state_lbl.setter("text_size"))
        self.add_widget(self.state_lbl)

    def set_active(self, active: bool):
        if active:
            self.set_colors((0.08, 0.24, 0.16, 0.96), (0.18, 0.65, 0.40, 0.95))
            self._dot_c.rgba = (0.25, 0.88, 0.52, 1)
            self.main_lbl.text = "АВТОПИЛОТ ВКЛЮЧЕН"
            self.main_lbl.color = (0.30, 0.90, 0.55, 1)
            self.state_lbl.text = "Активен"
            self.state_lbl.color = (0.30, 0.90, 0.55, 1)
        else:
            self.set_colors((0.24, 0.16, 0.07, 0.96), (0.95, 0.56, 0.10, 0.95))
            self._dot_c.rgba = (0.97, 0.58, 0.10, 1)
            self.main_lbl.text = "ВКЛЮЧИТЬ АВТОПИЛОТ"
            self.main_lbl.color = (0.98, 0.65, 0.15, 1)
            self.state_lbl.text = "Старт"
            self.state_lbl.color = (0.98, 0.65, 0.15, 1)

class LOTMinerApp(App):
    def build(self):
        self.running = False
        self.shares_sent = 0
        self.cfg_file = os.path.join(self.user_data_dir, "lot_cfg.json")

        root = FloatLayout()
        root.add_widget(FallingCouponsBg(count=10))

        screen = BoxLayout(orientation="vertical", padding=[dp(16), dp(16), dp(16), dp(20)], spacing=dp(12))

        # Верхняя панель со скоростью и билетами
        top_bar = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(32))
        pill_t = CardBox(bg=(0.11, 0.09, 0.06, 0.92), border=(0.45, 0.30, 0.12, 0.85), radius=14, size_hint=(None, None), size=(dp(124), dp(30)), padding=[dp(10), 0])
        self.tickets_lbl = Label(text="Билетов: 0", bold=True, font_size="12sp", color=(0.98, 0.72, 0.22, 1))
        pill_t.add_widget(self.tickets_lbl)

        pill_s = CardBox(bg=(0.07, 0.22, 0.16, 0.94), border=(0.16, 0.55, 0.38, 0.85), radius=14, size_hint=(None, None), size=(dp(104), dp(30)), padding=[dp(8), 0])
        self.speed_pill = Label(text="0.0 kH/s", bold=True, font_size="12sp", color=(0.25, 0.88, 0.55, 1))
        pill_s.add_widget(self.speed_pill)

        top_bar.add_widget(pill_t)
        top_bar.add_widget(Widget())
        top_bar.add_widget(pill_s)
        screen.add_widget(top_bar)

        # Верхняя зона: Облако-купон BTC
        cloud_zone = BoxLayout(orientation="vertical", size_hint_y=0.36)
        cloud_zone.add_widget(Widget())
        cloud_zone.add_widget(BtcCloudCoupon())
        cloud_zone.add_widget(Widget())
        screen.add_widget(cloud_zone)

        # Центр экрана: Место для адреса BTC
        wallet_card = CardBox(orientation="vertical", bg=(0.085, 0.070, 0.055, 0.92), border=(0.38, 0.26, 0.12, 0.85), radius=16, padding=dp(14), spacing=dp(8), size_hint_y=None, height=dp(96))
        addr_cap = Label(text="Ваш Биткоин-адрес (кубышка LOT):", font_size="13sp", color=(0.86, 0.82, 0.75, 1), size_hint_y=None, height=dp(20), halign="left", valign="middle")
        addr_cap.bind(size=addr_cap.setter("text_size"))
        wallet_card.add_widget(addr_cap)

        self.addr_input = TextInput(
            text=self.load_wallet(),
            hint_text="Вставьте BTC-адрес (1... или bc1...)",
            multiline=False,
            font_size="14sp",
            background_normal="",
            background_active="",
            background_disabled_normal="",
            background_color=(0.045, 0.040, 0.035, 0.96),
            foreground_color=(0.96, 0.94, 0.90, 1),
            disabled_foreground_color=(0.85, 0.80, 0.72, 1),
            hint_text_color=(0.48, 0.45, 0.40, 1),
            cursor_color=(0.97, 0.58, 0.10, 1),
            padding=[dp(12), dp(12)],
            size_hint_y=None,
            height=dp(44),
        )
        wallet_card.add_widget(self.addr_input)
        screen.add_widget(wallet_card)

        # Чуть ниже центра: Кнопка запуска
        self.pilot_btn = PilotButton()
        self.pilot_btn.bind(on_press=self.toggle_mining)
        screen.add_widget(self.pilot_btn)

        # Нижняя зона: Лог статуса
        log_box = CardBox(bg=(0.045, 0.040, 0.035, 0.92), border=(0.24, 0.18, 0.10, 0.75), radius=12, padding=dp(12), size_hint_y=0.22)
        self.log_lbl = Label(
            text=f"[{time.strftime('%H:%M:%S')}] Готов к работе. Узел LOT: {SERVER_URL}",
            font_size="12.5sp",
            color=(0.86, 0.84, 0.80, 1),
            halign="left",
            valign="top",
        )
        self.log_lbl.bind(size=self.log_lbl.setter("text_size"))
        log_box.add_widget(self.log_lbl)
        screen.add_widget(log_box)

        root.add_widget(screen)
        return root
    def on_stop(self):
        self.running = False
        set_android_wakelock(False)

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

    def ui_update(self, speed_text=None, log_text=None, tickets=None):
        def _upd(_dt):
            if speed_text is not None:
                self.speed_pill.text = speed_text
            if log_text is not None:
                self.log_lbl.text = f"[{time.strftime('%H:%M:%S')}] {log_text}"
            if tickets is not None:
                self.tickets_lbl.text = f"Билетов: {tickets}"
        Clock.schedule_once(_upd, 0)

    def toggle_mining(self, _instance):
        if not self.running:
            addr = self.addr_input.text.strip()
            if not (addr.startswith("1") or addr.startswith("3") or addr.startswith("bc1")) or len(addr) < 26:
                self.ui_update(log_text="Ошибка: введите корректный BTC-адрес!")
                return
            self.save_wallet(addr)
            self.running = True
            self.addr_input.disabled = True
            self.pilot_btn.set_active(True)
            set_android_wakelock(True)
            threading.Thread(target=self.miner_loop, args=(addr,), daemon=True).start()
        else:
            self.running = False
            self.addr_input.disabled = False
            self.pilot_btn.set_active(False)
            set_android_wakelock(False)
            self.ui_update(speed_text="0.0 kH/s", log_text="Автопилот остановлен пользователем.")

    def connect_pool(self):
        for host, port in POOLS:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(8)
                s.connect((host, port))
                s.settimeout(None)
                return s, host
            except Exception:
                continue
        return None, ""

    def send_share(self, wallet, header_hex):
        try:
            payload = json.dumps({"btc_address": wallet, "header_hex": header_hex}).encode("utf-8")
            req = urllib.request.Request(
                SERVER_URL + "/submit_share",
                data=payload,
                headers={"Content-Type": "application/json"},
            )
            resp = urllib.request.urlopen(req, timeout=6).read().decode("utf-8")
            return True, json.loads(resp).get("message", "Билет принят узлом LOT")
        except urllib.error.HTTPError as e:
            try:
                return False, json.loads(e.read().decode("utf-8")).get("message", f"HTTP {e.code}")
            except Exception:
                return False, f"HTTP {e.code}"
        except Exception as e:
            return False, f"Узел LOT недоступен ({e})"

    def miner_loop(self, wallet):
        while self.running:
            p_sock, host = self.connect_pool()
            if not p_sock:
                self.ui_update(speed_text="Нет сети", log_text="Пул BTC недоступен, повтор через 20 сек...")
                for _ in range(20):
                    if not self.running:
                        return
                    time.sleep(1)
                continue

            self.ui_update(log_text=f"Подключено к {host}. Подбор PoW-билета...")
            try:
                p_sock.sendall(b'{"id":1,"method":"mining.subscribe","params":["LOT_Android_APK/1.0"]}\n')
                p_sock.sendall(f'{{"id":2,"method":"mining.authorize","params":["{wallet}","x"]}}\n'.encode())
            except Exception:
                continue

            buf, en1, en2_size, found = "", "", 4, False
            t0, hashes = time.time(), 0

            while self.running and not found:
                try:
                    raw = p_sock.recv(4096).decode("utf-8", errors="ignore")
                    if not raw:
                        break
                    buf += raw
                    while "\n" in buf and self.running and not found:
                        line, buf = buf.split("\n", 1)
                        if not line.strip():
                            continue
                        msg = json.loads(line)
                        if msg.get("id") == 1 and msg.get("result"):
                            en1, en2_size = msg["result"][1], msg["result"][2]
                        elif msg.get("method") == "mining.notify":
                            job_id, prevhash, cb1, cb2, branches, ver, nbits, ntime, _ = msg["params"]
                            en2 = f"{random.randint(0, 0xffffffff):08x}"[:en2_size * 2].ljust(en2_size * 2, "0")
                            merkle = dsha(bytes.fromhex(cb1 + en1 + en2 + cb2))
                            for b in branches:
                                merkle = dsha(merkle + bytes.fromhex(b))
                            prefix = (
                                bytes.fromhex(ver)[::-1]
                                + bytes.fromhex(prevhash)[::-1]
                                + merkle
                                + bytes.fromhex(ntime)[::-1]
                                + bytes.fromhex(nbits)[::-1]
                            )
                            for nonce in range(4_000_000):
                                if not self.running:
                                    break
                                hashes += 1
                                header = prefix + struct.pack("<I", nonce)
                                h = dsha(header)[::-1]
                                if hashes % 50000 == 0:
                                    kh = (hashes / max(0.1, time.time() - t0)) / 1000.0
                                    self.ui_update(speed_text=f"{kh:.1f} kH/s")
                                if h[0] == 0 and h[1] == 0 and h[2] < 16:
                                    kh = (hashes / max(0.1, time.time() - t0)) / 1000.0
                                    if h[:8] == b"\x00" * 8:
                                        try:
                                            sub_msg = f'{{"id":4,"method":"mining.submit","params":["{wallet}","{job_id}","{en2}","{ntime}","{nonce:08x}"]}}\n'
                                            p_sock.sendall(sub_msg.encode())
                                        except Exception:
                                            pass
                                    ok, ans = self.send_share(wallet, header.hex())
                                    if ok:
                                        self.shares_sent += 1
                                    self.ui_update(
                                        speed_text=f"{kh:.1f} kH/s",
                                        log_text=f"Билет PoW найден!\nОтвет LOT: {ans}\nОтдых 9 мин (эко-режим).",
                                        tickets=self.shares_sent,
                                    )
                                    found = True
                                    break
                except Exception:
                    break

            try:
                p_sock.close()
            except Exception:
                pass

            if found and self.running:
                for left in range(540, 0, -1):
                    if not self.running:
                        return
                    if left % 30 == 0:
                        self.ui_update(log_text=f"Отдых (осталось {left // 60} мин {left % 60} сек)...")
                    time.sleep(1)

if __name__ == "__main__":
    LOTMinerApp().run()

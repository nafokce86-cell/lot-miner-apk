import hashlib
import json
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
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput

Window.clearcolor = (0.043, 0.035, 0.027, 1)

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


class LOTMinerApp(App):
    def build(self):
        self.running = False
        self.cfg_file = os.path.join(self.user_data_dir, "lot_cfg.json")

        root = BoxLayout(orientation="vertical", padding=24, spacing=16)

        title = Label(
            text="[b][color=#F7931A]₿ LOT MINER[/color][/b]\n[size=14sp][color=#FCD34D]Честный соло-майнинг PoW SHA-256[/color][/size]",
            markup=True,
            font_size="26sp",
            halign="center",
            size_hint_y=None,
            height=90,
        )
        root.add_widget(title)

        hint = Label(
            text="Вставьте ваш готовый BTC-адрес (1..., 3... или bc1...):",
            color=(0.84, 0.78, 0.70, 1),
            font_size="14sp",
            size_hint_y=None,
            height=30,
        )
        root.add_widget(hint)

        self.addr_input = TextInput(
            text=self.load_wallet(),
            hint_text="Например: 1JXTjnBHg7Zt7ouXCTr1NYbfQJVagJqG27",
            multiline=False,
            font_size="15sp",
            background_color=(0.10, 0.08, 0.06, 1),
            foreground_color=(1, 1, 1, 1),
            cursor_color=(0.97, 0.58, 0.10, 1),
            padding=[14, 14],
            size_hint_y=None,
            height=54,
        )
        root.add_widget(self.addr_input)

        self.btn = Button(
            text="▶ ЗАПУСТИТЬ АВТО-МАЙНИНГ",
            font_size="17sp",
            bold=True,
            background_normal="",
            background_color=(0.97, 0.58, 0.10, 1),
            color=(1, 1, 1, 1),
            size_hint_y=None,
            height=60,
        )
        self.btn.bind(on_press=self.toggle_mining)
        root.add_widget(self.btn)

        self.speed_lbl = Label(
            text="Скорость: 0.0 kH/s | Статус: Ожидание",
            color=(0.98, 0.75, 0.14, 1),
            font_size="15sp",
            size_hint_y=None,
            height=36,
        )
        root.add_widget(self.speed_lbl)

        self.log_lbl = Label(
            text="Приложение само удерживает процессор активным и засыпает на 9 минут после каждой пойманной шары.",
            color=(0.29, 0.87, 0.50, 1),
            font_size="14sp",
            halign="center",
            valign="top",
        )
        self.log_lbl.bind(size=self.log_lbl.setter("text_size"))
        root.add_widget(self.log_lbl)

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

    def ui_update(self, speed_text=None, log_text=None):
        def _upd(_dt):
            if speed_text is not None:
                self.speed_lbl.text = speed_text
            if log_text is not None:
                self.log_lbl.text = log_text
        Clock.schedule_once(_upd, 0)

    def toggle_mining(self, _instance):
        if not self.running:
            addr = self.addr_input.text.strip()
            if not (addr.startswith("1") or addr.startswith("3") or addr.startswith("bc1")) or len(addr) < 26:
                self.ui_update(log_text="❌ Ошибка: введите корректный BTC-адрес!")
                return
            self.save_wallet(addr)
            self.running = True
            self.addr_input.disabled = True
            self.btn.text = "⏹ ОСТАНОВИТЬ МАЙНИНГ"
            self.btn.background_color = (0.80, 0.20, 0.20, 1)
            set_android_wakelock(True)
            threading.Thread(target=self.miner_loop, args=(addr,), daemon=True).start()
        else:
            self.running = False
            self.addr_input.disabled = False
            self.btn.text = "▶ ЗАПУСТИТЬ АВТО-МАЙНИНГ"
            self.btn.background_color = (0.97, 0.58, 0.10, 1)
            set_android_wakelock(False)
            self.ui_update(
                speed_text="Скорость: 0.0 kH/s | Статус: Остановлен",
                log_text="Майнинг остановлен."
            )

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
            payload = json.dumps({
                "btc_address": wallet,
                "header_hex": header_hex
            }).encode("utf-8")
            req = urllib.request.Request(
                SERVER_URL + "/submit_share",
                data=payload,
                headers={"Content-Type": "application/json"},
            )
            resp = urllib.request.urlopen(req, timeout=6).read().decode("utf-8")
            return json.loads(resp).get("message", "Принято")
        except urllib.error.HTTPError as e:
            try:
                return json.loads(e.read().decode("utf-8")).get("message", f"HTTP {e.code}")
            except Exception:
                return f"HTTP {e.code}"
        except Exception as e:
            return f"Нет связи с узлом LOT ({e})"

    def miner_loop(self, wallet):
        while self.running:
            p_sock, host = self.connect_pool()
            if not p_sock:
                self.ui_update(
                    speed_text="Скорость: 0.0 kH/s | Нет сети",
                    log_text="Пул BTC недоступен, повтор через 20 сек..."
                )
                for _ in range(20):
                    if not self.running:
                        return
                    time.sleep(1)
                continue

            self.ui_update(
                speed_text=f"Пул: {host} | Поиск шары...",
                log_text="Подключено к соло-пулу BTC. Подбираем крипто-заголовок..."
            )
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
                                    self.ui_update(speed_text=f"Скорость: {kh:.1f} kH/s | Поиск PoW...")
                                if h[0] == 0 and h[1] == 0 and h[2] < 16:
                                    kh = (hashes / max(0.1, time.time() - t0)) / 1000.0
                                    if h[:8] == b"\x00" * 8:
                                        try:
                                            sub_msg = f'{{"id":4,"method":"mining.submit","params":["{wallet}","{job_id}","{en2}","{ntime}","{nonce:08x}"]}}\n'
                                            p_sock.sendall(sub_msg.encode())
                                        except Exception:
                                            pass
                                    ans = self.send_share(wallet, header.hex())
                                    self.ui_update(
                                        speed_text=f"Скорость: {kh:.1f} kH/s | Эко-сон 9 мин",
                                        log_text=f"✅ Шара BTC найдена!\nОтвет сети LOT: {ans}\n\nСмартфон заснул на 9 минут."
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
                for _ in range(540):
                    if not self.running:
                        return
                    time.sleep(1)


if __name__ == "__main__":
    LOTMinerApp().run()

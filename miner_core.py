import ctypes
import hashlib
import json
import os
import random
import socket
import struct
import threading
import time
from lot_p2p import MobileP2PNode, start_mobile_p2p_server

POOLS = [
    ("public-pool.io", 3333),
    ("pool.nerdminers.org", 3333),
    ("stratum.sololuck.io", 3335),
    ("solo.ckpool.org", 3333),
]

DIFF1_TARGET = 0x00000000FFFF0000000000000000000000000000000000000000000000000000
dsha = lambda b: hashlib.sha256(hashlib.sha256(b).digest()).digest()

SHA256_IV = (
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
    0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
)

SHA256_K_PY = (
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
)

def _rotr32(x, n):
    return ((x >> n) | (x << (32 - n))) & 0xFFFFFFFF

def compute_midstate64(block64: bytes):
    w = list(struct.unpack(">16I", block64))
    for i in range(16, 64):
        s0 = _rotr32(w[i - 15], 7) ^ _rotr32(w[i - 15], 18) ^ (w[i - 15] >> 3)
        s1 = _rotr32(w[i - 2], 17) ^ _rotr32(w[i - 2], 19) ^ (w[i - 2] >> 10)
        w.append((w[i - 16] + s0 + w[i - 7] + s1) & 0xFFFFFFFF)
    a, b, c, d, e, f, g, h = SHA256_IV
    for i in range(64):
        S1 = _rotr32(e, 6) ^ _rotr32(e, 11) ^ _rotr32(e, 25)
        ch = (e & f) ^ ((~e) & g)
        t1 = (h + S1 + ch + SHA256_K_PY[i] + w[i]) & 0xFFFFFFFF
        S0 = _rotr32(a, 2) ^ _rotr32(a, 13) ^ _rotr32(a, 22)
        maj = (a & b) ^ (a & c) ^ (b & c)
        t2 = (S0 + maj) & 0xFFFFFFFF
        h, g, f, e = g, f, e, (d + t1) & 0xFFFFFFFF
        d, c, b, a = c, b, a, (t1 + t2) & 0xFFFFFFFF
    return tuple((SHA256_IV[idx] + val) & 0xFFFFFFFF for idx, val in enumerate((a, b, c, d, e, f, g, h)))

def get_android_data_dir() -> str:
    try:
        from jnius import autoclass
        try:
            PythonService = autoclass("org.kivy.android.PythonService")
            if PythonService.mService:
                path = PythonService.mService.getFilesDir().getAbsolutePath()
                os.makedirs(path, exist_ok=True)
                return path
        except Exception:
            pass
        PythonActivity = autoclass("org.kivy.android.PythonActivity")
        if PythonActivity.mActivity:
            path = PythonActivity.mActivity.getFilesDir().getAbsolutePath()
            os.makedirs(path, exist_ok=True)
            return path
    except Exception:
        pass
    base = os.path.abspath(".")
    os.makedirs(base, exist_ok=True)
    return base

def get_battery_telemetry():
    try:
        from jnius import autoclass
        ctx = None
        try:
            PythonService = autoclass("org.kivy.android.PythonService")
            if PythonService.mService:
                ctx = PythonService.mService.getApplicationContext()
        except Exception:
            pass
        if ctx is None:
            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            if PythonActivity.mActivity:
                ctx = PythonActivity.mActivity.getApplicationContext()
        if ctx is None:
            return 0.0, 100, True
        Intent = autoclass("android.content.Intent")
        IntentFilter = autoclass("android.content.IntentFilter")
        BatteryManager = autoclass("android.os.BatteryManager")
        ifilter = IntentFilter(Intent.ACTION_BATTERY_CHANGED)
        b_intent = ctx.registerReceiver(None, ifilter)
        if b_intent is None:
            return 0.0, 100, True
        temp_raw = b_intent.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, 0)
        level = b_intent.getIntExtra(BatteryManager.EXTRA_LEVEL, 100)
        scale = b_intent.getIntExtra(BatteryManager.EXTRA_SCALE, 100)
        plugged = b_intent.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0)
        temp_c = round(temp_raw / 10.0, 1) if temp_raw > 0 else 0.0
        pct = int((level * 100) / max(1, scale))
        return temp_c, pct, bool(plugged > 0)
    except Exception:
        return 0.0, 100, True

def _get_native_lib_dir():
    try:
        from jnius import autoclass
        try:
            PythonService = autoclass("org.kivy.android.PythonService")
            if PythonService.mService:
                return PythonService.mService.getApplicationInfo().nativeLibraryDir
        except Exception:
            pass
        PythonActivity = autoclass("org.kivy.android.PythonActivity")
        if PythonActivity.mActivity:
            return PythonActivity.mActivity.getApplicationInfo().nativeLibraryDir
    except Exception:
        pass
    return None

def load_c_miner():
    try:
        lib_dir = _get_native_lib_dir()
        if not lib_dir:
            return None
        so_path = os.path.join(lib_dir, "libfast_miner.so")
        lib = ctypes.CDLL(so_path)
        lib.mine_batch.argtypes = [
            ctypes.c_char_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        lib.mine_batch.restype = ctypes.c_uint32
        return lib
    except Exception:
        return None

def load_gpu_miner():
    try:
        lib_dir = _get_native_lib_dir()
        if not lib_dir:
            return None, "NO_LIBDIR"
        so_path = os.path.join(lib_dir, "libvulkan_miner.so")
        if not os.path.exists(so_path):
            return None, "NO_SO"

        data_dir = get_android_data_dir()
        candidates = [
            "sha256.spv",
            os.path.join(os.getcwd(), "sha256.spv"),
            os.path.join(data_dir, "sha256.spv"),
            os.path.join(data_dir, "app", "sha256.spv"),
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "sha256.spv"),
        ]
        spv_path = next((p for p in candidates if os.path.exists(p)), None)
        if not spv_path:
            return None, "NO_SPV"

        with open(spv_path, "rb") as f:
            spv_bytes = f.read()
        if not spv_bytes:
            return None, "EMPTY_SPV"

        lib = ctypes.CDLL(so_path)
        lib.gpu_prepare.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
        lib.gpu_prepare.restype = ctypes.c_int
        lib.gpu_mine_batch.argtypes = [
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        lib.gpu_mine_batch.restype = ctypes.c_uint32
        if lib.gpu_prepare(spv_bytes, len(spv_bytes)) == 1:
            return lib, "READY"
        return None, "VK_INIT_FAIL"
    except Exception as e:
        return None, f"ERR:{str(e)[:12]}"

def swap32_hex(h: str) -> bytes:
    b = bytes.fromhex(h)
    return b"".join(b[i:i + 4][::-1] for i in range(0, len(b), 4))

def nbits_to_target(nbits_hex: str) -> int:
    b = bytes.fromhex(nbits_hex)
    return int.from_bytes(b[1:], "big") * (1 << (8 * (b[0] - 3)))

def diff_to_target(diff: float) -> int:
    if diff <= 0:
        return DIFF1_TARGET
    return int(DIFF1_TARGET / diff)

def target_to_w7_thresh(target_int: int) -> int:
    w7 = target_int >> 224
    if w7 > 0xFFFFFFFF:
        return 0xFFFFFFFF
    return max(0, int(w7))

def format_diff(val: float) -> str:
    if val <= 0:
        return "0"
    for suffix, div in (("T", 1e12), ("G", 1e9), ("M", 1e6), ("K", 1e3)):
        if val >= div:
            return f"{val / div:.2f}{suffix}"
    return f"{val:.1f}"

class MinerEngine:
    def __init__(self, data_dir=None, client_tag="NerdMinerV2"):
        self.data_dir = data_dir or get_android_data_dir()
        os.makedirs(self.data_dir, exist_ok=True)
        self.client_tag = "NerdMinerV2"
        self.cfg_file = os.path.join(self.data_dir, "lot_cfg.json")
        self.stats_file = os.path.join(self.data_dir, "lot_miner_stats.json")
        self.cmd_file = os.path.join(self.data_dir, "lot_miner_cmd.json")
        self.running = False
        self.wallet = ""
        self.worker_name = ""
        self.active_cores = 4
        self.effective_cores = 4
        self.thermal_mode = "ECO"
        self.bat_temp = 0.0
        self.bat_pct = 100
        self.bat_plugged = True
        self.thermal_state = "OK"
        self.gpu_active = False
        self.gpu_throttle_ms = 0.008
        self.tickets_sent = 0
        self.shares_found = 0
        self.pool_shares_sent = 0
        self.btc_blocks_found = 0
        self.best_difficulty = 0.0
        self.total_hashes = 0
        self.current_khs = 0.0
        self.active_pool = "OFFLINE"
        self.log_text = "Контроллер в режиме ожидания. Подайте питание."
        self.prog = 0.0
        self.ticket_ready = False
        self.hash_lock = threading.Lock()
        self.sock_lock = threading.Lock()
        self.current_job = None
        self.job_version = 0
        self.pool_difficulty = 1.0
        self.pool_target = diff_to_target(1.0)
        self.en1 = ""
        self.en2_size = 4
        self.pool_sock = None
        self.last_ticket_prevhash = ""
        self.c_miner = load_c_miner()
        self.gpu_miner, self.gpu_status = load_gpu_miner()
        self._load_saved_state()
        self.p2p = MobileP2PNode(data_dir=self.data_dir)
        start_mobile_p2p_server(self.p2p, port=8545)

    def _load_saved_state(self):
        try:
            if os.path.exists(self.stats_file):
                with open(self.stats_file, "r", encoding="utf-8") as f:
                    st = json.load(f)
                self.tickets_sent = int(st.get("tickets_sent", 0))
                self.shares_found = int(st.get("shares_found", 0))
                self.pool_shares_sent = int(st.get("pool_shares_sent", 0))
                self.btc_blocks_found = int(st.get("btc_blocks_found", 0))
                self.best_difficulty = float(st.get("best_difficulty", 0.0))
                self.last_ticket_prevhash = st.get("last_ticket_prevhash", "")
        except Exception:
            pass

    def update_thermal_guard(self):
        temp_c, pct, plugged = get_battery_telemetry()
        self.bat_temp = temp_c
        self.bat_pct = pct
        self.bat_plugged = plugged
        mode = self.thermal_mode
        target = self.active_cores
        state = "OK"

        if self.gpu_miner is None:
            self.gpu_active = False
        elif mode == "FARM":
            if temp_c >= 42.0 or (not self.gpu_active and temp_c > 38.5):
                self.gpu_active = False
            else:
                self.gpu_active = True
                self.gpu_throttle_ms = 0.016 if temp_c >= 40.0 else 0.008
        else:
            power_ok = plugged or (pct > 45)
            if (not power_ok) or temp_c >= 38.5 or (not self.gpu_active and temp_c > 35.0):
                self.gpu_active = False
            else:
                self.gpu_active = True
                self.gpu_throttle_ms = 0.018 if temp_c >= 36.5 else 0.010

        if mode == "FARM":
            if temp_c >= 51.0 or (self.thermal_state == "PAUSE" and temp_c > 43.0):
                target = 0
                state = "PAUSE"
            elif temp_c >= 48.0 or (self.thermal_state == "THROTTLE" and temp_c > 45.0):
                target = 1
                state = "THROTTLE"
        else:
            low_bat_pause = (not plugged) and (pct <= 10 or (self.thermal_state == "PAUSE" and pct < 15))
            low_bat_throt = (not plugged) and (pct <= 20 or (self.thermal_state == "THROTTLE" and pct < 25))
            hot_pause = temp_c >= 45.0 or (self.thermal_state == "PAUSE" and temp_c > 37.0)
            hot_throt = temp_c >= 41.0 or (self.thermal_state == "THROTTLE" and temp_c > 38.0)
            if hot_pause or low_bat_pause:
                target = 0
                state = "PAUSE"
            elif hot_throt or low_bat_throt:
                target = 1
                state = "THROTTLE"

        self.effective_cores = target
        self.thermal_state = state

    def set_thermal_mode(self, mode: str):
        self.thermal_mode = "FARM" if str(mode).upper() == "FARM" else "ECO"
        self.update_thermal_guard()
        self.save_stats()

    def save_stats(self):
        try:
            with self.p2p.lock:
                peers_list = sorted(list(self.p2p.active_peers))
                peers_cnt = len(peers_list)
                lot_h = self.p2p.lot_height
                pot_cnt = len(self.p2p.current_pot)
                in_pot = self.wallet in self.p2p.current_pot
                acc = self.p2p.accounts.get(self.wallet)
                won_lot = round(int(acc.get("balance", "0")) / (10**18), 4) if acc else 0
                luck = float(acc.get("luck_multiplier", 1.0)) if acc else 1.0
                cd_until = int(acc.get("cooldown_until_btc", 0)) if acc else 0
                btc_h = int(self.p2p.last_btc_height)
                recent_tk = list(self.p2p.recent_tickets[:8])
            eng_tag = "CPU+GPU" if self.gpu_active else f"CPU ({self.gpu_status})"
            with self.hash_lock:
                data = {
                    "running": self.running,
                    "wallet": self.wallet,
                    "active_pool": self.active_pool,
                    "active_cores": self.active_cores,
                    "effective_cores": self.effective_cores,
                    "thermal_mode": self.thermal_mode,
                    "thermal_state": self.thermal_state,
                    "gpu_active": self.gpu_active,
                    "gpu_status": self.gpu_status,
                    "bat_temp": self.bat_temp,
                    "bat_pct": self.bat_pct,
                    "bat_plugged": self.bat_plugged,
                    "khs": self.current_khs,
                    "tickets_sent": self.tickets_sent,
                    "shares_found": self.shares_found,
                    "pool_shares_sent": self.pool_shares_sent,
                    "pool_diff": self.pool_difficulty,
                    "best_difficulty": self.best_difficulty,
                    "best_diff_fmt": format_diff(self.best_difficulty),
                    "btc_blocks_found": self.btc_blocks_found,
                    "won_lot": won_lot,
                    "luck": luck,
                    "in_pot": in_pot,
                    "pot_cnt": pot_cnt,
                    "cd_left": max(0, cd_until - btc_h),
                    "peers_cnt": peers_cnt,
                    "active_peers": peers_list[:15],
                    "recent_tickets": recent_tk,
                    "lot_height": lot_h,
                    "log_text": self.log_text,
                    "prog": self.prog,
                    "ticket_ready": self.ticket_ready,
                    "last_ticket_prevhash": self.last_ticket_prevhash,
                    "engine": eng_tag,
                    "ts": time.time(),
                }
            tmp = self.stats_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, self.stats_file)
        except Exception:
            pass

    def start_mining(self, wallet, cores=4, thermal_mode="ECO"):
        if self.running:
            return
        self.wallet = wallet.strip()
        self.worker_name = self.wallet if "." in self.wallet else f"{self.wallet}.android"
        self.active_cores = cores
        self.thermal_mode = "FARM" if str(thermal_mode).upper() == "FARM" else "ECO"
        self.update_thermal_guard()
        self.running = True
        self.active_pool = "ПОИСК ШЛЮЗА..."
        gpu_lbl = " + GPU" if self.gpu_miner else ""
        self.log_text = f"Питание подано ({cores} яд.{gpu_lbl} | {self.thermal_mode})..."
        self.save_stats()
        threading.Thread(target=self.pool_reader_loop, daemon=True).start()
        for tid in range(self.active_cores):
            threading.Thread(target=self.hash_worker_loop, args=(tid,), daemon=True).start()
        if self.gpu_miner:
            threading.Thread(target=self.gpu_worker_loop, daemon=True).start()

    def stop_mining(self):
        self.running = False
        self.gpu_active = False
        self.current_khs = 0.0
        self.prog = 0.0
        self.ticket_ready = False
        self.thermal_state = "OK"
        self.active_pool = "OFFLINE"
        self.log_text = "Питание отключено. Чип остановлен."
        with self.sock_lock:
            if self.pool_sock:
                try:
                    self.pool_sock.close()
                except Exception:
                    pass
                self.pool_sock = None
        self.save_stats()

    def connect_pool(self):
        for host, port in POOLS:
            if not self.running:
                return None, ""
            try:
                self.active_pool = f"ПРОБА: {host}:{port}"
                self.save_stats()
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(6)
                s.connect((host, port))
                s.settimeout(0.25)
                return s, f"{host}:{port}"
            except Exception:
                continue
        return None, ""

    def _send_pool_json(self, payload: dict):
        with self.sock_lock:
            if not self.pool_sock:
                return False
            try:
                raw = (json.dumps(payload) + "\n").encode("utf-8")
                self.pool_sock.sendall(raw)
                return True
            except Exception:
                return False

    def pool_reader_loop(self):
        t0 = time.time()
        last_hashes = 0
        while self.running:
            p_sock, pool_endpoint = self.connect_pool()
            if not p_sock:
                self.current_khs = 0.0
                self.active_pool = "НЕТ СВЯЗИ"
                self.log_text = "Все соло-пулы недоступны, повтор через 10 сек..."
                self.save_stats()
                for _ in range(10):
                    if not self.running:
                        return
                    time.sleep(1)
                continue

            with self.sock_lock:
                self.pool_sock = p_sock
            self.active_pool = pool_endpoint
            self.pool_difficulty = 1.0
            self.pool_target = diff_to_target(1.0)
            eng = "CPU+GPU" if self.gpu_active else f"CPU ({self.gpu_status})"
            self.log_text = f"Подключен: {pool_endpoint} | {eng}"
            self.prog = 0.05
            self.save_stats()

            if not self._send_pool_json({"id": 1, "method": "mining.subscribe", "params": [self.client_tag]}):
                continue
            self._send_pool_json({"id": 3, "method": "mining.suggest_difficulty", "params": [0.001]})
            if not self._send_pool_json({"id": 2, "method": "mining.authorize", "params": [self.worker_name, "x"]}):
                continue

            buf = ""
            last_net_activity = time.time()
            while self.running:
                now = time.time()
                if now - last_net_activity > 180.0:
                    self.log_text = f"Таймаут {pool_endpoint}, смена пула..."
                    break

                if now - t0 >= 1.5:
                    self.update_thermal_guard()
                    with self.hash_lock:
                        cur_h = self.total_hashes
                    raw_kh = ((cur_h - last_hashes) / (now - t0)) / 1000.0
                    last_hashes = cur_h
                    t0 = now
                    if self.current_khs <= 0.0 or raw_kh <= 0.0:
                        self.current_khs = raw_kh
                    else:
                        self.current_khs = self.current_khs * 0.72 + raw_kh * 0.28
                    job = self.current_job
                    self.ticket_ready = bool(job and job[1] == self.last_ticket_prevhash)
                    self.prog = 1.0 if self.ticket_ready else min(0.95, (cur_h % 2_000_000) / 2_000_000.0)
                    if self.thermal_state == "PAUSE":
                        self.log_text = f"ПАУЗА ЗАЩИТЫ ({self.bat_temp}°C | {self.bat_pct}%) — охлаждение..."
                    elif self.thermal_state == "THROTTLE":
                        self.log_text = f"ЗАЩИТА {self.thermal_mode}: 1 ядро CPU ({self.bat_temp}°C | {self.bat_pct}%)"
                    self.save_stats()

                try:
                    raw = p_sock.recv(4096).decode("utf-8", errors="ignore")
                    if not raw:
                        break
                    last_net_activity = time.time()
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

                    method = msg.get("method")
                    if msg.get("id") == 1 and msg.get("result"):
                        self.en1 = msg["result"][1]
                        self.en2_size = int(msg["result"][2])
                    elif method == "mining.set_difficulty":
                        params = msg.get("params", [])
                        if params:
                            new_diff = float(params[0])
                            if new_diff > 0:
                                self.pool_difficulty = new_diff
                                self.pool_target = diff_to_target(new_diff)
                                if self.thermal_state == "OK":
                                    self.log_text = f"{pool_endpoint} | сложность: {format_diff(new_diff)}"
                    elif method == "mining.notify":
                        self.current_job = msg["params"]
                        self.job_version += 1
                        if self.current_job[1] != self.last_ticket_prevhash and self.thermal_state == "OK":
                            self.log_text = f"[{pool_endpoint}] Новый блок BTC! Поиск..."
                            self.prog = 0.08
                            self.save_stats()
                    elif msg.get("id") == 4:
                        if msg.get("result") is True:
                            with self.hash_lock:
                                self.pool_shares_sent += 1
                                total_ok = self.pool_shares_sent
                            if self.thermal_state == "OK":
                                self.log_text = f"[{pool_endpoint}] Шара принята! (всего: {total_ok})"
                            self.save_stats()
                        else:
                            err = msg.get("error")
                            if self.thermal_state == "OK":
                                self.log_text = f"[{pool_endpoint}] Отказ пула: {err}"

            with self.sock_lock:
                if self.pool_sock:
                    try:
                        self.pool_sock.close()
                    except Exception:
                        pass
                    self.pool_sock = None
            if self.running:
                self.active_pool = "ПЕРЕКЛЮЧЕНИЕ..."
                self.save_stats()
                time.sleep(1.5)

    def _on_share_found(self, prevhash, header, win_nonce, btc_target, job_id, en2, ntime):
        h = dsha(header)[::-1]
        h_int = int.from_bytes(h, "big")
        share_diff = (DIFF1_TARGET / h_int) if h_int > 0 else 0.0
        is_btc_block = h_int <= btc_target
        is_pool_share = h_int <= self.pool_target
        send_ticket = False
        is_new_record = False

        with self.hash_lock:
            self.shares_found += 1
            if share_diff > self.best_difficulty:
                self.best_difficulty = share_diff
                is_new_record = True
            if is_btc_block:
                self.btc_blocks_found += 1
                self.log_text = f"БЛОК BITCOIN ДОБЫТ на {self.active_pool}!"
            elif is_new_record:
                self.log_text = f"НОВЫЙ РЕКОРД СЛОЖНОСТИ: {format_diff(share_diff)}"
            if prevhash != self.last_ticket_prevhash:
                self.last_ticket_prevhash = prevhash
                send_ticket = True

        if is_pool_share or is_btc_block:
            n_hex = f"{win_nonce:08x}"
            self._send_pool_json({
                "id": 4,
                "method": "mining.submit",
                "params": [self.worker_name, job_id, en2, ntime, n_hex]
            })
            self.save_stats()

        if send_ticket:
            ok, ans = self.p2p.submit_share(self.wallet, header.hex(), broadcast=True)
            with self.hash_lock:
                if ok:
                    self.tickets_sent += 1
                if not is_btc_block and not is_new_record:
                    self.log_text = f"Чип подписал билет ({ans})"
                self.prog = 1.0
                self.ticket_ready = True
            self.save_stats()

    def _build_work_prefix(self, job, tid, is_gpu=False):
        job_id, prevhash, cb1, cb2, branches, ver, nbits, ntime, _ = job
        btc_target = nbits_to_target(nbits)
        en2_len = max(1, self.en2_size)
        en2_bytes = os.urandom(en2_len)
        en2_hex = en2_bytes.hex()
        merkle = dsha(bytes.fromhex(cb1 + self.en1 + en2_hex + cb2))
        for b in branches:
            merkle = dsha(merkle + bytes.fromhex(b))
        prefix = (
            bytes.fromhex(ver)[::-1]
            + swap32_hex(prevhash)
            + merkle
            + bytes.fromhex(ntime)[::-1]
            + bytes.fromhex(nbits)[::-1]
        )
        if is_gpu:
            return prefix, btc_target, job_id, prevhash, en2_hex, ntime, 0, 0xFFFFFFFF
        total_cores = max(1, self.active_cores)
        slice_size = 0xFFFFFFFF // total_cores
        start_nonce = tid * slice_size
        end_nonce = 0xFFFFFFFF if tid == total_cores - 1 else (tid + 1) * slice_size - 1
        return prefix, btc_target, job_id, prevhash, en2_hex, ntime, start_nonce, end_nonce

    def hash_worker_loop(self, tid):
        local_ver = -1
        prefix = b""
        btc_target = 0
        job_id = prevhash = en2 = ntime = ""
        nonce = start_nonce = end_nonce = 0
        found_c = ctypes.c_uint32(0)

        while self.running:
            if tid >= self.effective_cores:
                time.sleep(0.5)
                continue
            job = self.current_job
            if not job or not self.en1:
                time.sleep(0.05)
                continue

            if self.job_version != local_ver or nonce >= end_nonce:
                local_ver = self.job_version
                prefix, btc_target, job_id, prevhash, en2, ntime, start_nonce, end_nonce = self._build_work_prefix(job, tid)
                nonce = start_nonce

            if self.c_miner:
                remain = end_nonce - nonce
                batch = min(16_000_000, remain)
                if batch <= 0:
                    nonce = end_nonce
                    continue
                found_c.value = 0
                c_target = max(self.pool_target, diff_to_target(max(1.0, self.best_difficulty)))
                if prevhash != self.last_ticket_prevhash:
                    c_target = max(c_target, DIFF1_TARGET)
                thresh_w7 = target_to_w7_thresh(c_target)
                step = self.c_miner.mine_batch(prefix, nonce, batch, thresh_w7, ctypes.byref(found_c))
                if step > 0:
                    win_nonce = found_c.value
                    header = prefix + struct.pack("<I", win_nonce)
                    self._on_share_found(prevhash, header, win_nonce, btc_target, job_id, en2, ntime)
                    nonce = win_nonce + 1
                    with self.hash_lock:
                        self.total_hashes += step
                else:
                    nonce += batch
                    with self.hash_lock:
                        self.total_hashes += batch
            else:
                for _ in range(15000):
                    if not self.running or self.job_version != local_ver or tid >= self.effective_cores or nonce >= end_nonce:
                        break
                    nonce += 1
                    header = prefix + struct.pack("<I", nonce)
                    h = dsha(header)[::-1]
                    if h[0] == 0 and h[1] == 0:
                        self._on_share_found(prevhash, header, nonce, btc_target, job_id, en2, ntime)
                with self.hash_lock:
                    self.total_hashes += 15000
                time.sleep(0.001)

    def gpu_worker_loop(self):
        local_ver = -1
        prefix = b""
        ms_arr = (ctypes.c_uint32 * 8)()
        k_arr = (ctypes.c_uint32 * 64)(*SHA256_K_PY)
        t0 = t1 = t2 = 0
        btc_target = 0
        job_id = prevhash = en2 = ntime = ""
        nonce = 0
        found_gpu = ctypes.c_uint32(0)
        groups = 2048
        batch_hashes = groups * 64

        while self.running:
            if not self.gpu_active:
                time.sleep(0.5)
                continue
            job = self.current_job
            if not job or not self.en1:
                time.sleep(0.05)
                continue

            if self.job_version != local_ver or nonce + batch_hashes >= 0xFFFFFFFF:
                local_ver = self.job_version
                prefix, btc_target, job_id, prevhash, en2, ntime, nonce, _ = self._build_work_prefix(job, 0, is_gpu=True)
                ms = compute_midstate64(prefix[:64])
                for i in range(8):
                    ms_arr[i] = ms[i]
                t0, t1, t2 = struct.unpack(">3I", prefix[64:76])

            c_target = max(self.pool_target, diff_to_target(max(1.0, self.best_difficulty)))
            if prevhash != self.last_ticket_prevhash:
                c_target = max(c_target, DIFF1_TARGET)
            thresh_w7 = target_to_w7_thresh(c_target)
            found_gpu.value = 0

            hit = self.gpu_miner.gpu_mine_batch(
                ms_arr, k_arr, t0, t1, t2, nonce, groups, thresh_w7, ctypes.byref(found_gpu)
            )
            with self.hash_lock:
                self.total_hashes += batch_hashes

            if hit > 0:
                win_nonce = found_gpu.value
                header = prefix + struct.pack("<I", win_nonce)
                self._on_share_found(prevhash, header, win_nonce, btc_target, job_id, en2, ntime)

            nonce += batch_hashes
            time.sleep(self.gpu_throttle_ms)

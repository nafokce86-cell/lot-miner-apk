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
    ("pool.nerdminers.org", 3333),
    ("public-pool.io", 3333),
    ("eusolo.ckpool.org", 3333),
    ("solo.ckpool.org", 3333),
    ("stratum.sololuck.io", 3335),
]

DIFF1_TARGET = 0x00000000FFFF0000000000000000000000000000000000000000000000000000
LOT_TICKET_TARGET = 0x00000FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF
dsha = lambda b: hashlib.sha256(hashlib.sha256(b).digest()).digest()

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
        u32 = ctypes.c_uint32
        u64 = ctypes.c_uint64
        lib.mine_batch.argtypes = [ctypes.c_char_p, u32, u32, u64, ctypes.POINTER(u32)]
        lib.mine_batch.restype = u32
        return lib
    except Exception:
        return None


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

def target_to_hi64_thresh(target_int: int) -> int:
    hi64 = target_int >> 192
    if hi64 > 0x0000004FFFFFFFFF:
        return 0x0000004FFFFFFFFF
    return max(1, int(hi64))

def format_diff(val: float) -> str:
    if val <= 0:
        return "0"
    for suffix, div in (("T", 1e12), ("G", 1e9), ("M", 1e6), ("K", 1e3)):
        if val >= div:
            return f"{val / div:.2f}{suffix}"
    if val >= 1.0:
        return f"{val:.2f}"
    return f"{val:.4f}"

class MinerEngine:
    def __init__(self, data_dir=None, client_tag="NerdMinerV2", start_p2p=True):
        self.data_dir = data_dir or get_android_data_dir()
        os.makedirs(self.data_dir, exist_ok=True)
        self.client_tag = client_tag or "NerdMinerV2"
        self.cfg_file = os.path.join(self.data_dir, "lot_cfg.json")
        self.stats_file = os.path.join(self.data_dir, "lot_miner_stats.json")
        self.cmd_file = os.path.join(self.data_dir, "lot_miner_cmd.json")
        self.running = False
        self.wallet = ""
        self.worker_name = ""
        self.active_cores = 4
        self.effective_cores = 4
        self.thermal_mode = "ECO"
        self.preferred_pool = "AUTO"
        self.bat_temp = 0.0
        self.bat_pct = 100
        self.bat_plugged = True
        self.thermal_state = "OK"

        self.tickets_sent = 0
        self.shares_found = 0
        self.pool_shares_sent = 0
        self.btc_blocks_found = 0
        self.best_difficulty = 0.0
        self.start_ts = 0.0
        self.pools = list(POOLS)
        self.pool_idx = 0
        self.total_hashes = 0
        self.current_khs = 0.0
        self.active_pool = "ОЖИДАНИЕ"
        self.log_text = "Контроллер BLT в режиме ожидания. Подайте питание."
        self.prog = 0.0
        self.ticket_ready = False
        self.hash_lock = threading.Lock()
        self.sock_lock = threading.Lock()
        self.current_job = None
        self.valid_job_ids = set()
        self.job_version = 0
        self.pool_difficulty = 1.0
        self.pool_target = diff_to_target(1.0)
        self.en1 = ""
        self.en2_size = 4
        self.en2_counter = random.randint(1, 0xFFFF)
        self.version_rolling_mask = 0
        self.subscribed = False
        self.authorized = False
        self.submit_seq = 100
        self.pending_submits = {}
        self.pool_sock = None
        self.last_ticket_prevhash = ""
        self.c_miner = load_c_miner()
        self._load_saved_state()
        self.p2p = MobileP2PNode(data_dir=self.data_dir)
        if start_p2p:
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

    def _find_preferred_idx(self):
        pref = str(self.preferred_pool or "AUTO").strip()
        if not pref or pref.upper() == "AUTO":
            return -1
        for i, (h, p) in enumerate(self.pools):
            if f"{h}:{p}" == pref or h == pref:
                return i
        return -1

    def set_preferred_pool(self, pref: str):
        self.preferred_pool = str(pref or "AUTO").strip() or "AUTO"
        idx = self._find_preferred_idx()
        if idx >= 0:
            self.pool_idx = idx
            if self.running:
                self.subscribed = False
                self.authorized = False
                self.current_job = None
                self.valid_job_ids.clear()
                with self.sock_lock:
                    if self.pool_sock:
                        try:
                            self.pool_sock.close()
                        except Exception:
                            pass
                        self.pool_sock = None
                h, p = self.pools[idx]
                self.log_text = f"Основной пул: {h}:{p}..."
        elif self.running:
            self.log_text = "Режим пула: АВТО (по пингу)"
        self.save_stats()

    def switch_next_pool(self):
        self.pool_idx = (self.pool_idx + 1) % len(self.pools)
        self.subscribed = False
        self.authorized = False
        self.current_job = None
        self.valid_job_ids.clear()
        with self.sock_lock:
            if self.pool_sock:
                try:
                    self.pool_sock.close()
                except Exception:
                    pass
                self.pool_sock = None
        nxt_host, nxt_port = self.pools[self.pool_idx]
        self.log_text = f"Переключение на пул {nxt_host}:{nxt_port}..."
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
            uptime_sec = int(time.time() - self.start_ts) if (self.running and self.start_ts > 0) else 0
            eng_tag = "ARMv8 Crypto" if self.c_miner else "Python"
            with self.hash_lock:
                data = {
                    "running": self.running,
                    "wallet": self.wallet,
                    "active_pool": self.active_pool,
                    "preferred_pool": self.preferred_pool,
                    "active_cores": self.active_cores,
                    "effective_cores": self.effective_cores,
                    "thermal_mode": self.thermal_mode,
                    "thermal_state": self.thermal_state,
                    "bat_temp": self.bat_temp,
                    "bat_pct": self.bat_pct,
                    "bat_plugged": self.bat_plugged,
                    "khs": self.current_khs,
                    "tickets_sent": self.tickets_sent,
                    "shares_found": self.pool_shares_sent,
                    "pool_shares_sent": self.pool_shares_sent,
                    "pool_diff": self.pool_difficulty,
                    "best_diff": self.best_difficulty,
                    "best_difficulty": self.best_difficulty,
                    "best_diff_fmt": format_diff(self.best_difficulty),
                    "uptime_sec": uptime_sec,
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

    def _rank_pools_by_latency(self):
        scored = []
        for idx, (host, port) in enumerate(POOLS):
            rtt = 9999.0
            try:
                t_start = time.monotonic()
                s = socket.create_connection((host, port), timeout=1.5)
                rtt = (time.monotonic() - t_start) * 1000.0
                s.close()
            except Exception:
                pass
            scored.append((rtt, idx, (host, port)))
        scored.sort(key=lambda x: x[0])
        self.pools = [item[2] for item in scored]
        pref_idx = self._find_preferred_idx()
        if pref_idx >= 0:
            self.pool_idx = pref_idx
            ph, pp = self.pools[pref_idx]
            self.log_text = f"Предпочтительный пул: {ph}:{pp}"
        else:
            self.pool_idx = 0
            best_host, best_port = self.pools[0]
            best_rtt = scored[0][0]
            if best_rtt < 9000.0:
                self.log_text = f"Лучший пинг: {best_host}:{best_port} ({int(best_rtt)} мс)"

    def start_mining(self, wallet, cores=4, thermal_mode="ECO", preferred_pool="AUTO"):
        if self.running:
            return
        self.wallet = wallet.strip()
        self.worker_name = self.wallet if "." in self.wallet else f"{self.wallet}.android"
        self.active_cores = cores
        self.thermal_mode = "FARM" if str(thermal_mode).upper() == "FARM" else "ECO"
        self.preferred_pool = str(preferred_pool or "AUTO").strip() or "AUTO"
        self.update_thermal_guard()
        self.start_ts = time.time()
        self.running = True
        self.subscribed = False
        self.authorized = False
        self.current_job = None
        self.valid_job_ids.clear()
        self.active_pool = "ЗАМЕР ПИНГА..."
        self.log_text = f"Поиск пула ({cores} яд. | {self.thermal_mode})..."
        self.save_stats()
        threading.Thread(target=self._boot_and_read_loop, daemon=True).start()
        for tid in range(self.active_cores):
            threading.Thread(target=self.hash_worker_loop, args=(tid,), daemon=True).start()

    def _boot_and_read_loop(self):
        self._rank_pools_by_latency()
        self.pool_reader_loop()

    def stop_mining(self):
        self.running = False
        self.subscribed = False
        self.authorized = False
        self.current_job = None
        self.valid_job_ids.clear()
        self.current_khs = 0.0
        self.prog = 0.0
        self.ticket_ready = False
        self.thermal_state = "OK"
        self.active_pool = "ОСТАНОВЛЕН"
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
        total = len(self.pools)
        for step in range(total):
            if not self.running:
                return None, ""
            idx = (self.pool_idx + step) % total
            host, port = self.pools[idx]
            try:
                self.active_pool = f"ПРОБА: {host}:{port}"
                self.save_stats()
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                s.settimeout(7)
                s.connect((host, port))
                s.settimeout(0.25)
                self.pool_idx = idx
                return s, f"{host}:{port}"
            except Exception:
                continue
        return None, ""

    def _send_pool_json(self, payload: dict):
        with self.sock_lock:
            if not self.pool_sock:
                return False
            try:
                raw = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")
                self.pool_sock.sendall(raw)
                return True
            except Exception:
                return False

    def _extract_subscribe_result(self, res):
        if not isinstance(res, list) or len(res) < 3:
            return None, None
        en1 = res[1]
        en2_size = res[2]
        if isinstance(en1, str) and isinstance(en2_size, int) and en2_size > 0:
            return en1, en2_size
        return None, None

    def _is_preferred_alive(self, pref_idx: int) -> bool:
        if pref_idx < 0 or pref_idx >= len(self.pools):
            return False
        host, port = self.pools[pref_idx]
        try:
            s = socket.create_connection((host, port), timeout=2.5)
            s.settimeout(2.5)
            s.sendall(b'{"id":1,"method":"mining.subscribe","params":["BLTProbe"]}\n')
            data = s.recv(512)
            s.close()
            return b'"result"' in data
        except Exception:
            return False

    def pool_reader_loop(self):
        t0 = time.time()
        last_hashes = 0
        last_pref_check = time.time()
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
                self.pending_submits.clear()
            self.subscribed = False
            self.authorized = False
            self.current_job = None
            self.valid_job_ids.clear()
            self.en1 = ""
            self.en2_size = 4
            self.version_rolling_mask = 0
            self.active_pool = pool_endpoint
            self.pool_difficulty = 1.0
            self.pool_target = diff_to_target(1.0)
            eng = "ARMv8 Crypto" if self.c_miner else "Python"
            self.log_text = f"Подключен: {pool_endpoint} | Stratum handshake..."
            self.prog = 0.05
            self.save_stats()

            self._send_pool_json({
                "id": 9,
                "method": "mining.configure",
                "params": [["version-rolling"], {"version-rolling.mask": "1fffe000", "version-rolling.min-bit-count": 2}]
            })
            if not self._send_pool_json({"id": 1, "method": "mining.subscribe", "params": [self.client_tag]}):
                self.pool_idx = (self.pool_idx + 1) % len(self.pools)
                continue

            buf = ""
            last_net_activity = time.time()
            connect_ts = time.time()
            while self.running:
                now = time.time()
                if not self.authorized and (now - connect_ts) > 15.0:
                    self.log_text = f"Таймаут авторизации {pool_endpoint}, смена пула..."
                    self.pool_idx = (self.pool_idx + 1) % len(self.pools)
                    break
                if now - last_net_activity > 120.0:
                    self.log_text = f"Таймаут сети {pool_endpoint}, смена пула..."
                    self.pool_idx = (self.pool_idx + 1) % len(self.pools)
                    break

                if now - last_pref_check >= 300.0:
                    last_pref_check = now
                    pref_idx = self._find_preferred_idx()
                    if pref_idx >= 0 and pref_idx != self.pool_idx and self._is_preferred_alive(pref_idx):
                        ph, pp = self.pools[pref_idx]
                        self.log_text = f"Автовозврат на предпочтительный пул {ph}:{pp}..."
                        self.pool_idx = pref_idx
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

                    msg_id = msg.get("id")
                    method = msg.get("method")

                    if method == "mining.ping":
                        if msg_id is not None:
                            self._send_pool_json({"id": msg_id, "result": True, "error": None})
                        continue
                    elif method == "client.get_version":
                        if msg_id is not None:
                            self._send_pool_json({"id": msg_id, "result": self.client_tag, "error": None})
                        continue
                    elif method == "client.reconnect":
                        self.log_text = f"[{pool_endpoint}] Переподключение по запросу пула..."
                        break
                    elif method == "mining.set_version_mask":
                        params = msg.get("params", [])
                        if params and isinstance(params[0], str):
                            try:
                                self.version_rolling_mask = int(params[0], 16)
                            except Exception:
                                pass
                        continue
                    elif method == "mining.set_extranonce":
                        params = msg.get("params", [])
                        if len(params) >= 2 and isinstance(params[0], str):
                            self.en1 = params[0]
                            self.en2_size = max(1, int(params[1]))
                            self.job_version += 1
                        continue
                    elif method == "mining.set_difficulty":
                        params = msg.get("params", [])
                        if params:
                            new_diff = float(params[0])
                            if new_diff > 0:
                                self.pool_difficulty = new_diff
                                self.pool_target = diff_to_target(new_diff)
                                if self.thermal_state == "OK":
                                    self.log_text = f"{pool_endpoint} | сложность: {format_diff(new_diff)}"
                        continue
                    elif method == "mining.notify":
                        params = msg.get("params", [])
                        if isinstance(params, list) and len(params) >= 9:
                            clean_jobs = bool(params[8])
                            if clean_jobs:
                                self.valid_job_ids.clear()
                                with self.sock_lock:
                                    self.pending_submits.clear()
                            self.valid_job_ids.add(params[0])
                            if len(self.valid_job_ids) > 12:
                                self.valid_job_ids = set(list(self.valid_job_ids)[-6:])
                            self.current_job = params
                            self.job_version += 1
                            if self.current_job[1] != self.last_ticket_prevhash and self.thermal_state == "OK":
                                ab_tag = " +AsicBoost" if self.version_rolling_mask else ""
                                self.log_text = f"[{pool_endpoint}] Задание BTC ({eng}{ab_tag})"
                                self.prog = 0.08
                                self.save_stats()
                        continue

                    if msg_id == 9:
                        res = msg.get("result")
                        if isinstance(res, dict) and res.get("version-rolling") is True:
                            mask_hex = res.get("version-rolling.mask", "1fffe000")
                            try:
                                self.version_rolling_mask = int(str(mask_hex), 16)
                            except Exception:
                                self.version_rolling_mask = 0x1fffe000
                        continue
                    elif msg_id == 1:
                        en1, en2_sz = self._extract_subscribe_result(msg.get("result"))
                        if en1 is not None:
                            self.en1 = en1
                            self.en2_size = en2_sz
                            self.subscribed = True
                            self._send_pool_json({"id": 2, "method": "mining.suggest_difficulty", "params": [0.05]})
                            self._send_pool_json({"id": 3, "method": "mining.authorize", "params": [self.worker_name, "x"]})
                        else:
                            err = msg.get("error")
                            self.log_text = f"[{pool_endpoint}] Ошибка subscribe: {err}"
                            self.pool_idx = (self.pool_idx + 1) % len(self.pools)
                            break
                    elif msg_id == 3:
                        if msg.get("result") is True:
                            self.authorized = True
                            if self.thermal_state == "OK":
                                ab_tag = " +AsicBoost" if self.version_rolling_mask else ""
                                self.log_text = f"[{pool_endpoint}] Авторизован | {eng}{ab_tag}"
                            self.save_stats()
                        else:
                            err = msg.get("error")
                            self.log_text = f"[{pool_endpoint}] Отказ авторизации: {err}"
                            self.pool_idx = (self.pool_idx + 1) % len(self.pools)
                            break
                    elif isinstance(msg_id, int) and msg_id >= 100:
                        with self.sock_lock:
                            sub_info = self.pending_submits.pop(msg_id, None)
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
                                self.log_text = f"[{pool_endpoint}] Шара отклонена: {err}"

            self.subscribed = False
            self.authorized = False
            self.current_job = None
            self.valid_job_ids.clear()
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

    def _on_share_found(self, prevhash, header, win_nonce, btc_target, job_id, en2, ntime, ver_bits_hex=None):
        h = dsha(header)[::-1]
        h_int = int.from_bytes(h, "big")
        share_diff = (DIFF1_TARGET / h_int) if h_int > 0 else 0.0
        is_btc_block = h_int <= btc_target
        is_pool_share = h_int <= self.pool_target
        is_lot_ticket = h_int <= LOT_TICKET_TARGET

        if (is_pool_share or is_btc_block) and self.authorized and (job_id in self.valid_job_ids):
            n_hex = f"{win_nonce:08x}"
            with self.sock_lock:
                self.submit_seq += 1
                sub_id = self.submit_seq
                self.pending_submits[sub_id] = (job_id, share_diff)
            submit_params = [self.worker_name, job_id, en2, ntime, n_hex]
            if ver_bits_hex is not None:
                submit_params.append(ver_bits_hex)
            self._send_pool_json({
                "id": sub_id,
                "method": "mining.submit",
                "params": submit_params
            })

        send_ticket = False
        is_new_record = False
        with self.hash_lock:
            if is_pool_share or is_btc_block:
                self.shares_found += 1
            if share_diff > self.best_difficulty:
                self.best_difficulty = share_diff
                is_new_record = True
            if is_btc_block:
                self.btc_blocks_found += 1
                self.log_text = f"БЛОК BITCOIN ДОБЫТ на {self.active_pool}!"
            elif is_new_record:
                self.log_text = f"НОВЫЙ РЕКОРД СЛОЖНОСТИ: {format_diff(share_diff)}"
            if is_lot_ticket and prevhash != self.last_ticket_prevhash:
                self.last_ticket_prevhash = prevhash
                send_ticket = True

        if is_pool_share or is_btc_block:
            self.save_stats()

        if send_ticket:
            def _bg_ticket_submit():
                ok, ans = self.p2p.submit_share(self.wallet, header.hex(), broadcast=True)
                with self.hash_lock:
                    if ok:
                        self.tickets_sent += 1
                    if not is_btc_block and not is_new_record:
                        self.log_text = f"Чип подписал билет ({ans})"
                    self.prog = 1.0
                    self.ticket_ready = True
                self.save_stats()
            threading.Thread(target=_bg_ticket_submit, daemon=True).start()

    def _build_work_prefix(self, job, tid, ver_roll_step=0):
        job_id, prevhash, cb1, cb2, branches, ver, nbits, ntime, _ = job
        btc_target = nbits_to_target(nbits)
        base_ver_int = int(ver, 16)
        mask = self.version_rolling_mask
        ver_bits_hex = None
        if mask and ver_roll_step > 0:
            rolled_bits = ((ver_roll_step & 0xFFFF) << 13) & mask
            eff_ver_int = (base_ver_int & ~mask) | rolled_bits
            ver_bits_hex = f"{rolled_bits:08x}"
        else:
            eff_ver_int = base_ver_int
            if mask:
                ver_bits_hex = "00000000"

        en2_len = max(1, self.en2_size)
        with self.sock_lock:
            self.en2_counter = (self.en2_counter + 1) & ((1 << (en2_len * 8)) - 1)
            en2_val = self.en2_counter
        en2_hex = f"{en2_val:0{en2_len * 2}x}"
        merkle = dsha(bytes.fromhex(cb1 + self.en1 + en2_hex + cb2))
        for b in branches:
            merkle = dsha(merkle + bytes.fromhex(b))
        prefix = (
            struct.pack("<I", eff_ver_int)
            + swap32_hex(prevhash)
            + merkle
            + bytes.fromhex(ntime)[::-1]
            + bytes.fromhex(nbits)[::-1]
        )
        total_cores = max(1, self.active_cores)
        slice_size = 0xFFFFFFFF // total_cores
        start_nonce = tid * slice_size
        end_nonce = 0xFFFFFFFF if tid == total_cores - 1 else (tid + 1) * slice_size - 1
        return prefix, btc_target, job_id, prevhash, en2_hex, ntime, start_nonce, end_nonce, ver_bits_hex

    def hash_worker_loop(self, tid):
        local_ver = -1
        ver_roll_step = 0
        prefix = b""
        btc_target = 0
        job_id = prevhash = en2 = ntime = ""
        ver_bits_hex = None
        nonce = start_nonce = end_nonce = 0
        exhausted = False
        found_c = ctypes.c_uint32(0)

        while self.running:
            if tid >= self.effective_cores:
                time.sleep(0.5)
                continue
            job = self.current_job
            if not job or not self.en1 or not self.authorized:
                time.sleep(0.05)
                continue

            if self.job_version != local_ver:
                local_ver = self.job_version
                ver_roll_step = 0
                prefix, btc_target, job_id, prevhash, en2, ntime, start_nonce, end_nonce, ver_bits_hex = self._build_work_prefix(job, tid, ver_roll_step)
                nonce = start_nonce
                exhausted = False
            elif exhausted:
                ver_roll_step += 1
                prefix, btc_target, job_id, prevhash, en2, ntime, start_nonce, end_nonce, ver_bits_hex = self._build_work_prefix(job, tid, ver_roll_step)
                nonce = start_nonce
                exhausted = False

            if self.c_miner:
                remain = (end_nonce - nonce) + 1
                batch = min(3_000_000, remain)
                if batch <= 0:
                    exhausted = True
                    continue
                found_c.value = 0
                c_target = max(self.pool_target, LOT_TICKET_TARGET)
                thresh_hi64 = target_to_hi64_thresh(c_target)
                step = self.c_miner.mine_batch(
                    prefix,
                    nonce,
                    batch,
                    ctypes.c_uint64(thresh_hi64),
                    ctypes.byref(found_c),
                )
                if step > 0:
                    win_nonce = found_c.value
                    header = prefix + struct.pack("<I", win_nonce)
                    self._on_share_found(prevhash, header, win_nonce, btc_target, job_id, en2, ntime, ver_bits_hex)
                    with self.hash_lock:
                        self.total_hashes += step
                    if win_nonce >= end_nonce:
                        exhausted = True
                    else:
                        nonce = win_nonce + 1
                else:
                    with self.hash_lock:
                        self.total_hashes += batch
                    if nonce + batch - 1 >= end_nonce:
                        exhausted = True
                    else:
                        nonce += batch
            else:
                for _ in range(15000):
                    if not self.running or self.job_version != local_ver or tid >= self.effective_cores or exhausted:
                        break
                    header = prefix + struct.pack("<I", nonce)
                    if int.from_bytes(dsha(header)[::-1], "big") <= max(self.pool_target, LOT_TICKET_TARGET):
                        self._on_share_found(prevhash, header, nonce, btc_target, job_id, en2, ntime, ver_bits_hex)
                    if nonce >= end_nonce:
                        exhausted = True
                    else:
                        nonce += 1
                with self.hash_lock:
                    self.total_hashes += 15000
                time.sleep(0.001)

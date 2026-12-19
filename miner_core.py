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
    ("public-pool.io", 21496),
    ("eusolo.ckpool.org", 3333),
    ("solo.ckpool.org", 3333),
    ("solo.atlaspool.io", 3333),
    ("solo." + "molepool.com", 3333),
]
DIFF1_TARGET = 0x00000000FFFF0000000000000000000000000000000000000000000000000000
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

def load_c_miner():
    try:
        from jnius import autoclass
        lib_dir = None
        try:
            PythonService = autoclass("org.kivy.android.PythonService")
            if PythonService.mService:
                lib_dir = PythonService.mService.getApplicationInfo().nativeLibraryDir
        except Exception:
            pass
        if not lib_dir:
            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            lib_dir = PythonActivity.mActivity.getApplicationInfo().nativeLibraryDir
        so_path = os.path.join(lib_dir, "libfast_miner.so")
        lib = ctypes.CDLL(so_path)
        u32 = ctypes.c_uint32
        u64 = ctypes.c_uint64
        lib.mine_batch.argtypes = [ctypes.c_char_p, u32, u32, u64, ctypes.POINTER(u32), ctypes.POINTER(u32)]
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

def diff_to_target_hi64(diff: float) -> tuple:
    if diff <= 0:
        diff = 1.0
    full_t = int(DIFF1_TARGET // diff)
    hi64 = (full_t >> 192) & 0xFFFFFFFFFFFFFFFF
    if hi64 == 0:
        hi64 = 1
    return full_t, hi64

class MinerEngine:
    def __init__(self, data_dir=None, client_tag="BLT_Chip_BG/4.0"):
        self.data_dir = data_dir or get_android_data_dir()
        os.makedirs(self.data_dir, exist_ok=True)
        self.client_tag = client_tag
        self.cfg_file = os.path.join(self.data_dir, "lot_cfg.json")
        self.stats_file = os.path.join(self.data_dir, "lot_miner_stats.json")
        self.cmd_file = os.path.join(self.data_dir, "lot_miner_cmd.json")
        self.running = False
        self.wallet = ""
        self.active_cores = 4
        self.effective_cores = 4
        self.thermal_mode = "ECO"
        self.bat_temp = 0.0
        self.bat_pct = 100
        self.bat_plugged = True
        self.thermal_state = "OK"
        self.tickets_sent = 0
        self.shares_found = 0
        self.btc_blocks_found = 0
        self.best_diff = 0.0
        self.start_ts = 0.0
        self.pool_idx = 0
        self.active_pool_name = "ОЖИДАНИЕ"
        self.total_hashes = 0
        self.current_khs = 0.0
        self.pool_diff = 16.0
        self.pool_target, self.target_hi64 = diff_to_target_hi64(16.0)
        self.pending_shares = {}
        self.submit_seq = 10
        self.abort_c = ctypes.c_uint32(0)
        self.log_text = "Контроллер BLT в режиме ожидания. Подайте питание."
        self.prog = 0.0
        self.ticket_ready = False
        self.hash_lock = threading.Lock()
        self.current_job = None
        self.job_version = 0
        self.en1 = ""
        self.en2_size = 4
        self.pool_sock = None
        self.last_ticket_prevhash = ""
        self.c_miner = load_c_miner()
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
                self.btc_blocks_found = int(st.get("btc_blocks_found", 0))
                self.best_diff = float(st.get("best_diff", 0.0))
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

    def switch_next_pool(self):
        self.pool_idx = (self.pool_idx + 1) % len(POOLS)
        self.abort_c.value = 1
        if self.pool_sock:
            try:
                self.pool_sock.close()
            except Exception:
                pass
        nxt_host, nxt_port = POOLS[self.pool_idx]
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
            with self.hash_lock:
                data = {
                    "running": self.running,
                    "wallet": self.wallet,
                    "active_cores": self.active_cores,
                    "effective_cores": self.effective_cores,
                    "thermal_mode": self.thermal_mode,
                    "thermal_state": self.thermal_state,
                    "bat_temp": self.bat_temp,
                    "bat_pct": self.bat_pct,
                    "bat_plugged": self.bat_plugged,
                    "khs": self.current_khs,
                    "tickets_sent": self.tickets_sent,
                    "shares_found": self.shares_found,
                    "btc_blocks_found": self.btc_blocks_found,
                    "best_diff": self.best_diff,
                    "pool_diff": self.pool_diff,
                    "active_pool": self.active_pool_name,
                    "uptime_sec": uptime_sec,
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
                    "engine": "ARMv8 Crypto" if self.c_miner else "Python",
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
        self.wallet = wallet
        self.active_cores = cores
        self.thermal_mode = "FARM" if str(thermal_mode).upper() == "FARM" else "ECO"
        self.update_thermal_guard()
        self.start_ts = time.time()
        self.abort_c.value = 0
        self.running = True
        self.log_text = f"Питание подано ({cores} яд. | {self.thermal_mode})..."
        self.save_stats()
        threading.Thread(target=self.pool_reader_loop, daemon=True).start()
        for tid in range(self.active_cores):
            threading.Thread(target=self.hash_worker_loop, args=(tid,), daemon=True).start()

    def stop_mining(self):
        self.running = False
        self.abort_c.value = 1
        self.current_khs = 0.0
        self.prog = 0.0
        self.ticket_ready = False
        self.thermal_state = "OK"
        self.active_pool_name = "ОСТАНОВЛЕН"
        self.log_text = "Питание отключено. Чип остановлен."
        if self.pool_sock:
            try:
                self.pool_sock.close()
            except Exception:
                pass
        self.save_stats()

    def connect_pool(self):
        total = len(POOLS)
        for step in range(total):
            idx = (self.pool_idx + step) % total
            host, port = POOLS[idx]
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(6)
                s.connect((host, port))
                s.settimeout(0.25)
                self.pool_idx = idx
                return s, f"{host}:{port}"
            except Exception:
                continue
        return None, ""

    def _handle_pool_reply(self, msg):
        mid = msg.get("id")
        if mid == 1 and msg.get("result"):
            self.en1, self.en2_size = msg["result"][1], msg["result"][2]
            return
        if msg.get("method") == "mining.set_difficulty" and msg.get("params"):
            new_diff = float(msg["params"][0])
            self.pool_diff = new_diff
            self.pool_target, self.target_hi64 = diff_to_target_hi64(new_diff)
            self.log_text = f"Сложность пула: {new_diff:g}"
            self.save_stats()
            return
        if msg.get("method") == "mining.notify":
            params = msg["params"]
            clean = bool(params[8]) if len(params) > 8 else False
            self.current_job = params
            self.job_version += 1
            if clean:
                self.abort_c.value = 1
            if params[1] != self.last_ticket_prevhash and self.thermal_state == "OK":
                self.log_text = f"Новый блок BTC (Diff {self.pool_diff:g})! Поиск шары..."
                self.prog = 0.08
                self.save_stats()
            return
        if mid and mid in self.pending_shares:
            info = self.pending_shares.pop(mid)
            if msg.get("result") is True:
                send_ticket = False
                s_diff = float(info.get("share_diff", 0.0))
                with self.hash_lock:
                    self.shares_found += 1
                    if s_diff > self.best_diff:
                        self.best_diff = s_diff
                    if info["is_btc_block"]:
                        self.btc_blocks_found += 1
                    if info["prevhash"] != self.last_ticket_prevhash:
                        self.last_ticket_prevhash = info["prevhash"]
                        send_ticket = True
                if info["is_btc_block"]:
                    self.log_text = "БЛОК BITCOIN ДОБЫТ! Принят пулом!"
                elif send_ticket:
                    ok, ans = self.p2p.submit_share(self.wallet, info["header_hex"], broadcast=True)
                    with self.hash_lock:
                        if ok:
                            self.tickets_sent += 1
                        self.log_text = f"Пул принял шару (Diff {s_diff:.1f})! Билет ({ans})"
                        self.prog = 1.0
                        self.ticket_ready = True
                else:
                    self.log_text = f"Пул принял шару #{self.shares_found} (Diff {s_diff:.1f})"
                self.save_stats()
            else:
                err = msg.get("error")
                self.log_text = f"Пул отклонил шару: {err}"
                self.save_stats()

    def pool_reader_loop(self):
        t0 = time.time()
        last_hashes = 0
        while self.running:
            p_sock, host = self.connect_pool()
            if not p_sock:
                self.current_khs = 0.0
                self.active_pool_name = "НЕТ СВЯЗИ"
                self.log_text = "Все шлюзы BTC недоступны, повтор через 15 сек..."
                self.save_stats()
                for _ in range(15):
                    if not self.running:
                        return
                    time.sleep(1)
                continue
            self.pool_sock = p_sock
            self.active_pool_name = host
            self.pending_shares.clear()
            eng = "ARMv8 Crypto" if self.c_miner else "Python"
            self.log_text = f"Канал {host} | {eng} ({self.active_cores} яд.)"
            self.prog = 0.05
            self.save_stats()
            try:
                sub_msg = f'{{"id":1,"method":"mining.subscribe","params":["{self.client_tag}"]}}\n'
                auth_msg = f'{{"id":2,"method":"mining.authorize","params":["{self.wallet}","x"]}}\n'
                sug_msg = '{"id":3,"method":"mining.suggest_difficulty","params":[16]}\n'
                p_sock.sendall(sub_msg.encode())
                p_sock.sendall(auth_msg.encode())
                p_sock.sendall(sug_msg.encode())
            except Exception:
                continue
            buf = ""
            last_rx = time.time()
            while self.running:
                now = time.time()
                if now - last_rx > 90.0:
                    self.log_text = f"Таймаут пула {host} (>90с), смена сервера..."
                    self.pool_idx = (self.pool_idx + 1) % len(POOLS)
                    self.save_stats()
                    break
                if now - t0 >= 1.5:
                    self.update_thermal_guard()
                    with self.hash_lock:
                        cur_h = self.total_hashes
                    kh = ((cur_h - last_hashes) / (now - t0)) / 1000.0
                    last_hashes = cur_h
                    t0 = now
                    self.current_khs = kh
                    job = self.current_job
                    self.ticket_ready = bool(job and job[1] == self.last_ticket_prevhash)
                    self.prog = 1.0 if self.ticket_ready else min(0.95, (cur_h % 20_000_000) / 20_000_000.0)
                    if self.thermal_state == "PAUSE":
                        self.log_text = f"ПАУЗА ЗАЩИТЫ ({self.bat_temp}°C | {self.bat_pct}%) — охлаждение..."
                    elif self.thermal_state == "THROTTLE":
                        self.log_text = f"ЗАЩИТА {self.thermal_mode}: 1 ядро ({self.bat_temp}°C | {self.bat_pct}%)"
                    self.save_stats()
                try:
                    raw = p_sock.recv(4096).decode("utf-8", errors="ignore")
                    if not raw:
                        break
                    last_rx = time.time()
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
                        self._handle_pool_reply(msg)
                    except Exception:
                        continue
            try:
                p_sock.close()
            except Exception:
                pass

    def _on_share_found(self, prevhash, header, win_nonce, btc_target, job_id, en2, ntime):
        h_int = int.from_bytes(dsha(header)[::-1], "big")
        if h_int > self.pool_target or h_int <= 0:
            return
        share_diff = round(DIFF1_TARGET / float(h_int), 2)
        is_btc_block = h_int <= btc_target
        if not self.pool_sock:
            return
        try:
            with self.hash_lock:
                self.submit_seq += 1
                sub_id = self.submit_seq
                self.pending_shares[sub_id] = {
                    "prevhash": prevhash,
                    "header_hex": header.hex(),
                    "is_btc_block": is_btc_block,
                    "share_diff": share_diff,
                }
            n_hex = struct.pack("<I", win_nonce).hex()
            sub = json.dumps({
                "id": sub_id,
                "method": "mining.submit",
                "params": [self.wallet, job_id, en2, ntime, n_hex]
            }) + "\n"
            self.pool_sock.sendall(sub.encode())
            self.log_text = f"Шара (Diff {share_diff:.1f}) отправлена на пул, ждём ответ..."
            self.save_stats()
        except Exception:
            pass

    def _build_job_prefix(self, job):
        job_id, prevhash, cb1, cb2, branches, ver, nbits, ntime = job[:8]
        btc_target = nbits_to_target(nbits)
        en2 = f"{random.randint(0, 0xffffffff):08x}"[:self.en2_size * 2].ljust(self.en2_size * 2, "0")
        merkle = dsha(bytes.fromhex(cb1 + self.en1 + en2 + cb2))
        for b in branches:
            merkle = dsha(merkle + bytes.fromhex(b))
        prefix = bytes.fromhex(ver)[::-1] + swap32_hex(prevhash) + merkle + bytes.fromhex(ntime)[::-1] + bytes.fromhex(nbits)[::-1]
        return prefix, btc_target, job_id, prevhash, en2, ntime

    def hash_worker_loop(self, tid):
        local_ver = -1
        prefix = b""
        btc_target = 0
        job_id = prevhash = en2 = ntime = ""
        sector_size = 500_000_000
        start_base = (tid * sector_size) & 0xffffffff
        nonce = start_base
        scanned = 0
        found_c = ctypes.c_uint32(0)
        while self.running:
            if tid >= self.effective_cores:
                time.sleep(0.5)
                continue
            job = self.current_job
            if not job or not self.en1:
                time.sleep(0.05)
                continue
            if self.job_version != local_ver or scanned >= sector_size:
                local_ver = self.job_version
                self.abort_c.value = 0
                prefix, btc_target, job_id, prevhash, en2, ntime = self._build_job_prefix(job)
                nonce = start_base
                scanned = 0
            if self.c_miner:
                batch = 4000000
                found_c.value = 0
                step = self.c_miner.mine_batch(
                    prefix,
                    nonce,
                    batch,
                    ctypes.c_uint64(self.target_hi64),
                    ctypes.byref(self.abort_c),
                    ctypes.byref(found_c),
                )
                if step > 0:
                    win_nonce = found_c.value
                    header = prefix + struct.pack("<I", win_nonce)
                    self._on_share_found(prevhash, header, win_nonce, btc_target, job_id, en2, ntime)
                    nonce = (win_nonce + 1) & 0xffffffff
                    scanned += step
                    with self.hash_lock:
                        self.total_hashes += step
                else:
                    nonce = (nonce + batch) & 0xffffffff
                    scanned += batch
                    with self.hash_lock:
                        self.total_hashes += batch
            else:
                for _ in range(15000):
                    if not self.running or self.job_version != local_ver or tid >= self.effective_cores:
                        break
                    nonce = (nonce + 1) & 0xffffffff
                    scanned += 1
                    header = prefix + struct.pack("<I", nonce)
                    if int.from_bytes(dsha(header)[::-1], "big") <= self.pool_target:
                        self._on_share_found(prevhash, header, nonce, btc_target, job_id, en2, ntime)
                with self.hash_lock:
                    self.total_hashes += 15000
                time.sleep(0.001)

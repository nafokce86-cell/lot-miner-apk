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
    ("solo.ckpool.org", 3333),
    ("eusolo.ckpool.org", 3333),
    ("pool.nerdminers.org", 3333),
    ("stratum.sololuck.io", 3335),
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
    if hi64 > 0xFFFFFFFFFFFFFFFF:
        return 0xFFFFFFFFFFFFFFFF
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
                self.pending_submits.clear()
            self.subscribed = False
            self.authorized = False
            self.current_job = None
            self.en1 = ""
            self.en2_size = 4
            self.active_pool = pool_endpoint
            self.pool_difficulty = 1.0
            self.pool_target = diff_to_target(1.0)
            eng = "ARMv8 Crypto" if self.c_miner else "Python"
            self.log_text = f"Подключен: {pool_endpoint} | Stratum handshake..."
            self.prog = 0.05
            self.save_stats()

            if not self._send_pool_json({"id": 1, "method": "mining.subscribe", "params": [self.client_tag]}):
                self.pool_idx = (self.pool_idx + 1) % len(POOLS)
                continue

            buf = ""
            last_net_activity = time.time()
            connect_ts = time.time()
            while self.running:
                now = time.time()
                if not self.authorized and (now - connect_ts) > 15.0:
                    self.log_text = f"Таймаут авторизации {pool_endpoint}, смена пула..."
                    self.pool_idx = (self.pool_idx + 1) % len(POOLS)
                    break
                if now - last_net_activity > 120.0:
                    self.log_text = f"Таймаут сети {pool_endpoint}, смена пула..."
                    self.pool_idx = (self.pool_idx + 1) % len(POOLS)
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
                            self.current_job = params
                            self.job_version += 1
                            if clean_jobs:
                                with self.sock_lock:
                                    self.pending_submits.clear()
                            if self.current_job[1] != self.last_ticket_prevhash and self.thermal_state == "OK":
                                self.log_text = f"[{pool_endpoint}] Задание BTC получено ({eng})"
                                self.prog = 0.08
                                self.save_stats()
                        continue


                    if msg_id == 1:
                        en1, en2_sz = self._extract_subscribe_result(msg.get("result"))
                        if en1 is not None:
                            self.en1 = en1
                            self.en2_size = en2_sz
                            self.subscribed = True
                            self._send_pool_json({"id": 2, "method": "mining.suggest_difficulty", "params": [0.001]})
                            self._send_pool_json({"id": 3, "method": "mining.authorize", "params": [self.worker_name, "x"]})
                        else:
                            err = msg.get("error")
                            self.log_text = f"[{pool_endpoint}] Ошибка subscribe: {err}"
                            self.pool_idx = (self.pool_idx + 1) % len(POOLS)
                            break
                    elif msg_id == 3:
                        if msg.get("result") is True:
                            self.authorized = True
                            if self.thermal_state == "OK":
                                self.log_text = f"[{pool_endpoint}] Авторизован | {eng}"
                            self.save_stats()
                        else:
                            err = msg.get("error")
                            self.log_text = f"[{pool_endpoint}] Отказ авторизации: {err}"
                            self.pool_idx = (self.pool_idx + 1) % len(POOLS)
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

        if (is_pool_share or is_btc_block) and self.authorized:
            cur_job = self.current_job
            if cur_job and cur_job[0] == job_id:
                n_hex = f"{win_nonce:08x}"
                with self.sock_lock:
                    self.submit_seq += 1
                    sub_id = self.submit_seq
                    self.pending_submits[sub_id] = (job_id, share_diff)
                self._send_pool_json({
                    "id": sub_id,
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

    def _build_work_prefix(self, job, tid):
        job_id, prevhash, cb1, cb2, branches, ver, nbits, ntime, _ = job
        btc_target = nbits_to_target(nbits)
        en2_len = max(1, self.en2_size)
        with self.sock_lock:
            self.en2_counter = (self.en2_counter + 1) & ((1 << (en2_len * 8)) - 1)
            en2_val = self.en2_counter
        en2_hex = f"{en2_val:0{en2_len * 2}x}"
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
            if not job or not self.en1 or not self.authorized:
                time.sleep(0.05)
                continue

            if self.job_version != local_ver or nonce >= end_nonce:
                local_ver = self.job_version
                prefix, btc_target, job_id, prevhash, en2, ntime, start_nonce, end_nonce = self._build_work_prefix(job, tid)
                nonce = start_nonce

            if self.c_miner:
                remain = end_nonce - nonce
                batch = min(8_000_000, remain)
                if batch <= 0:
                    nonce = end_nonce
                    continue
                found_c.value = 0
                c_target = self.pool_target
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
                    if int.from_bytes(dsha(header)[::-1], "big") <= self.pool_target:
                        self._on_share_found(prevhash, header, nonce, btc_target, job_id, en2, ntime)
                with self.hash_lock:
                    self.total_hashes += 15000
                time.sleep(0.001)

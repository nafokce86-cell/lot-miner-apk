import ctypes
import glob
import hashlib
import json
import os
import random
import re
import socket
import struct
import threading
import time

from lot_p2p import (
    DECIMALS,
    LOT_TICKET_TARGET,
    MobileP2PNode,
    dsha,
    start_mobile_p2p_server,
    stratum_prevhash_to_btc_hash,
)

SOLO_POOLS = [
    ("pool.nerdminers.org", 3333),
    ("public-pool.io", 3333),
    ("eusolo.ckpool.org", 3333),
    ("solo.ckpool.org", 3333),
    ("stratum.sololuck.io", 3335),
]

BASE58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
BECH32_CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"

def get_android_data_dir() -> str:
    try:
        from jnius import autoclass
        PythonActivity = autoclass("org.kivy.android.PythonActivity")
        activity = PythonActivity.mActivity
        if activity:
            ext_dir = activity.getExternalFilesDir(None)
            if ext_dir:
                p = ext_dir.getAbsolutePath()
                if p and os.path.isdir(p):
                    return p
            int_dir = activity.getFilesDir()
            if int_dir:
                p = int_dir.getAbsolutePath()
                if p and os.path.isdir(p):
                    return p
    except Exception:
        pass
    try:
        from jnius import autoclass
        PythonService = autoclass("org.kivy.android.PythonService")
        srv = PythonService.mService
        if srv:
            ext_dir = srv.getExternalFilesDir(None)
            if ext_dir:
                p = ext_dir.getAbsolutePath()
                if p and os.path.isdir(p):
                    return p
            int_dir = srv.getFilesDir()
            if int_dir:
                p = int_dir.getAbsolutePath()
                if p and os.path.isdir(p):
                    return p
    except Exception:
        pass
    for p in ("/sdcard/Android/data/org.lotnetwork.lotminer/files", "/data/data/org.lotnetwork.lotminer/files"):
        if os.path.isdir(p):
            return p
    return os.path.abspath(".")

def decode_btc_address_script(addr: str) -> bytes:
    addr = str(addr).strip()
    if addr.startswith("1") or addr.startswith("3"):
        num = 0
        for ch in addr:
            idx = BASE58_ALPHABET.find(ch)
            if idx < 0:
                raise ValueError("Invalid Base58 char")
            num = num * 58 + idx
        raw = num.to_bytes(25, "big")
        if hashlib.sha256(hashlib.sha256(raw[:21]).digest()).digest()[:4] != raw[21:]:
            raise ValueError("Invalid Base58 checksum")
        ver = raw[0]
        h160 = raw[1:21]
        if ver == 0x00:
            return b"\x76\xa9\x14" + h160 + b"\x88\xac"
        if ver == 0x05:
            return b"\xa9\x14" + h160 + b"\x87"
        raise ValueError("Unsupported Base58 version")
    low = addr.lower()
    if low.startswith("bc1"):
        pos = low.rfind("1")
        if pos < 1 or pos + 7 > len(low):
            raise ValueError("Invalid Bech32 length")
        data = [BECH32_CHARSET.find(c) for c in low[pos + 1:]]
        if any(d < 0 for d in data):
            raise ValueError("Invalid Bech32 char")
        vals = data[:-6]
        witver = vals[0]
        acc, bits, out = 0, 0, bytearray()
        for v in vals[1:]:
            acc = (acc << 5) | v
            bits += 5
            while bits >= 8:
                bits -= 8
                out.append((acc >> bits) & 0xFF)
        prog = bytes(out)
        if witver == 0 and len(prog) in (20, 32):
            return bytes([0x00, len(prog)]) + prog
        if witver == 1 and len(prog) == 32:
            return bytes([0x51, 0x20]) + prog
        raise ValueError("Unsupported witness program")
    raise ValueError("Unknown BTC address format")

def _load_native_miner():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(base_dir, "libfastminer.so"),
        os.path.join(os.getcwd(), "libfastminer.so"),
    ]
    try:
        from jnius import autoclass
        for cls_name in ("org.kivy.android.PythonActivity", "org.kivy.android.PythonService"):
            try:
                cls = autoclass(cls_name)
                ctx = getattr(cls, "mActivity", None) or getattr(cls, "mService", None)
                if ctx:
                    nat_dir = ctx.getApplicationInfo().nativeLibraryDir
                    if nat_dir:
                        candidates.insert(0, os.path.join(nat_dir, "libfastminer.so"))
            except Exception:
                pass
    except Exception:
        pass
    candidates.extend(glob.glob("/data/app/**/org.lotnetwork.lotminer*/lib/*/libfastminer.so", recursive=True))
    candidates.extend(glob.glob("/data/data/org.lotnetwork.lotminer/**/libfastminer.so", recursive=True))
    candidates.append("libfastminer.so")
    for path in candidates:
        if path == "libfastminer.so" or os.path.exists(path):
            try:
                lib = ctypes.CDLL(path)
                lib.mine_batch.argtypes = [
                    ctypes.POINTER(ctypes.c_uint8),
                    ctypes.c_uint32,
                    ctypes.c_uint32,
                    ctypes.c_uint64,
                    ctypes.POINTER(ctypes.c_uint32),
                ]
                lib.mine_batch.restype = ctypes.c_uint32
                return lib
            except Exception:
                pass
    return None

NATIVE_LIB = _load_native_miner()

def nbits_to_target(nbits_hex: str) -> int:
    b = bytes.fromhex(nbits_hex)
    exp = b[0]
    mant = int.from_bytes(b[1:4], "big")
    if exp <= 3:
        return mant >> (8 * (3 - exp))
    return mant << (8 * (exp - 3))

def diff_to_target(diff: float) -> int:
    if diff <= 0:
        diff = 1.0
    max_t = 0x00000000FFFF0000000000000000000000000000000000000000000000000000
    return int(max_t / diff)

def target_to_diff(target_int: int) -> float:
    if target_int <= 0:
        return 0.0
    max_t = 0x00000000FFFF0000000000000000000000000000000000000000000000000000
    return max_t / float(target_int)

def format_diff(diff: float) -> str:
    if diff <= 0:
        return "0.0"
    if diff >= 1e12:
        return f"{diff / 1e12:.2f}T"
    if diff >= 1e9:
        return f"{diff / 1e9:.2f}G"
    if diff >= 1e6:
        return f"{diff / 1e6:.2f}M"
    if diff >= 1e3:
        return f"{diff / 1e3:.2f}K"
    return f"{diff:.2f}"

def get_android_battery_info() -> tuple[float, int, bool]:
    try:
        from jnius import autoclass
        Intent = autoclass("android.content.Intent")
        IntentFilter = autoclass("android.content.IntentFilter")
        BatteryManager = autoclass("android.os.BatteryManager")
        ctx = None
        for cls_name in ("org.kivy.android.PythonService", "org.kivy.android.PythonActivity"):
            try:
                cls = autoclass(cls_name)
                ctx = getattr(cls, "mService", None) or getattr(cls, "mActivity", None)
                if ctx:
                    break
            except Exception:
                pass
        if ctx:
            ifilter = IntentFilter(Intent.ACTION_BATTERY_CHANGED)
            bstatus = ctx.registerReceiver(None, ifilter)
            if bstatus:
                temp_raw = bstatus.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, 0)
                level = bstatus.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
                scale = bstatus.getIntExtra(BatteryManager.EXTRA_SCALE, 100)
                status = bstatus.getIntExtra(BatteryManager.EXTRA_STATUS, -1)
                plugged = bstatus.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0)
                is_charging = (status == BatteryManager.BATTERY_STATUS_CHARGING or status == BatteryManager.BATTERY_STATUS_FULL or plugged > 0)
                pct = int(level * 100 / scale) if (level >= 0 and scale > 0) else 100
                return round(temp_raw / 10.0, 1), pct, is_charging
    except Exception:
        pass
    try:
        for base in ("/sys/class/power_supply/battery", "/sys/class/power_supply/bms"):
            t_path = os.path.join(base, "temp")
            if os.path.exists(t_path):
                with open(t_path, "r") as f:
                    val = float(f.read().strip())
                temp_c = val / 10.0 if val > 100 else val
                c_path = os.path.join(base, "capacity")
                pct = 100
                if os.path.exists(c_path):
                    with open(c_path, "r") as f:
                        pct = int(f.read().strip())
                return round(temp_c, 1), pct, False
    except Exception:
        pass
    return 0.0, 100, False


class MinerEngine:
    def __init__(self, data_dir=None, client_tag="NerdMinerV2", start_p2p=True):
        if data_dir is None:
            data_dir = get_android_data_dir()
        os.makedirs(data_dir, exist_ok=True)
        self.p2p = MobileP2PNode(data_dir=data_dir)
        if start_p2p:
            start_mobile_p2p_server(self.p2p, port=8545)
        self.client_tag = client_tag
        self.running = False
        self.wallet = ""
        self.active_cores = 4
        self.effective_cores = 4
        self.thermal_mode = "ECO"
        self.preferred_pool = "AUTO"
        self.thermal_throttled = False
        self.bat_temp = 0.0
        self.bat_pct = 100
        self.bat_charging = False
        self.start_ts = 0.0
        self.best_diff = 0.0
        self.hashes = 0
        self.tickets_sent = 0
        self.pool_shares_sent = 0
        self.btc_blocks_found = 0
        self.khs = 0.0
        self.ticket_ready = False
        self.active_pool = "ОЖИДАНИЕ"
        self.log_text = "BLT в режиме ожидания. Подайте питание."
        self.lock = threading.Lock()
        self.job_lock = threading.Lock()
        self.current_job = None
        self.pool_diff = 1.0
        self.extranonce1 = ""
        self.extranonce2_size = 4
        self.version_mask = 0
        self.stratum_sock = None
        self.pool_idx = 0
        self.force_switch_pool = False
        self.submit_id = 100
        self.recent_submits = set()
        self.sorted_pools = list(SOLO_POOLS)
        self.pool_fail_counts = {}
        self.last_best_diff_saved = 0.0
        self._load_miner_persist(data_dir)
        self._p_file = os.path.join(data_dir, "miner_persist.json")

    def _load_miner_persist(self, data_dir):
        p_file = os.path.join(data_dir, "miner_persist.json")
        try:
            if os.path.exists(p_file):
                with open(p_file, "r", encoding="utf-8") as f:
                    d = json.load(f)
                self.best_diff = float(d.get("best_diff", 0.0))
                self.last_best_diff_saved = self.best_diff
                self.pool_shares_sent = int(d.get("pool_shares_sent", 0))
                self.tickets_sent = int(d.get("tickets_sent", 0))
                self.btc_blocks_found = int(d.get("btc_blocks_found", 0))
        except Exception:
            pass

    def _save_miner_persist(self):
        try:
            tmp = self._p_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({
                    "best_diff": self.best_diff,
                    "pool_shares_sent": self.pool_shares_sent,
                    "tickets_sent": self.tickets_sent,
                    "btc_blocks_found": self.btc_blocks_found,
                }, f)
            os.replace(tmp, self._p_file)
            self.last_best_diff_saved = self.best_diff
        except Exception:
            pass

    def _rank_pools_by_latency(self):
        results = []
        for host, port in SOLO_POOLS:
            try:
                t0 = time.monotonic()
                s = socket.create_connection((host, port), timeout=2.5)
                rtt = time.monotonic() - t0
                s.close()
                results.append((rtt, (host, port)))
            except Exception:
                results.append((99.0, (host, port)))
        results.sort(key=lambda x: x[0])
        self.sorted_pools = [p for _, p in results]

    def set_thermal_mode(self, mode: str):
        self.thermal_mode = "FARM" if str(mode).upper() == "FARM" else "ECO"

    def set_preferred_pool(self, pool_str: str):
        self.preferred_pool = str(pool_str).strip() or "AUTO"
        if self.running:
            self.force_switch_pool = True
            try:
                if self.stratum_sock:
                    self.stratum_sock.close()
            except Exception:
                pass

    def _build_ordered_pool_list(self):
        base_list = list(self.sorted_pools) if self.sorted_pools else list(SOLO_POOLS)
        if self.preferred_pool and self.preferred_pool != "AUTO" and ":" in self.preferred_pool:
            try:
                p_host, p_port_s = self.preferred_pool.split(":", 1)
                target = (p_host.strip(), int(p_port_s.strip()))
                rest = [p for p in base_list if p != target]
                return [target] + rest
            except Exception:
                pass
        return base_list

    def _next_pool_endpoint(self):
        ordered = self._build_ordered_pool_list()
        now = time.time()
        for offset in range(len(ordered)):
            idx = (self.pool_idx + offset) % len(ordered)
            ep = ordered[idx]
            fails, retry_after = self.pool_fail_counts.get(ep, (0, 0.0))
            if now >= retry_after:
                self.pool_idx = idx
                return ep
        ep = ordered[self.pool_idx % len(ordered)]
        return ep

    def _record_pool_result(self, ep, success: bool):
        if success:
            self.pool_fail_counts.pop(ep, None)
        else:
            fails, _ = self.pool_fail_counts.get(ep, (0, 0.0))
            fails += 1
            backoff = min(300.0, 10.0 * (2 ** min(fails - 1, 5)))
            self.pool_fail_counts[ep] = (fails, time.time() + backoff)

    def start_mining(self, wallet: str, cores: int, thermal_mode: str = "ECO", preferred_pool: str = "AUTO"):
        if self.running:
            return
        self.wallet = wallet.strip()
        self.active_cores = max(1, min(8, int(cores)))
        self.effective_cores = self.active_cores
        self.thermal_mode = "FARM" if str(thermal_mode).upper() == "FARM" else "ECO"
        self.preferred_pool = str(preferred_pool).strip() or "AUTO"
        self.running = True
        self.start_ts = time.time()
        self.hashes = 0
        self.ticket_ready = False
        self.active_pool = "ПОИСК ПУЛА..."
        arm_tag = "ARM-C" if NATIVE_LIB else "PY-FALLBACK"
        self.log_text = f"Замер пинга пулов ({self.active_cores} яд. | {self.thermal_mode} | {arm_tag})..."
        threading.Thread(target=self._stratum_loop, daemon=True).start()
        threading.Thread(target=self._speed_loop, daemon=True).start()
        for idx in range(self.active_cores):
            threading.Thread(target=self._hash_worker, args=(idx,), daemon=True).start()

    def stop_mining(self):
        self.running = False
        self.active_pool = "ОСТАНОВЛЕН"
        self.log_text = "Питание чипа снято."
        self._save_miner_persist()
        try:
            if self.stratum_sock:
                self.stratum_sock.close()
        except Exception:
            pass

    def switch_next_pool(self):
        if not self.running:
            return
        self.pool_idx = (self.pool_idx + 1) % len(SOLO_POOLS)
        self.force_switch_pool = True
        self.log_text = "Переключение на следующий соло-пул..."
        try:
            if self.stratum_sock:
                self.stratum_sock.close()
        except Exception:
            pass

    def _send_json(self, sock, obj):
        sock.sendall((json.dumps(obj) + "\n").encode("utf-8"))


    def _stratum_loop(self):
        self._rank_pools_by_latency()
        if self.preferred_pool and self.preferred_pool != "AUTO":
            self.pool_idx = 0
        while self.running:
            ep = self._next_pool_endpoint()
            host, port = ep
            self.force_switch_pool = False
            try:
                self.active_pool = f"ПОДКЛ. {host[:14]}"
                sock = socket.create_connection((host, port), timeout=10)
                sock.settimeout(45)
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                except Exception:
                    pass
                self.stratum_sock = sock
                self._send_json(sock, {"id": 1, "method": "mining.configure", "params": [["version-rolling"], {"version-rolling.mask": "1fffe000"}]})
                self._send_json(sock, {"id": 2, "method": "mining.subscribe", "params": [f"{self.client_tag}/1.0.0"]})
                self._send_json(sock, {"id": 3, "method": "mining.authorize", "params": [f"{self.wallet}.android", "x"]})
                buf = ""
                authorized = False
                while self.running and not self.force_switch_pool:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    buf += chunk.decode("utf-8", errors="ignore")
                    while "\n" in buf:
                        line, buf = buf.split("\n", 1)
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            msg = json.loads(line)
                        except Exception:
                            continue
                        method = msg.get("method")
                        msg_id = msg.get("id")
                        if msg_id == 1 and isinstance(msg.get("result"), dict):
                            mask_hex = msg["result"].get("version-rolling.mask", "0")
                            try:
                                self.version_mask = int(mask_hex, 16)
                            except Exception:
                                self.version_mask = 0
                        elif msg_id == 2 and isinstance(msg.get("result"), list):
                            res = msg["result"]
                            if len(res) >= 3:
                                self.extranonce1 = str(res[1])
                                self.extranonce2_size = int(res[2])
                        elif msg_id == 3:
                            if msg.get("result") is True:
                                authorized = True
                                self._record_pool_result(ep, True)
                                self.active_pool = f"{host}:{port}"
                                self.log_text = f"В сети пула {host}:{port} • Шара для BTC + BLT"
                            else:
                                err = msg.get("error")
                                self.log_text = f"Отказ пула {host}: {err}"
                                self.force_switch_pool = True
                        elif msg_id in self.recent_submits:
                            self.recent_submits.discard(msg_id)
                            if msg.get("result") is True:
                                self.log_text = f"Пул {host} принял шару! (Всего: {self.pool_shares_sent})"
                            else:
                                err = msg.get("error")
                                self.log_text = f"Пул {host} отклонил шару: {err}"
                        elif method == "mining.set_difficulty":
                            params = msg.get("params", [])
                            if params:
                                self.pool_diff = float(params[0])
                        elif method == "mining.notify":
                            p = msg.get("params", [])
                            if len(p) >= 8:
                                clean_flag = bool(p[8]) if len(p) > 8 else False
                                new_prev = str(p[1])
                                with self.job_lock:
                                    old_prev = self.current_job["prevhash"] if self.current_job else ""
                                    self.current_job = {
                                        "job_id": str(p[0]),
                                        "prevhash": new_prev,
                                        "coinb1": str(p[2]),
                                        "coinb2": str(p[3]),
                                        "merkle": list(p[4]),
                                        "version": str(p[5]),
                                        "nbits": str(p[6]),
                                        "ntime": str(p[7]),
                                        "clean": clean_flag,
                                    }
                                if clean_flag and new_prev and new_prev != old_prev:
                                    try:
                                        btc_h_hex = stratum_prevhash_to_btc_hash(new_prev)
                                        threading.Thread(
                                            target=self.p2p.on_stratum_new_block,
                                            args=(btc_h_hex,),
                                            daemon=True,
                                        ).start()
                                    except Exception:
                                        pass
                                if authorized:
                                    self.active_pool = f"{host}:{port}"
                try:
                    sock.close()
                except Exception:
                    pass
                if self.running and not self.force_switch_pool:
                    self._record_pool_result(ep, False)
                    self.pool_idx = (self.pool_idx + 1) % len(SOLO_POOLS)
                    self.log_text = f"Обрыв связи с {host}, переход на резервный пул..."
                    time.sleep(2.0)
            except Exception:
                self._record_pool_result(ep, False)
                self.pool_idx = (self.pool_idx + 1) % len(SOLO_POOLS)
                if self.running:
                    self.log_text = f"Пул {host} недоступен, пробую следующий..."
                    time.sleep(2.0)


    def _build_header(self, job, enonce2_hex, vmask_bits):
        coinbase_hex = job["coinb1"] + self.extranonce1 + enonce2_hex + job["coinb2"]
        merkle = dsha(bytes.fromhex(coinbase_hex))
        for branch_hex in job["merkle"]:
            merkle = dsha(merkle + bytes.fromhex(branch_hex))
        ver_int = int(job["version"], 16)
        if self.version_mask:
            ver_int = (ver_int & ~self.version_mask) | (vmask_bits & self.version_mask)
        ver_le = struct.pack("<I", ver_int)
        prev_words = bytes.fromhex(job["prevhash"])
        prev_le = b"".join(prev_words[i:i + 4][::-1] for i in range(0, len(prev_words), 4))
        ntime_le = bytes.fromhex(job["ntime"])[::-1]
        nbits_le = bytes.fromhex(job["nbits"])[::-1]
        return ver_le + prev_le + merkle + ntime_le + nbits_le

    def _submit_to_pool(self, job_id, enonce2_hex, ntime_hex, nonce_int, vmask_bits):
        try:
            if not self.stratum_sock:
                return
            nonce_hex = f"{nonce_int:08x}"
            self.submit_id += 1
            sid = self.submit_id
            self.recent_submits.add(sid)
            if len(self.recent_submits) > 200:
                self.recent_submits.clear()
            params = [f"{self.wallet}.android", job_id, enonce2_hex, ntime_hex, nonce_hex]
            if self.version_mask:
                params.append(f"{vmask_bits & self.version_mask:08x}")
            self._send_json(self.stratum_sock, {"id": sid, "method": "mining.submit", "params": params})
        except Exception:
            pass

    def _hash_worker(self, core_idx: int):
        en2_counter = random.randint(1, 0x7FFFFFFF)
        batch_size = 65536 if NATIVE_LIB else 1024
        found_c = ctypes.c_uint32(0)
        while self.running:
            if self.thermal_throttled or core_idx >= self.effective_cores:
                time.sleep(0.5)
                continue
            with self.job_lock:
                job = dict(self.current_job) if self.current_job else None
            if not job or not self.extranonce1:
                time.sleep(0.15)
                continue
            en2_counter = (en2_counter + 1) & 0xFFFFFFFF
            en2_hex = en2_counter.to_bytes(self.extranonce2_size, "big").hex()
            vmask_bits = random.getrandbits(32) if self.version_mask else 0
            try:
                hdr76 = self._build_header(job, en2_hex, vmask_bits)
            except Exception:
                time.sleep(0.1)
                continue
            p_diff = max(0.0001, self.pool_diff)
            pool_target = diff_to_target(p_diff)
            btc_target = nbits_to_target(job["nbits"])
            max_target = max(LOT_TICKET_TARGET, pool_target, btc_target)
            thresh_hi64 = max_target >> 192
            start_nonce = random.randint(0, 0xFFFFFFFF - batch_size)
            if NATIVE_LIB:
                c_hdr = (ctypes.c_uint8 * 76).from_buffer_copy(hdr76)
                checked = 0
                while checked < 262144 and self.running and not self.thermal_throttled and core_idx < self.effective_cores:
                    if self.current_job and self.current_job["job_id"] != job["job_id"]:
                        break
                    cur_start = (start_nonce + checked) & 0xFFFFFFFF
                    hit_offset = NATIVE_LIB.mine_batch(c_hdr, cur_start, batch_size, thresh_hi64, ctypes.byref(found_c))
                    step_cnt = hit_offset if hit_offset > 0 else batch_size
                    with self.lock:
                        self.hashes += step_cnt
                    if hit_offset > 0:
                        win_nonce = found_c.value
                        full_hdr = hdr76 + struct.pack("<I", win_nonce)
                        pow_int = int.from_bytes(dsha(full_hdr)[::-1], "big")
                        self._on_candidate_found(job, en2_hex, win_nonce, vmask_bits, full_hdr, pow_int, pool_target, btc_target)
                    checked += step_cnt
                time.sleep(0.001)
            else:
                for i in range(batch_size):
                    if not self.running or self.thermal_throttled or core_idx >= self.effective_cores:
                        break
                    if self.current_job and self.current_job["job_id"] != job["job_id"]:
                        break
                    n = (start_nonce + i) & 0xFFFFFFFF
                    full_hdr = hdr76 + struct.pack("<I", n)
                    pow_int = int.from_bytes(dsha(full_hdr)[::-1], "big")
                    with self.lock:
                        self.hashes += 1
                    if pow_int <= max_target:
                        self._on_candidate_found(job, en2_hex, n, vmask_bits, full_hdr, pow_int, pool_target, btc_target)
                time.sleep(0.01)

    def _on_candidate_found(self, job, en2_hex, nonce_int, vmask_bits, full_hdr, pow_int, pool_target, btc_target):
        share_diff = target_to_diff(pow_int)
        need_save = False
        if share_diff > self.best_diff:
            self.best_diff = share_diff
            if self.best_diff > self.last_best_diff_saved * 1.15:
                need_save = True
        if pow_int <= pool_target:
            with self.lock:
                self.pool_shares_sent += 1
            self._submit_to_pool(job["job_id"], en2_hex, job["ntime"], nonce_int, vmask_bits)
            need_save = True
        if pow_int <= btc_target:
            with self.lock:
                self.btc_blocks_found += 1
            self.log_text = "СОЛО-БЛОК BITCOIN НАЙДЕН! Награда отправлена пулом!"
            need_save = True
        if pow_int <= LOT_TICKET_TARGET:
            ok, msg = self.p2p.submit_share(self.wallet, full_hdr.hex(), broadcast=True)
            if ok:
                with self.lock:
                    self.tickets_sent += 1
                    self.ticket_ready = True
                self.log_text = f"Билет BLT пойман (diff {format_diff(share_diff)}) • {msg}"
                need_save = True
        if need_save:
            self._save_miner_persist()

    def _speed_loop(self):
        tick = 0
        while self.running:
            time.sleep(1.0)
            tick += 1
            with self.lock:
                h = self.hashes
                self.hashes = 0
            inst_khs = h / 1000.0
            self.khs = inst_khs if self.khs <= 0 else (self.khs * 0.65 + inst_khs * 0.35)
            if tick % 3 == 0:
                t_c, pct, chg = get_android_battery_info()
                self.bat_temp = t_c
                self.bat_pct = pct
                self.bat_charging = chg
                if self.thermal_mode == "FARM":
                    if t_c >= 48.0:
                        self.thermal_throttled = True
                        self.effective_cores = 0
                        self.log_text = f"ФЕРМА ПАУЗА: перегрев АКБ {t_c}°C (остывание до 43°C)"
                    elif t_c >= 44.0 and not self.thermal_throttled:
                        self.effective_cores = max(1, self.active_cores // 2)
                    elif self.thermal_throttled and t_c <= 43.0:
                        self.thermal_throttled = False
                        self.effective_cores = self.active_cores
                        self.log_text = f"ФЕРМА: температура в норме ({t_c}°C), все ядра в работе"
                    elif not self.thermal_throttled:
                        self.effective_cores = self.active_cores
                else:
                    if t_c >= 41.0 or (pct <= 20 and not chg):
                        self.thermal_throttled = True
                        self.effective_cores = 0
                        why = f"нагрев АКБ {t_c}°C" if t_c >= 41.0 else f"заряд АКБ {pct}%"
                        self.log_text = f"ПАУЗА ECO: {why} (защита смартфона)"
                    elif t_c >= 38.0 and not self.thermal_throttled:
                        self.effective_cores = max(1, self.active_cores // 2)
                    elif self.thermal_throttled and t_c <= 37.0 and (pct > 22 or chg):
                        self.thermal_throttled = False
                        self.effective_cores = self.active_cores
                        self.log_text = f"ECO: чип восстановлен ({t_c}°C, АКБ {pct}%)"
                    elif not self.thermal_throttled:
                        self.effective_cores = self.active_cores

    def get_stats(self) -> dict:
        with self.p2p.lock:
            acc = self.p2p.accounts.get(self.wallet, {})
            won = round(int(acc.get("balance", "0")) / DECIMALS, 4)
            luck = acc.get("luck_multiplier", 1.0)
            in_pot = self.wallet in self.p2p.current_pot
            peers_cnt = len(self.p2p.active_peers)
            relays_cnt = len(self.p2p.active_relays)
            pot_cnt = len(self.p2p.current_pot)
            lot_h = self.p2p.lot_height
            btc_h = self.p2p.last_btc_height
            active_peers_list = sorted(list(self.p2p.active_peers))
            active_relays_list = []
            for ep in sorted(list(self.p2p.active_relays)):
                rtt = self.p2p.relays.get(ep, {}).get("rtt", 0.0)
                active_relays_list.append(f"{ep} ({int(rtt)} мс)" if 0 < rtt < 9000 else ep)
            recent_tickets_list = list(self.p2p.recent_tickets[:6])
        if not self.running:
            prog = 0.0
        elif in_pot or self.ticket_ready:
            prog = 1.0
        else:
            prog = min(0.95, (time.time() - self.start_ts) / 25.0)
        return {
            "running": self.running,
            "wallet": self.wallet,
            "active_cores": self.active_cores,
            "effective_cores": self.effective_cores,
            "thermal_mode": self.thermal_mode,
            "preferred_pool": self.preferred_pool,
            "khs": round(self.khs, 2),
            "tickets_sent": self.tickets_sent,
            "pool_shares_sent": self.pool_shares_sent,
            "btc_blocks_found": self.btc_blocks_found,
            "won_lot": won,
            "luck": luck,
            "in_pot": in_pot,
            "peers_cnt": peers_cnt,
            "relays_cnt": relays_cnt,
            "pot_cnt": pot_cnt,
            "lot_height": lot_h,
            "btc_height": btc_h,
            "active_peers": active_peers_list,
            "active_relays": active_relays_list,
            "recent_tickets": recent_tickets_list,
            "best_diff": self.best_diff,
            "best_diff_fmt": format_diff(self.best_diff),
            "uptime_sec": int(time.time() - self.start_ts) if self.running else 0,
            "bat_temp": self.bat_temp,
            "bat_pct": self.bat_pct,
            "active_pool": self.active_pool,
            "log_text": self.log_text,
            "prog": prog,
            "ticket_ready": in_pot or self.ticket_ready,
            "native_arm": bool(NATIVE_LIB),
        }

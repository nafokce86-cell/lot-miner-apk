import ctypes
import hashlib
import json
import os
import random
import socket
import struct
import threading
import time

from lot_p2p import MobileP2PNode, start_mobile_p2p_server, broadcast_gossip

POOLS = [("public-pool.io", 21496), ("solo.ckpool.org", 3333)]
dsha = lambda b: hashlib.sha256(hashlib.sha256(b).digest()).digest()

def get_shared_data_dir():
    base = os.path.abspath(".")
    os.makedirs(base, exist_ok=True)
    return base

def swap32_hex(h: str) -> bytes:
    b = bytes.fromhex(h)
    return b"".join(b[i:i+4][::-1] for i in range(0, len(b), 4))

def nbits_to_target(nbits_hex: str) -> int:
    b = bytes.fromhex(nbits_hex)
    return int.from_bytes(b[1:], "big") * (1 << (8 * (b[0] - 3)))

class BackgroundMinerEngine:
    def __init__(self, data_dir=None):
        self.data_dir = data_dir or get_shared_data_dir()
        os.makedirs(self.data_dir, exist_ok=True)
        self.cfg_file = os.path.join(self.data_dir, "lot_cfg.json")
        self.stats_file = os.path.join(self.data_dir, "lot_miner_stats.json")
        self.cmd_file = os.path.join(self.data_dir, "lot_miner_cmd.json")

        self.running = False
        self.wallet = ""
        self.active_cores = 4
        self.tickets_sent = 0
        self.shares_found = 0
        self.btc_blocks_found = 0
        self.total_hashes = 0
        self.current_khs = 0.0
        self.log_text = "Контроллер в режиме ожидания. Подайте питание."
        self.prog = 0.0
        self.ticket_ready = False

        self.hash_lock = threading.Lock()
        self.current_job = None
        self.job_version = 0
        self.en1 = ""
        self.en2_size = 4
        self.pool_sock = None
        self.last_ticket_prevhash = ""

        self.c_miner = self._load_c_miner()
        self._load_saved_state()

        self.p2p = MobileP2PNode(data_dir=self.data_dir)
        start_mobile_p2p_server(self.p2p, port=8545)

    def _load_c_miner(self):
        try:
            from jnius import autoclass
            try:
                PythonService = autoclass("org.kivy.android.PythonService")
                lib_dir = PythonService.mService.getApplicationInfo().nativeLibraryDir
            except Exception:
                PythonActivity = autoclass("org.kivy.android.PythonActivity")
                lib_dir = PythonActivity.mActivity.getApplicationInfo().nativeLibraryDir
            so_path = os.path.join(lib_dir, "libfast_miner.so")
            lib = ctypes.CDLL(so_path)
            lib.mine_batch.argtypes = [
                ctypes.c_char_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.POINTER(ctypes.c_uint32),
            ]
            lib.mine_batch.restype = ctypes.c_uint32
            return lib
        except Exception:
            return None

    def _load_saved_state(self):
        try:
            if os.path.exists(self.stats_file):
                with open(self.stats_file, "r", encoding="utf-8") as f:
                    st = json.load(f)
                self.tickets_sent = int(st.get("tickets_sent", 0))
                self.shares_found = int(st.get("shares_found", 0))
                self.btc_blocks_found = int(st.get("btc_blocks_found", 0))
                self.last_ticket_prevhash = st.get("last_ticket_prevhash", "")
        except Exception:
            pass

    def save_stats(self):
        try:
            with self.p2p.lock:
                peers_cnt = len(self.p2p.active_peers)
                lot_h = self.p2p.lot_height
                acc = self.p2p.accounts.get(self.wallet)
                won_lot = round(int(acc.get("balance", "0")) / (10**18), 4) if acc else 0

            data = {
                "running": self.running,
                "wallet": self.wallet,
                "active_cores": self.active_cores,
                "khs": self.current_khs,
                "tickets_sent": self.tickets_sent,
                "shares_found": self.shares_found,
                "btc_blocks_found": self.btc_blocks_found,
                "won_lot": won_lot,
                "peers_cnt": peers_cnt,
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

    def start_mining(self, wallet, cores=4):
        if self.running:
            return
        self.wallet = wallet
        self.active_cores = cores
        self.running = True
        self.log_text = f"Питание подано на чип ({cores} яд.)..."
        self.save_stats()
        threading.Thread(target=self.pool_reader_loop, daemon=True).start()
        for tid in range(self.active_cores):
            threading.Thread(target=self.hash_worker_loop, args=(tid,), daemon=True).start()

    def stop_mining(self):
        self.running = False
        self.current_khs = 0.0
        self.prog = 0.0
        self.ticket_ready = False
        self.log_text = "Питание отключено. Чип остановлен."
        if self.pool_sock:
            try:
                self.pool_sock.close()
            except Exception:
                pass
        self.save_stats()

    def connect_pool(self):
        for host, port in POOLS:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(8)
                s.connect((host, port))
                s.settimeout(0.25)
                return s, host
            except Exception:
                continue
        return None, ""

    def pool_reader_loop(self):
        t0 = time.time()
        last_hashes = 0
        while self.running:
            p_sock, host = self.connect_pool()
            if not p_sock:
                self.current_khs = 0.0
                self.log_text = "Шлюз BTC недоступен, повтор через 15 сек..."
                self.save_stats()
                for _ in range(15):
                    if not self.running:
                        return
                    time.sleep(1)
                continue

            self.pool_sock = p_sock
            eng = "ARMv8 Crypto" if self.c_miner else "Python"
            self.log_text = f"Канал {host} | {eng} ({self.active_cores} яд.)"
            self.prog = 0.05
            self.save_stats()
            try:
                p_sock.sendall(b'{"id":1,"method":"mining.subscribe","params":["LOT_Chip_BG/3.1"]}\n')
                p_sock.sendall(f'{{"id":2,"method":"mining.authorize","params":["{self.wallet}","x"]}}\n'.encode())
            except Exception:
                continue

            buf = ""
            while self.running:
                now = time.time()
                if now - t0 >= 1.5:
                    with self.hash_lock:
                        cur_h = self.total_hashes
                    kh = ((cur_h - last_hashes) / (now - t0)) / 1000.0
                    last_hashes = cur_h
                    t0 = now
                    self.current_khs = kh
                    job = self.current_job
                    self.ticket_ready = bool(job and job[1] == self.last_ticket_prevhash)
                    self.prog = 1.0 if self.ticket_ready else min(0.95, (cur_h % 2_000_000) / 2_000_000.0)
                    self.save_stats()
                try:
                    raw = p_sock.recv(4096).decode("utf-8", errors="ignore")
                    if not raw:
                        break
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
                    if msg.get("id") == 1 and msg.get("result"):
                        self.en1, self.en2_size = msg["result"][1], msg["result"][2]
                    elif msg.get("method") == "mining.notify":
                        self.current_job = msg["params"]
                        self.job_version += 1
                        if self.current_job[1] != self.last_ticket_prevhash:
                            self.log_text = "Новый блок BTC! Чип вычисляет сигнатуру..."
                            self.prog = 0.08
                            self.save_stats()
            try:
                p_sock.close()
            except Exception:
                pass

    def hash_worker_loop(self, tid):
        local_ver = -1
        prefix = b""
        btc_target = 0
        job_id = prevhash = en2 = ntime = ""
        nonce = tid * 500_000_000
        found_c = ctypes.c_uint32(0)

        while self.running:
            job = self.current_job
            if not job or not self.en1:
                time.sleep(0.05)
                continue

            if self.job_version != local_ver:
                local_ver = self.job_version
                job_id, prevhash, cb1, cb2, branches, ver, nbits, ntime, _ = job
                btc_target = nbits_to_target(nbits)
                en2 = f"{random.randint(0, 0xffffffff):08x}"[:self.en2_size * 2].ljust(self.en2_size * 2, "0")
                merkle = dsha(bytes.fromhex(cb1 + self.en1 + en2 + cb2))
                for b in branches:
                    merkle = dsha(merkle + bytes.fromhex(b))
                prefix = bytes.fromhex(ver)[::-1] + swap32_hex(prevhash) + merkle + bytes.fromhex(ntime)[::-1] + bytes.fromhex(nbits)[::-1]
                nonce = tid * 500_000_000

            if self.c_miner:
                batch = 1000000
                found_c.value = 0
                step = self.c_miner.mine_batch(prefix, nonce, batch, ctypes.byref(found_c))
                if step > 0:
                    win_nonce = found_c.value
                    header = prefix + struct.pack("<I", win_nonce)
                    h = dsha(header)[::-1]
                    self.shares_found += 1
                    if int.from_bytes(h, "big") <= btc_target and self.pool_sock:
                        try:
                            n_hex = struct.pack("<I", win_nonce).hex()
                            sub = json.dumps({"id": 4, "method": "mining.submit", "params": [self.wallet, job_id, en2, ntime, n_hex]}) + "\n"
                            self.pool_sock.sendall(sub.encode())
                            self.btc_blocks_found += 1
                            self.log_text = "БЛОК BITCOIN ДОБЫТ! Сигнатура принята пулом!"
                        except Exception:
                            pass
                    if prevhash != self.last_ticket_prevhash:
                        self.last_ticket_prevhash = prevhash
                        ok, ans = self.p2p.submit_share(self.wallet, header.hex(), broadcast=True)
                        if ok:
                            self.tickets_sent += 1
                        self.log_text = f"Чип подписал билет ({ans})"
                        self.prog = 1.0
                        self.ticket_ready = True
                    self.save_stats()
                    nonce = (win_nonce + 1) & 0xffffffff
                    with self.hash_lock:
                        self.total_hashes += step
                else:
                    nonce = (nonce + batch) & 0xffffffff
                    with self.hash_lock:
                        self.total_hashes += batch
                time.sleep(0.0001)
            else:
                for _ in range(15000):
                    if not self.running or self.job_version != local_ver:
                        break
                    nonce = (nonce + 1) & 0xffffffff
                    header = prefix + struct.pack("<I", nonce)
                    h = dsha(header)[::-1]
                    if h[0] == 0 and h[1] == 0 and h[2] < 16:
                        self.shares_found += 1
                        if prevhash != self.last_ticket_prevhash:
                            self.last_ticket_prevhash = prevhash
                            ok, ans = self.p2p.submit_share(self.wallet, header.hex(), broadcast=True)
                            if ok:
                                self.tickets_sent += 1
                            self.log_text = f"Чип подписал билет ({ans})"
                            self.prog = 1.0
                            self.ticket_ready = True
                        self.save_stats()
                with self.hash_lock:
                    self.total_hashes += 15000
                time.sleep(0.001)

def run_foreground():
    data_dir = get_shared_data_dir()
    notif_builder = None
    notif_manager = None
    try:
        from jnius import autoclass
        PythonService = autoclass("org.kivy.android.PythonService")
        service = PythonService.mService
        service.setAutoRestartService(True)

        Context = autoclass("android.content.Context")
        Build = autoclass("android.os.Build")
        NotificationBuilder = autoclass("android.app.Notification$Builder")

        channel_id = "lot_miner_fg"
        notif_manager = service.getSystemService(Context.NOTIFICATION_SERVICE)
        if Build.VERSION.SDK_INT >= 26:
            NotificationChannel = autoclass("android.app.NotificationChannel")
            NotificationManager = autoclass("android.app.NotificationManager")
            chan = NotificationChannel(channel_id, "LOT P2P Node", NotificationManager.IMPORTANCE_LOW)
            notif_manager.createNotificationChannel(chan)
            notif_builder = NotificationBuilder(service, channel_id)
        else:
            notif_builder = NotificationBuilder(service)

        notif_builder.setContentTitle("LOT P2P-узел активен")
        notif_builder.setContentText("Фоновый майнинг BTC и сеть LOT")
        notif_builder.setSmallIcon(service.getApplicationInfo().icon)
        notif_builder.setOngoing(True)
        notif = notif_builder.build()

        if Build.VERSION.SDK_INT >= 29:
            ServiceInfo = autoclass("android.content.pm.ServiceInfo")
            service.startForeground(1001, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        else:
            service.startForeground(1001, notif)
    except Exception:
        pass

    engine = BackgroundMinerEngine(data_dir=data_dir)

    try:
        if os.path.exists(engine.cfg_file):
            with open(engine.cfg_file, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            if cfg.get("auto_run") and cfg.get("wallet"):
                engine.start_mining(cfg["wallet"], int(cfg.get("cores", 4)))
    except Exception:
        pass

    last_cmd_ts = 0.0
    while True:
        try:
            if os.path.exists(engine.cmd_file):
                with open(engine.cmd_file, "r", encoding="utf-8") as f:
                    cmd = json.load(f)
                ts = float(cmd.get("ts", 0))
                if ts > last_cmd_ts:
                    last_cmd_ts = ts
                    action = cmd.get("action")
                    if action == "start":
                        engine.start_mining(cmd.get("wallet", ""), int(cmd.get("cores", 4)))
                    elif action == "stop":
                        engine.stop_mining()
                    elif action == "add_peer":
                        engine.p2p.add_peer(cmd.get("peer", ""))
                    elif action == "exit":
                        engine.stop_mining()
                        os._exit(0)
        except Exception:
            pass

        if engine.running and engine.wallet:
            broadcast_gossip(engine.p2p, {"type": "ping", "addr": engine.wallet, "khs": engine.current_khs, "device": "Android P2P"})

        engine.save_stats()

        if notif_builder and notif_manager:
            try:
                if engine.running:
                    spd = f"{engine.current_khs/1000.0:.1f} MH/s" if engine.current_khs >= 1000.0 else f"{engine.current_khs:.0f} kH/s"
                    txt = f"{spd} | Шар: {engine.shares_found} | Билетов: {engine.tickets_sent}"
                else:
                    txt = "Ожидание подачи питания в LOT Miner"
                notif_builder.setContentText(txt)
                notif_manager.notify(1001, notif_builder.build())
            except Exception:
                pass

        time.sleep(2.5)

if __name__ == "__main__":
    run_foreground()

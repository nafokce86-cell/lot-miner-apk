import hashlib
import json
import os
import socket
import struct
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CONSENSUS_VERSION = 1
TEST_MODE = True
START_QUORUM = 1 if TEST_MODE else 100
WARMUP_BLOCKS = 0 if TEST_MODE else 288
MIN_SHARES_7D = 1 if TEST_MODE else 144
COOLDOWN_BLOCKS = 3
TOP_WINNER_COOLDOWN_BLOCKS = 4
DECIMALS = 10**18
MAX_SUPPLY = 21_000_000 * DECIMALS
UDP_BEACON_PORT = 8546
PC_SEED_URL = "http://" + "192.168.1.3:8545"
SEED_PEERS = [PC_SEED_URL]
POOLS = [("public-pool.io", 21496), ("solo.ckpool.org", 3333)]
dsha = lambda b: hashlib.sha256(hashlib.sha256(b).digest()).digest()

def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

def swap32_hex(h: str) -> bytes:
    b = bytes.fromhex(h)
    return b"".join(b[i:i+4][::-1] for i in range(0, len(b), 4))

class MobileP2PNode:
    def __init__(self, data_dir="."):
        self.lock = threading.RLock()
        self.state_file = os.path.join(data_dir, "lot_chain_android.json")
        self.unissued_pool = MAX_SUPPLY
        self.total_burned = 0
        self.lot_height = 0
        self.last_btc_height = 0
        self.last_btc_hash = ""
        self.last_lot_hash = "0" * 64
        self.lottery_started = False
        self.accounts = {}
        self.current_pot = {}
        self.recent_tickets = []
        self.recent_shares = []
        self.used_headers = set()
        self.peers = set(SEED_PEERS)
        self.active_peers = set()
        self.is_bridge_leader = False
        self.default_wallet = ""
        self.load_state()

    def export_full_state(self) -> dict:
        with self.lock:
            return {
                "consensus_version": CONSENSUS_VERSION,
                "unissued_pool": str(self.unissued_pool),
                "total_burned": str(self.total_burned),
                "lot_height": self.lot_height,
                "last_btc_height": self.last_btc_height,
                "last_btc_hash": self.last_btc_hash,
                "last_lot_hash": self.last_lot_hash,
                "lottery_started": self.lottery_started,
                "accounts": self.accounts,
                "current_pot": self.current_pot,
                "recent_tickets": self.recent_tickets[:30],
                "recent_shares": self.recent_shares[:20],
                "used_headers": list(self.used_headers)[-3000:],
            }

    def import_full_state(self, data: dict) -> bool:
        if data.get("consensus_version", 1) != CONSENSUS_VERSION:
            return False
        with self.lock:
            remote_h = int(data.get("lot_height", 0))
            if remote_h > self.lot_height or (remote_h == self.lot_height and len(data.get("current_pot", {})) > len(self.current_pot)):
                self.unissued_pool = int(data["unissued_pool"])
                self.total_burned = int(data["total_burned"])
                self.lot_height = remote_h
                self.last_btc_height = data["last_btc_height"]
                self.last_btc_hash = data["last_btc_hash"]
                self.last_lot_hash = data["last_lot_hash"]
                self.lottery_started = data["lottery_started"]
                self.accounts = data["accounts"]
                self.current_pot = data["current_pot"]
                self.recent_tickets = data.get("recent_tickets", [])
                self.recent_shares = data.get("recent_shares", [])
                self.used_headers = set(data.get("used_headers", []))
                self.save_state()
                return True
        return False

    def save_state(self):
        with self.lock:
            try:
                tmp = self.state_file + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(self.export_full_state(), f, ensure_ascii=False)
                os.replace(tmp, self.state_file)
            except Exception:
                pass

    def load_state(self):
        with self.lock:
            if os.path.exists(self.state_file):
                try:
                    with open(self.state_file, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    self.unissued_pool = int(data["unissued_pool"])
                    self.total_burned = int(data["total_burned"])
                    self.lot_height = data["lot_height"]
                    self.last_btc_height = data["last_btc_height"]
                    self.last_btc_hash = data["last_btc_hash"]
                    self.last_lot_hash = data["last_lot_hash"]
                    self.lottery_started = data["lottery_started"]
                    self.accounts = data["accounts"]
                    self.current_pot = data["current_pot"]
                    self.recent_tickets = data.get("recent_tickets", [])
                    self.recent_shares = data.get("recent_shares", [])
                    self.used_headers = set(data.get("used_headers", []))
                except Exception:
                    pass

    def get_account(self, btc_address: str, current_btc_height: int) -> dict:
        if btc_address not in self.accounts:
            self.accounts[btc_address] = {
                "balance": "0",
                "nonce": 0,
                "first_seen_btc": current_btc_height,
                "share_history": [],
                "luck_multiplier": 1.0,
                "cooldown_until_btc": 0,
                "has_received_lot": False,
            }
        return self.accounts[btc_address]

    def fetch_latest_btc_block(self):
        try:
            base = "https://mempool.space" + "/api/blocks/tip/"
            h = int(urllib.request.urlopen(base + "height", timeout=5).read().decode().strip())
            bh = urllib.request.urlopen(base + "hash", timeout=5).read().decode().strip()
            return h, bh
        except Exception:
            with self.lock:
                return self.last_btc_height, self.last_btc_hash

    def submit_share(self, btc_address: str, header_hex: str, broadcast: bool = True) -> tuple[bool, str]:
        btc_address = str(btc_address).strip()
        header_hex = str(header_hex).strip().lower()
        if not (btc_address.startswith("1") or btc_address.startswith("3") or btc_address.startswith("bc1")):
            return False, "Неверный формат BTC-адреса"
        try:
            header_bytes = bytes.fromhex(header_hex)
            if len(header_bytes) != 80:
                return False, "Заголовок должен быть ровно 80 байт"
        except ValueError:
            return False, "Неверный hex-формат заголовка"

        pow_hash = hashlib.sha256(hashlib.sha256(header_bytes).digest()).digest()[::-1]
        if not (pow_hash[0] == 0 and pow_hash[1] == 0 and pow_hash[2] < 16):
            return False, "Отказ: не выполнена сложность SHA-256"

        btc_height, _ = self.fetch_latest_btc_block()
        with self.lock:
            if header_hex in self.used_headers:
                return False, "Эта шара уже использована"
            if self.last_btc_height == 0 and btc_height > 0:
                self.last_btc_height = btc_height
            acc = self.get_account(btc_address, btc_height)
            if btc_height < acc["cooldown_until_btc"]:
                return False, f"Отдых (осталось блоков BTC: {acc['cooldown_until_btc'] - btc_height})"
            if btc_address in self.current_pot:
                return False, "Билет уже в кубышке"

            self.used_headers.add(header_hex)
            share_hash = hashlib.sha256(hashlib.sha256(header_bytes + btc_address.encode()).digest()).hexdigest()
            acc["share_history"].append(btc_height)
            acc["share_history"] = [h for h in acc["share_history"] if btc_height - h <= 1008]

            if (btc_height - acc["first_seen_btc"]) < WARMUP_BLOCKS or len(acc["share_history"]) < MIN_SHARES_7D:
                self.save_state()
                if broadcast:
                    broadcast_gossip(self, {"type": "share", "btc_address": btc_address, "header_hex": header_hex})
                return True, "Шара учтена в стаж"

            self.current_pot[btc_address] = share_hash
            self.save_state()
            if broadcast:
                broadcast_gossip(self, {"type": "share", "btc_address": btc_address, "header_hex": header_hex})
            return True, f"Билет принят в P2P-кубышку ({len(self.current_pot)} уч.)"

    def close_pot(self, btc_height: int, btc_hash: str):
        with self.lock:
            self.lot_height += 1
            self.last_btc_height = btc_height
            self.last_btc_hash = btc_hash
            participants = list(self.current_pot.keys())
            if not self.lottery_started:
                if len(participants) >= START_QUORUM:
                    self.lottery_started = True
                else:
                    self.current_pot.clear()
                    self.save_state()
                    return
            if not participants:
                self.save_state()
                return

            raw_tickets = max(2, len(participants) // 20)
            if self.lot_height < 210_000:
                raw_tickets = min(100, raw_tickets)
            tickets_count = min(len(participants), raw_tickets)

            epoch = self.lot_height // 210_000
            epoch_lot = 5 * (2 ** epoch) if epoch <= 3 else max(1, 40 // (2 ** (epoch - 3)))
            base_reward = min(epoch_lot * DECIMALS, self.unissued_pool)
            step = (2 * base_reward) // (tickets_count * (tickets_count + 1))
            rewards = [step * (i + 1) for i in range(tickets_count)]
            rewards[-1] += base_reward - sum(rewards)

            scored = []
            for addr in participants:
                acc = self.accounts[addr]
                raw = int.from_bytes(hashlib.sha256(f"{btc_hash}:{addr}".encode()).digest(), "big")
                scored.append((raw / acc["luck_multiplier"], addr))
            scored.sort(key=lambda x: x[0])

            winners = {}
            for idx in range(tickets_count):
                _, w_addr = scored[idx]
                tier = tickets_count - idx
                rew = rewards[tier - 1]
                seed = hashlib.sha256(f"{btc_hash}:{tier}".encode()).hexdigest()[:4].upper()
                t_name = f"LOT-{btc_height}-T{tier:02d}-{seed}"
                winners[w_addr] = (t_name, rew, idx == 0)
                self.recent_tickets.insert(0, {
                    "lot_block": self.lot_height, "btc_block": btc_height,
                    "ticket": t_name, "winner": w_addr, "reward": round(rew / DECIMALS, 4)
                })

            for addr in participants:
                acc = self.accounts[addr]
                if addr in winners:
                    _, rew, is_top = winners[addr]
                    cd = TOP_WINNER_COOLDOWN_BLOCKS if is_top else COOLDOWN_BLOCKS
                    acc["balance"] = str(int(acc["balance"]) + rew)
                    self.unissued_pool -= rew
                    acc["has_received_lot"] = True
                    acc["luck_multiplier"] = max(0.0001, round(acc["luck_multiplier"] * 0.5, 4))
                    acc["cooldown_until_btc"] = btc_height + cd
                else:
                    acc["luck_multiplier"] = round(acc["luck_multiplier"] + 0.15, 4)

            merkle = hashlib.sha256("".join(sorted(self.current_pot.values())).encode()).hexdigest()
            self.last_lot_hash = hashlib.sha256(f"{self.last_lot_hash}:{btc_hash}:{merkle}".encode()).hexdigest()
            self.current_pot.clear()
            self.save_state()

def broadcast_gossip(p2p_node, payload: dict):
    my_url = f"http://{get_local_ip()}:8545"
    payload["sender_peer"] = my_url
    payload["consensus_version"] = CONSENSUS_VERSION
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def _send():
        with p2p_node.lock:
            targets = [p for p in p2p_node.peers if p != my_url]
        for peer in targets:
            try:
                req = urllib.request.Request(peer + "/p2p/gossip", data=data, headers={"Content-Type": "application/json"})
                urllib.request.urlopen(req, timeout=2.5)
            except Exception:
                pass

    threading.Thread(target=_send, daemon=True).start()

def build_valid_esp_header(job, en1, en2, ntime, nonce_hex):
    _, prevhash, cb1, cb2, branches, ver, nbits, _, _ = job
    merkle = dsha(bytes.fromhex(cb1 + en1 + en2 + cb2))
    for b in branches:
        merkle = dsha(merkle + bytes.fromhex(b))
    for pv in (swap32_hex(prevhash), bytes.fromhex(prevhash)[::-1]):
        base_prefix = bytes.fromhex(ver)[::-1] + pv + merkle
        for nt in (bytes.fromhex(ntime)[::-1], bytes.fromhex(ntime)):
            for nc in (bytes.fromhex(nonce_hex)[::-1], bytes.fromhex(nonce_hex)):
                hdr = base_prefix + nt + bytes.fromhex(nbits)[::-1] + nc
                if len(hdr) == 80:
                    h = dsha(hdr)[::-1]
                    if h[0] == 0 and h[1] == 0 and h[2] < 16:
                        return hdr.hex()
    return ""

def start_mobile_esp_bridge(p2p_node, port=3333):
    try:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("0.0.0.0", port))
        srv.listen(10)
    except Exception:
        return

    def handle_esp(c_sock):
        if not p2p_node.is_bridge_leader:
            c_sock.close()
            return
        p_sock = None
        for host, p_port in POOLS:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(8)
                s.connect((host, p_port))
                s.settimeout(None)
                p_sock = s
                break
            except Exception:
                continue
        if not p_sock:
            c_sock.close()
            return

        w_addr = p2p_node.default_wallet
        session = {"en1": "", "jobs": {}}

        def to_pool():
            nonlocal w_addr
            buf = ""
            try:
                while p2p_node.is_bridge_leader:
                    data = c_sock.recv(4096)
                    if not data:
                        break
                    buf += data.decode("utf-8", errors="ignore")
                    while "\n" in buf:
                        line, buf = buf.split("\n", 1)
                        if not line.strip():
                            continue
                        try:
                            msg = json.loads(line)
                            if msg.get("method") == "mining.authorize" and msg.get("params"):
                                w_addr = msg["params"][0].split(".")[0]
                                p_sock.sendall((line + "\n").encode("utf-8"))
                            elif msg.get("method") == "mining.submit" and len(msg.get("params", [])) >= 5:
                                p = msg["params"]
                                job = session["jobs"].get(p[1])
                                if job and session["en1"] and w_addr:
                                    valid_hex = build_valid_esp_header(job, session["en1"], p[2], p[3], p[4])
                                    if valid_hex:
                                        p2p_node.submit_share(w_addr, valid_hex, broadcast=True)
                                resp_id = msg.get("id", 4)
                                c_sock.sendall(f'{{"id":{resp_id},"result":true,"error":null}}\n'.encode("utf-8"))
                            else:
                                p_sock.sendall((line + "\n").encode("utf-8"))
                        except Exception:
                            p_sock.sendall((line + "\n").encode("utf-8"))
            except Exception:
                pass
            finally:
                try:
                    c_sock.close()
                    p_sock.close()
                except Exception:
                    pass

        def to_esp():
            buf = ""
            try:
                while p2p_node.is_bridge_leader:
                    data = p_sock.recv(4096)
                    if not data:
                        break
                    buf += data.decode("utf-8", errors="ignore")
                    while "\n" in buf:
                        line, buf = buf.split("\n", 1)
                        if not line.strip():
                            continue
                        try:
                            msg = json.loads(line)
                            if msg.get("id") == 1 and isinstance(msg.get("result"), list) and len(msg["result"]) >= 2:
                                session["en1"] = msg["result"][1]
                            elif msg.get("method") == "mining.notify" and msg.get("params"):
                                session["jobs"][msg["params"][0]] = msg["params"]
                            elif msg.get("method") == "mining.set_difficulty":
                                line = json.dumps({"id": None, "method": "mining.set_difficulty", "params": [0.008]})
                        except Exception:
                            pass
                        c_sock.sendall((line + "\n").encode("utf-8"))
            except Exception:
                pass
            finally:
                try:
                    c_sock.close()
                    p_sock.close()
                except Exception:
                    pass

        threading.Thread(target=to_pool, daemon=True).start()
        threading.Thread(target=to_esp, daemon=True).start()

    while True:
        try:
            c_sock, _ = srv.accept()
            threading.Thread(target=handle_esp, args=(c_sock,), daemon=True).start()
        except Exception:
            break

def start_mdns_responder(p2p_node, hostname="lot-bridge"):
    def _mdns_loop():
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("0.0.0.0", 5353))
            mreq = struct.pack("4sl", socket.inet_aton("224.0.0.251"), socket.INADDR_ANY)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            target_q = b"\x0a" + hostname.encode("ascii") + b"\x05local\x00"
            while True:
                data, _ = sock.recvfrom(1024)
                if p2p_node.is_bridge_leader and target_q in data.lower():
                    ip_bytes = socket.inet_aton(get_local_ip())
                    resp = (
                        b"\x00\x00\x84\x00\x00\x00\x00\x01\x00\x00\x00\x00"
                        + target_q + b"\x00\x01\x80\x01\x00\x00\x00\x3c\x00\x04" + ip_bytes
                    )
                    sock.sendto(resp, ("224.0.0.251", 5353))
        except Exception:
            pass

    threading.Thread(target=_mdns_loop, daemon=True).start()

def start_mobile_p2p_server(p2p_node, port=8545):
    class MobileP2PHandler(BaseHTTPRequestHandler):
        def _send_json(self, code, payload):
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(json.dumps(payload, ensure_ascii=False).encode("utf-8"))

        def do_GET(self):
            if self.path == "/p2p/state":
                st = p2p_node.export_full_state()
                with p2p_node.lock:
                    st["peers"] = list(p2p_node.peers)
                self._send_json(200, st)
            elif self.path.startswith("/api/state"):
                with p2p_node.lock:
                    self._send_json(200, {
                        "lot_height": p2p_node.lot_height, "btc_height": p2p_node.last_btc_height,
                        "peers_count": len(p2p_node.active_peers),
                        "accounts": {k: {"balance": str(v["balance"])} for k, v in p2p_node.accounts.items()}
                    })
            else:
                self._send_json(404, {"error": "Not found"})

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if self.path == "/p2p/gossip":
                if body.get("consensus_version", 1) == CONSENSUS_VERSION:
                    sp = body.get("sender_peer")
                    if sp:
                        with p2p_node.lock:
                            p2p_node.peers.add(sp)
                    if body.get("type") == "share":
                        p2p_node.submit_share(body["btc_address"], body["header_hex"], broadcast=False)
                with p2p_node.lock:
                    self._send_json(200, {"ok": True, "peers": list(p2p_node.peers)})
            elif self.path == "/submit_share":
                ok, msg = p2p_node.submit_share(body["btc_address"], body["header_hex"], broadcast=True)
                self._send_json(200 if ok else 400, {"ok": ok, "message": msg})
            else:
                self._send_json(404, {"error": "Not found"})

        def log_message(self, format, *args):
            return

    def run_http():
        try:
            ThreadingHTTPServer(("0.0.0.0", port), MobileP2PHandler).serve_forever()
        except Exception:
            pass

    def udp_and_sync():
        try:
            rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            rx.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            rx.bind(("0.0.0.0", UDP_BEACON_PORT))
            rx.settimeout(1.0)
        except Exception:
            rx = None
        tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        tx.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)

        while True:
            my_ip = get_local_ip()
            my_url = f"http://{my_ip}:{port}"
            try:
                tx.sendto(f"LOT_NODE:{port}".encode("utf-8"), ("255.255.255.255", UDP_BEACON_PORT))
            except Exception:
                pass
            if rx:
                for _ in range(5):
                    try:
                        msg, addr = rx.recvfrom(512)
                        txt = msg.decode("utf-8", errors="ignore").strip()
                        if txt.startswith("LOT_NODE:"):
                            p_url = f"http://{addr[0]}:{txt.split(':', 1)[1]}"
                            if p_url != my_url:
                                with p2p_node.lock:
                                    p2p_node.peers.add(p_url)
                    except Exception:
                        break

            alive = set()
            with p2p_node.lock:
                targets = [p for p in p2p_node.peers if p != my_url]
            for peer in targets:
                try:
                    raw = urllib.request.urlopen(peer + "/p2p/state", timeout=2.5).read().decode("utf-8")
                    st = json.loads(raw)
                    alive.add(peer)
                    p2p_node.import_full_state(st)
                    for extra in st.get("peers", []):
                        if extra != my_url:
                            with p2p_node.lock:
                                p2p_node.peers.add(extra)
                except Exception:
                    pass

            with p2p_node.lock:
                p2p_node.active_peers = alive
                pc_alive = PC_SEED_URL in alive
                if pc_alive:
                    p2p_node.is_bridge_leader = False
                else:
                    all_ips = [my_ip] + [u.split("://")[1].split(":")[0] for u in alive]
                    p2p_node.is_bridge_leader = (my_ip == sorted(all_ips)[0])

            btc_h, btc_hash = p2p_node.fetch_latest_btc_block()
            with p2p_node.lock:
                last_h = p2p_node.last_btc_height
                if btc_h > 0 and last_h == 0:
                    p2p_node.last_btc_height = btc_h
                    p2p_node.last_btc_hash = btc_hash
            if btc_h > last_h and last_h > 0:
                p2p_node.close_pot(btc_h, btc_hash)
            time.sleep(12)

    start_mobile_esp_bridge(p2p_node, port=3333)
    start_mdns_responder(p2p_node, hostname="lot-bridge")
    threading.Thread(target=run_http, daemon=True).start()
    threading.Thread(target=udp_and_sync, daemon=True).start()

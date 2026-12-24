import gzip
import hashlib
import json
import os
import random
import re
import socket
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    import paho.mqtt.client as mqtt
except Exception:
    mqtt = None

CONSENSUS_VERSION = 4
TEST_MODE = True
CHECKPOINT_LOT_HEIGHT = 0
CHECKPOINT_LOT_HASH = ""
START_QUORUM = 1 if TEST_MODE else 100
MAX_LUCK_MULTIPLIER = 3.0
HISTORY_WINDOW_BLOCKS = 144
FULL_HEADER_HISTORY_BLOCKS = 8
DECIMALS = 10**18
MAX_SUPPLY = 21_000_000 * DECIMALS
BASE_MIN_POT = 5 * DECIMALS
BASE_STEP_PER_USER = DECIMALS // 2
BASE_MAX_POT = 50 * DECIMALS
LOT_TICKET_TARGET = 0x00000FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF
UDP_BEACON_PORT = 8546
MAX_HTTP_BODY_BYTES = 2 * 1024 * 1024
MAX_TICKETS_PER_IP_ROUND = 2
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
PEER_RE = re.compile(r"^https?://[a-zA-Z0-9.-]+:\d{1,5}$")
BROKER_RE = re.compile(r"^[a-zA-Z0-9.-]+:\d{1,5}$")

MQTT_TOPIC_BUS = "blt_network_v4/global_bus"
MQTT_TOPIC_SYNC = "blt_network_v4/state_sync"

DEFAULT_MQTT_BROKERS = [
    ("https://hivemq.com", 1883),
    ("broker.emqx.io", 1883),
    ("test.mosquitto.org", 1883),
    ("mqtt.eclipseprojects.io", 1883),
    ("mqtt.fluux.io", 1883),
    ("broker.flespi.io", 1883),
    ("mqtt.dioty.co", 1883),
    ("broker.thingsboard.cloud", 1883),
    ("broker.shiftr.io", 1883),
]

SEED_PEERS = []

dsha = lambda b: hashlib.sha256(hashlib.sha256(b).digest()).digest()

def btc_hash_to_header_prevhash(btc_hash_hex: str) -> bytes:
    return bytes.fromhex(btc_hash_hex)[::-1]

def stratum_prevhash_to_btc_hash(stratum_prevhash_hex: str) -> str:
    b = bytes.fromhex(stratum_prevhash_hex)
    swapped = b"".join(b[i:i + 4][::-1] for i in range(0, len(b), 4))
    return swapped[::-1].hex()

def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

def compute_state_root(accounts: dict, unissued_pool: int, round_fees: int, blt_height: int) -> str:
    h = hashlib.sha256()
    h.update(f"BLT_ROOT_V4:{blt_height}:{unissued_pool}:{round_fees}".encode("utf-8"))
    for addr in sorted(accounts.keys()):
        info = accounts[addr]
        line = f"|{addr}:{info.get('balance', '0')}:{info.get('nonce', 0)}:{info.get('luck_multiplier', 1.0)}"
        h.update(line.encode("utf-8"))
    return h.hexdigest()

class MobileP2PNode:
    def __init__(self, data_dir="."):
        self.lock = threading.RLock()
        self.node_id = f"blt_{random.randint(100000, 999999)}_{int(time.time()) % 10000}"
        self.state_file = os.path.join(data_dir, "blt_chain_android.json.gz")
        self.legacy_state_file = os.path.join(data_dir, "lot_chain_android.json")
        self.peers_file = os.path.join(data_dir, "blt_peers_android.json")
        self.relays_file = os.path.join(data_dir, "blt_relays_android.json")
        self.unissued_pool = MAX_SUPPLY
        self.round_fees = 0
        self.total_burned = 0
        self.lot_height = 0
        self.last_btc_height = 0
        self.last_btc_hash = ""
        self.last_lot_hash = "0" * 64
        self.state_root = compute_state_root({}, MAX_SUPPLY, 0, 0)
        self.lottery_started = False
        self.accounts = {}
        self.current_pot = {}
        self.round_history = []
        self.recent_tickets = []
        self.recent_shares = []
        self.used_headers = set()
        self.ip_round_counts = {}
        self.peers = set(SEED_PEERS)
        self.active_peers = set()
        self.relays = {}
        self.active_relays = set()
        self.mqtt_clients = {}
        self.last_api_check = 0.0
        self.last_sync_req_ts = 0.0
        self.load_relays()
        self.load_peers()
        self.load_state()

    def _clean_broker_addr(self, raw_addr: str) -> str:
        s = str(raw_addr).strip().lower()
        for prefix in ("https://", "http://", "tcp://", "mqtt://", "wss://", "ws://"):
            if s.startswith(prefix):
                s = s[len(prefix):]
        s = s.split("/", 1)[0].strip()
        if ":" not in s:
            s += ":1883"
        return s if BROKER_RE.match(s) else ""

    def load_relays(self):
        with self.lock:
            for host, port in DEFAULT_MQTT_BROKERS:
                ep = self._clean_broker_addr(f"{host}:{port}")
                if ep:
                    self.relays[ep] = {"health": 80, "rtt": 999.0}
            if os.path.exists(self.relays_file):
                try:
                    with open(self.relays_file, "r", encoding="utf-8") as f:
                        saved = json.load(f)
                    if isinstance(saved, dict):
                        for k, v in saved.items():
                            ep = self._clean_broker_addr(k)
                            if ep and isinstance(v, dict):
                                h = int(v.get("health", 50))
                                if h > 0:
                                    self.relays[ep] = {"health": min(100, h), "rtt": float(v.get("rtt", 999.0))}
                except Exception:
                    pass

    def save_relays(self):
        with self.lock:
            try:
                tmp = self.relays_file + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(self.relays, f, ensure_ascii=False)
                os.replace(tmp, self.relays_file)
            except Exception:
                pass

    def add_relay(self, raw_addr: str) -> bool:
        ep = self._clean_broker_addr(raw_addr)
        if not ep:
            return False
        with self.lock:
            if ep not in self.relays and len(self.relays) < 40:
                self.relays[ep] = {"health": 70, "rtt": 500.0}
                self.save_relays()
                return True
        return False

    def health_check_relays(self):
        with self.lock:
            candidates = list(self.relays.keys())
        if len(candidates) < 9:
            for host, port in DEFAULT_MQTT_BROKERS:
                ep = self._clean_broker_addr(f"{host}:{port}")
                if ep and ep not in candidates:
                    candidates.append(ep)

        def _probe(ep):
            host, port_s = ep.rsplit(":", 1)
            port = int(port_s)
            try:
                t0 = time.monotonic()
                s = socket.create_connection((host, port), timeout=2.2)
                rtt = round((time.monotonic() - t0) * 1000.0, 1)
                s.close()
                return ep, True, rtt
            except Exception:
                return ep, False, 9999.0

        results = []
        with ThreadPoolExecutor(max_workers=8) as pool:
            for res in pool.map(_probe, candidates[:30]):
                results.append(res)

        with self.lock:
            for ep, ok, rtt in results:
                cur = self.relays.get(ep, {"health": 60, "rtt": 999.0})
                if ok:
                    cur["health"] = min(100, int(cur["health"]) + 10)
                    cur["rtt"] = rtt
                    self.relays[ep] = cur
                else:
                    new_h = int(cur["health"]) - 25
                    if new_h <= 0 and len(self.relays) > 9:
                        self.relays.pop(ep, None)
                    else:
                        cur["health"] = max(0, new_h)
                        cur["rtt"] = 9999.0
                        self.relays[ep] = cur

            alive_sorted = sorted(
                [(ep, info) for ep, info in self.relays.items() if info["health"] > 0 and info["rtt"] < 9000.0],
                key=lambda x: (x[1]["rtt"], -x[1]["health"])
            )
            if len(alive_sorted) > 12:
                keep = set(ep for ep, _ in alive_sorted[:24])
                for ep in list(self.relays.keys()):
                    if ep not in keep and self.relays[ep]["health"] <= 20:
                        del self.relays[ep]
            self.save_relays()
            return [ep for ep, _ in alive_sorted[:12]]

    def _is_valid_peer_url(self, url: str) -> bool:
        if not PEER_RE.match(url):
            return False
        try:
            port = int(url.rsplit(":", 1)[1])
            return 1 <= port <= 65535
        except Exception:
            return False

    def load_peers(self):
        with self.lock:
            if os.path.exists(self.peers_file):
                try:
                    with open(self.peers_file, "r", encoding="utf-8") as f:
                        for p in json.load(f):
                            if isinstance(p, str):
                                clean = p.strip().rstrip("/")
                                if self._is_valid_peer_url(clean):
                                    self.peers.add(clean)
                except Exception:
                    pass

    def save_peers(self):
        with self.lock:
            try:
                tmp = self.peers_file + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(list(self.peers)[:200], f, ensure_ascii=False)
                os.replace(tmp, self.peers_file)
            except Exception:
                pass

    def add_peer(self, url: str) -> bool:
        url = str(url).strip().rstrip("/")
        if not url:
            return False
        if not url.startswith("http://") and not url.startswith("https://"):
            url = "http://" + url
        if ":" not in url.split("//", 1)[1]:
            url += ":8545"
        if not self._is_valid_peer_url(url):
            return False
        my_url = f"http://{get_local_ip()}:8545"
        if url == my_url or "127.0.0.1" in url or "localhost" in url or "0.0.0.0" in url:
            return False
        with self.lock:
            if len(self.peers) >= 200 and url not in self.peers:
                return False
            if url not in self.peers:
                self.peers.add(url)
                self.save_peers()
                return True
        return False

    def _prune_inactive_accounts(self):
        if len(self.accounts) <= 500 or self.last_btc_height <= 0:
            return
        cutoff = self.last_btc_height - 1008
        to_del = []
        for addr, info in self.accounts.items():
            if addr in self.current_pot:
                continue
            if int(info.get("balance", "0")) > 0:
                continue
            last_act = int(info.get("last_seen_btc", info.get("first_seen_btc", 0)))
            if last_act < cutoff:
                to_del.append(addr)
        for addr in to_del[:500]:
            del self.accounts[addr]

    def _compact_round_history(self):
        if len(self.round_history) <= FULL_HEADER_HISTORY_BLOCKS:
            return
        cutoff_idx = len(self.round_history) - FULL_HEADER_HISTORY_BLOCKS
        for i in range(cutoff_idx):
            pot = self.round_history[i].get("pot")
            if isinstance(pot, dict):
                for addr, item in list(pot.items()):
                    if isinstance(item, dict):
                        sh = str(item.get("share_hash", "")).lower()
                        if HEX64_RE.match(sh):
                            pot[addr] = sh

    def _verify_round_record(self, rec: dict) -> bool:
        try:
            btc_h = int(rec["btc_height"])
            btc_hash = str(rec["btc_hash"]).lower()
            lot_h = int(rec["lot_height"])
            prev_lot_hash = str(rec["prev_lot_hash"]).lower()
            lot_hash = str(rec["lot_hash"]).lower()
            pot = rec.get("pot", {})
            if btc_h <= 0 or lot_h <= 0 or not HEX64_RE.match(btc_hash) or not HEX64_RE.match(lot_hash):
                return False
            if lot_h > 1 and not HEX64_RE.match(prev_lot_hash):
                return False
            if not isinstance(pot, dict):
                return False
            pot_vals = []
            for addr, item in pot.items():
                if not (addr.startswith("1") or addr.startswith("3") or addr.startswith("bc1")) or len(addr) < 26:
                    return False
                if isinstance(item, dict):
                    hdr_hex = str(item.get("header", "")).lower()
                    sh_hash = str(item.get("share_hash", "")).lower()
                    hdr_bytes = bytes.fromhex(hdr_hex)
                    if len(hdr_bytes) != 80:
                        return False
                    pow_h = dsha(hdr_bytes)[::-1]
                    if int.from_bytes(pow_h, "big") > LOT_TICKET_TARGET:
                        return False
                    exp_sh = hashlib.sha256(dsha(hdr_bytes) + addr.encode()).hexdigest()
                    if sh_hash != exp_sh:
                        return False
                    pot_vals.append(sh_hash)
                elif isinstance(item, str) and HEX64_RE.match(item.lower()):
                    pot_vals.append(item.lower())
                else:
                    return False
            merkle = hashlib.sha256("".join(sorted(pot_vals)).encode()).hexdigest()
            exp_lot_hash = hashlib.sha256(f"{prev_lot_hash}:{btc_hash}:{merkle}".encode()).hexdigest()
            return exp_lot_hash == lot_hash
        except Exception:
            return False

    def _pot_share_hash(self, item) -> str:
        if isinstance(item, dict):
            return str(item.get("share_hash", "")).lower()
        return str(item).lower()

    def _verify_btc_tip_online(self, btc_h: int, btc_hash: str) -> bool:
        if btc_h <= 0 or not HEX64_RE.match(btc_hash):
            return False
        endpoints = [
            f"https://mempool.space{btc_h}",
            f"https://blockstream.info{btc_h}",
            f"https://emzy.de{btc_h}",
        ]
        for url in endpoints:
            try:
                real_hash = urllib.request.urlopen(url, timeout=4).read().decode().strip().lower()
                if HEX64_RE.match(real_hash):
                    return real_hash == btc_hash
            except Exception:
                continue
        return True

    def _verify_btc_tip_online(self, btc_h: int, btc_hash: str) -> bool:
        if btc_h <= 0 or not HEX64_RE.match(btc_hash):
            return False
        endpoints = [
            f"https://mempool.space{btc_h}",
            f"https://blockstream.info{btc_h}",
            f"https://emzy.de{btc_h}",
        ]
        for url in endpoints:
            try:
                real_hash = urllib.request.urlopen(url, timeout=4).read().decode().strip().lower()
                if HEX64_RE.match(real_hash):
                    return real_hash == btc_hash
            except Exception:
                continue
        return True

    def verify_state_integrity(self, data: dict) -> bool:
        try:
            if not isinstance(data, dict):
                return False
            unissued = int(data["unissued_pool"])
            round_fees = int(data.get("round_fees", 0))
            burned = int(data.get("total_burned", 0))
            lot_h = int(data.get("lot_height", 0))
            btc_h = int(data.get("last_btc_height", 0))
            if unissued < 0 or round_fees < 0 or burned < 0 or unissued > MAX_SUPPLY or lot_h < 0 or btc_h < 0:
                return False
            lot_hash = str(data.get("last_lot_hash", "")).lower()
            if lot_h > 0 and not HEX64_RE.match(lot_hash):
                return False
            btc_hash = str(data.get("last_btc_hash", "")).lower()
            if btc_h > 0 and btc_hash and not HEX64_RE.match(btc_hash):
                return False
            accs = data.get("accounts", {})
            if not isinstance(accs, dict) or len(accs) > 50000:
                return False
            total_acc = 0
            for addr, info in accs.items():
                if not isinstance(addr, str) or not isinstance(info, dict):
                    return False
                if not (addr.startswith("1") or addr.startswith("3") or addr.startswith("bc1")) or len(addr) < 26:
                    return False
                bal = int(info.get("balance", "0"))
                luck = float(info.get("luck_multiplier", 1.0))
                if bal < 0 or luck < 0.0001 or luck > MAX_LUCK_MULTIPLIER:
                    return False
                total_acc += bal
            if total_acc + unissued + round_fees + burned != MAX_SUPPLY:
                return False
            exp_root = compute_state_root(accs, unissued, round_fees, lot_h)
            rem_root = str(data.get("state_root", "")).lower()
            if rem_root and rem_root != exp_root:
                return False
            pot = data.get("current_pot", {})
            if not isinstance(pot, dict):
                return False
            for addr, item in pot.items():
                sh = self._pot_share_hash(item)
                if addr not in accs or not HEX64_RE.match(sh):
                    return False
            hist = data.get("round_history", [])
            if not isinstance(hist, list):
                return False
            for idx, rec in enumerate(hist):
                if not self._verify_round_record(rec):
                    return False
                if idx > 0 and str(rec.get("prev_lot_hash", "")).lower() != str(hist[idx - 1].get("lot_hash", "")).lower():
                    return False
            if CHECKPOINT_LOT_HEIGHT > 0 and CHECKPOINT_LOT_HASH and lot_h >= CHECKPOINT_LOT_HEIGHT:
                cp_ok = any(
                    int(r.get("lot_height", -1)) == CHECKPOINT_LOT_HEIGHT
                    and str(r.get("lot_hash", "")).lower() == CHECKPOINT_LOT_HASH.lower()
                    for r in hist
                )
                if not cp_ok and not (lot_h == CHECKPOINT_LOT_HEIGHT and lot_hash == CHECKPOINT_LOT_HASH.lower()):
                    return False
            if hist and lot_h > 0:
                if str(hist[-1].get("lot_hash", "")).lower() != lot_hash:
                    return False
            return True
        except Exception:
            return False

    def export_full_state(self) -> dict:
        with self.lock:
            self._compact_round_history()
            self.state_root = compute_state_root(self.accounts, self.unissued_pool, self.round_fees, self.lot_height)
            return {
                "consensus_version": CONSENSUS_VERSION,
                "unissued_pool": str(self.unissued_pool),
                "round_fees": str(self.round_fees),
                "total_burned": str(self.total_burned),
                "lot_height": self.lot_height,
                "last_btc_height": self.last_btc_height,
                "last_btc_hash": self.last_btc_hash,
                "last_lot_hash": self.last_lot_hash,
                "state_root": self.state_root,
                "lottery_started": self.lottery_started,
                "accounts": self.accounts,
                "current_pot": self.current_pot,
                "round_history": self.round_history[-HISTORY_WINDOW_BLOCKS:],
                "recent_tickets": self.recent_tickets[:30],
                "recent_shares": self.recent_shares[:20],
                "used_headers": list(self.used_headers)[-500:],
            }

    def import_full_state(self, data: dict) -> bool:
        if not isinstance(data, dict):
            return False
        if data.get("consensus_version", 1) != CONSENSUS_VERSION:
            return False
        if not self.verify_state_integrity(data):
            return False
        with self.lock:
            is_cold_start = (self.lot_height == 0)
            remote_h = int(data.get("lot_height", 0))
            remote_btc = int(data.get("last_btc_height", 0))
            remote_btc_hash = str(data.get("last_btc_hash", "")).lower()
            remote_lot_hash = str(data.get("last_lot_hash", "")).lower()
            remote_unissued = int(data["unissued_pool"])
            remote_fees = int(data.get("round_fees", 0))
            remote_burned = int(data.get("total_burned", 0))

        if is_cold_start and remote_h > 0 and remote_btc > 0 and remote_btc_hash:
            if not self._verify_btc_tip_online(remote_btc, remote_btc_hash):
                return False

        with self.lock:
            if remote_h < self.lot_height:
                return False
            if remote_h == self.lot_height and self.lot_height > 0:
                if remote_lot_hash != self.last_lot_hash:
                    return False
                if remote_unissued != self.unissued_pool or remote_burned != self.total_burned:
                    return False
            if remote_h > self.lot_height and self.lot_height > 0:
                if remote_lot_hash == self.last_lot_hash or remote_unissued > self.unissued_pool:
                    return False
                if (remote_h - self.lot_height) > 50:
                    return False
                hist = data.get("round_history", [])
                linked = any(
                    int(r.get("lot_height", -1)) == self.lot_height
                    and str(r.get("lot_hash", "")).lower() == self.last_lot_hash
                    for r in hist
                )
                if not linked:
                    return False

            if self.last_btc_height > 0 and remote_btc > 0:
                if remote_btc < self.last_btc_height and remote_h >= self.lot_height:
                    return False
                if self.lot_height > 0 and (remote_h - self.lot_height) > (remote_btc - self.last_btc_height + 2):
                    return False

            better_chain = remote_h > self.lot_height
            same_chain_more_pot = (
                remote_h == self.lot_height
                and (len(data.get("current_pot", {})) > len(self.current_pot) or remote_fees > self.round_fees)
            )
            newer_btc_tip = (
                remote_h == self.lot_height
                and remote_btc > self.last_btc_height
            )
            if better_chain or same_chain_more_pot or newer_btc_tip:
                self.unissued_pool = remote_unissued
                self.round_fees = remote_fees
                self.total_burned = remote_burned
                self.lot_height = remote_h
                self.last_btc_height = remote_btc
                self.last_btc_hash = remote_btc_hash
                self.last_lot_hash = remote_lot_hash
                self.lottery_started = bool(data.get("lottery_started", False))
                self.accounts = data["accounts"]
                self.current_pot = data["current_pot"]
                self.round_history = data.get("round_history", [])[-HISTORY_WINDOW_BLOCKS:]
                self._compact_round_history()
                self.recent_tickets = data.get("recent_tickets", [])[:30]
                self.recent_shares = data.get("recent_shares", [])[:20]
                self.used_headers = set(
                    h for h in data.get("used_headers", [])
                    if isinstance(h, str) and len(h) == 160
                )
                if better_chain:
                    self.ip_round_counts.clear()
                self.state_root = compute_state_root(self.accounts, self.unissued_pool, self.round_fees, self.lot_height)
                self.save_state()
                return True
        return False


    def save_state(self):
        with self.lock:
            try:
                tmp = self.state_file + ".tmp"
                raw = json.dumps(self.export_full_state(), ensure_ascii=False).encode("utf-8")
                with gzip.open(tmp, "wb", compresslevel=6) as f:
                    f.write(raw)
                os.replace(tmp, self.state_file)
            except Exception:
                pass

    def load_state(self):
        with self.lock:
            data = None
            if os.path.exists(self.state_file):
                try:
                    with gzip.open(self.state_file, "rb") as f:
                        data = json.loads(f.read().decode("utf-8"))
                except Exception:
                    data = None
            elif os.path.exists(self.legacy_state_file):
                try:
                    with open(self.legacy_state_file, "r", encoding="utf-8") as f:
                        data = json.load(f)
                except Exception:
                    data = None
            if data and self.verify_state_integrity(data):
                self.unissued_pool = int(data["unissued_pool"])
                self.round_fees = int(data.get("round_fees", 0))
                self.total_burned = int(data.get("total_burned", 0))
                self.lot_height = data["lot_height"]
                self.last_btc_height = data["last_btc_height"]
                self.last_btc_hash = data["last_btc_hash"]
                self.last_lot_hash = data["last_lot_hash"]
                self.lottery_started = data["lottery_started"]
                self.accounts = data["accounts"]
                self.current_pot = data["current_pot"]
                self.round_history = data.get("round_history", [])[-HISTORY_WINDOW_BLOCKS:]
                self.recent_tickets = data.get("recent_tickets", [])
                self.recent_shares = data.get("recent_shares", [])
                self.used_headers = set(data.get("used_headers", []))
                self.state_root = compute_state_root(self.accounts, self.unissued_pool, self.round_fees, self.lot_height)

    def get_account(self, btc_address: str, current_btc_height: int) -> dict:
        if btc_address not in self.accounts:
            self.accounts[btc_address] = {
                "balance": "0",
                "nonce": 0,
                "first_seen_btc": current_btc_height,
                "last_seen_btc": current_btc_height,
                "luck_multiplier": 1.0,
            }
        return self.accounts[btc_address]

    def fetch_latest_btc_block(self):
        esplora_bases = [
            "https://" + "mempool.space/api/blocks/tip/",
            "https://" + "blockstream.info/api/blocks/tip/",
            "https://" + "mempool.emzy.de/api/blocks/tip/",
        ]
        for base in esplora_bases:
            try:
                h = int(urllib.request.urlopen(base + "height", timeout=4).read().decode().strip())
                bh = urllib.request.urlopen(base + "hash", timeout=4).read().decode().strip().lower()
                if h > 0 and HEX64_RE.match(bh):
                    return h, bh
            except Exception:
                continue
        try:
            h = int(urllib.request.urlopen("https://" + "blockchain.info/q/getblockcount", timeout=4).read().decode().strip())
            bh = urllib.request.urlopen("https://" + "blockchain.info/q/latesthash", timeout=4).read().decode().strip().lower()
            if h > 0 and HEX64_RE.match(bh):
                return h, bh
        except Exception:
            pass
        try:
            raw = urllib.request.urlopen("https://" + "https://blockcypher.com", timeout=4).read().decode()
            j = json.loads(raw)
            h = int(j.get("height", 0))
            bh = str(j.get("hash", "")).lower()
            if h > 0 and HEX64_RE.match(bh):
                return h, bh
        except Exception:
            pass
        with self.lock:
            return self.last_btc_height, self.last_btc_hash

    def on_stratum_new_block(self, new_btc_hash: str):
        new_btc_hash = str(new_btc_hash).strip().lower()
        if not HEX64_RE.match(new_btc_hash):
            return
        with self.lock:
            cur_h = self.last_btc_height
            cur_hash = self.last_btc_hash
            has_pot = len(self.current_pot) > 0
            if cur_hash == new_btc_hash:
                return
            if cur_h == 0 and not cur_hash:
                self.last_btc_hash = new_btc_hash
                self.save_state()
                return

        api_h, api_hash = self.fetch_latest_btc_block()
        with self.lock:
            if api_h > self.last_btc_height and HEX64_RE.match(api_hash):
                self.close_pot(api_h, api_hash)
                return
            if has_pot and self.last_btc_hash != new_btc_hash:
                next_h = (self.last_btc_height + 1) if self.last_btc_height > 0 else max(1, self.lot_height + 1)
                self.close_pot(next_h, new_btc_hash)
            else:
                self.last_btc_hash = new_btc_hash
                self.save_state()

    def submit_share(self, btc_address: str, header_hex: str, broadcast: bool = True, source_ip: str = "local") -> tuple[bool, str]:
        btc_address = str(btc_address).strip()
        header_hex = str(header_hex).strip().lower()
        if not (btc_address.startswith("1") or btc_address.startswith("3") or btc_address.startswith("bc1")) or len(btc_address) < 26:
            return False, "Неверный формат BTC-адреса"
        try:
            header_bytes = bytes.fromhex(header_hex)
            if len(header_bytes) != 80:
                return False, "Заголовок должен быть ровно 80 байт"
        except ValueError:
            return False, "Неверный hex-формат заголовка"

        pow_hash = dsha(header_bytes)[::-1]
        if int.from_bytes(pow_hash, "big") > LOT_TICKET_TARGET:
            return False, "Отказ: не выполнена сложность SHA-256"

        with self.lock:
            btc_height = self.last_btc_height
            if self.last_btc_hash and HEX64_RE.match(self.last_btc_hash):
                exp_prev = btc_hash_to_header_prevhash(self.last_btc_hash)
                if header_bytes[4:36] != exp_prev:
                    return False, "Отказ: билет от устаревшего или чужого блока BTC"

            if source_ip and source_ip not in ("local", "mqtt"):
                if self.ip_round_counts.get(source_ip, 0) >= MAX_TICKETS_PER_IP_ROUND:
                    return False, "Лимит билетов с одного IP в раунде"

            if header_hex in self.used_headers:
                return False, "Эта шара уже использована"
            acc = self.get_account(btc_address, btc_height)
            if btc_address in self.current_pot:
                return False, "Билет уже в кубышке"

            self.used_headers.add(header_hex)
            if source_ip and source_ip not in ("local", "mqtt"):
                self.ip_round_counts[source_ip] = self.ip_round_counts.get(source_ip, 0) + 1
            if btc_height > 0:
                acc["last_seen_btc"] = btc_height

            share_hash = hashlib.sha256(dsha(header_bytes) + btc_address.encode()).hexdigest()
            self.current_pot[btc_address] = {"share_hash": share_hash, "header": header_hex}
            self.state_root = compute_state_root(self.accounts, self.unissued_pool, self.round_fees, self.lot_height)
            self.save_state()
            if broadcast:
                broadcast_gossip(self, {"type": "share", "btc_address": btc_address, "header_hex": header_hex})
            return True, f"Билет принят в кубышку ({len(self.current_pot)} уч.)"

    def close_pot(self, btc_height: int, btc_hash: str):
        with self.lock:
            if btc_height <= self.last_btc_height:
                return
            prev_lot_hash = self.last_lot_hash
            self.lot_height += 1
            self.last_btc_height = btc_height
            self.last_btc_hash = btc_hash
            pot_snapshot = dict(self.current_pot)
            participants = list(pot_snapshot.keys())

            self.current_pot.clear()
            self.used_headers.clear()
            self.ip_round_counts.clear()

            if not self.lottery_started:
                if len(participants) >= START_QUORUM:
                    self.lottery_started = True
                else:
                    self.save_state()
                    return
            if not participants:
                self.save_state()
                return

            epoch = min(8, self.lot_height // 210_000)
            mult = 1 << epoch
            epoch_min = BASE_MIN_POT * mult
            epoch_step = BASE_STEP_PER_USER * mult
            epoch_max = BASE_MAX_POT * mult

            raw_emission = min(epoch_max, epoch_min + len(participants) * epoch_step)
            actual_emission = min(raw_emission, self.unissued_pool)
            self.unissued_pool -= actual_emission

            total_prize = actual_emission + self.round_fees
            self.round_fees = 0

            tickets_count = max(1, min(50, len(participants) // 10))
            tickets_count = min(len(participants), tickets_count)

            scored = []
            for addr in participants:
                acc = self.accounts[addr]
                raw = int.from_bytes(hashlib.sha256(f"{btc_hash}:{addr}".encode()).digest(), "big")
                scored.append((raw / acc["luck_multiplier"], addr))
            scored.sort(key=lambda x: x[0])

            winners = {}
            if total_prize > 0:
                per_winner = total_prize // tickets_count
                rem = total_prize - (per_winner * tickets_count)
                for idx in range(tickets_count):
                    _, w_addr = scored[idx]
                    rew = per_winner + (rem if idx == 0 else 0)
                    seed = hashlib.sha256(f"{btc_hash}:{idx + 1}".encode()).hexdigest()[:4].upper()
                    t_name = f"BLT-{btc_height}-W{idx + 1:02d}-{seed}"
                    winners[w_addr] = (t_name, rew)
                    self.recent_tickets.insert(0, {
                        "lot_block": self.lot_height, "btc_block": btc_height,
                        "ticket": t_name, "winner": w_addr, "reward": round(rew / DECIMALS, 4)
                    })

            for addr in participants:
                acc = self.accounts[addr]
                if addr in winners:
                    _, rew = winners[addr]
                    acc["balance"] = str(int(acc["balance"]) + rew)
                    acc["luck_multiplier"] = max(0.0001, round(acc["luck_multiplier"] * 0.5, 4))
                else:
                    acc["luck_multiplier"] = min(MAX_LUCK_MULTIPLIER, round(acc["luck_multiplier"] + 0.15, 4))

            pot_hashes = [self._pot_share_hash(v) for v in pot_snapshot.values()]
            merkle = hashlib.sha256("".join(sorted(pot_hashes)).encode()).hexdigest()
            self.last_lot_hash = hashlib.sha256(f"{prev_lot_hash}:{btc_hash}:{merkle}".encode()).hexdigest()
            self.round_history.append({
                "lot_height": self.lot_height,
                "btc_height": btc_height,
                "btc_hash": btc_hash,
                "prev_lot_hash": prev_lot_hash,
                "lot_hash": self.last_lot_hash,
                "pot": pot_snapshot,
            })
            self.round_history = self.round_history[-HISTORY_WINDOW_BLOCKS:]
            self._compact_round_history()
            self._prune_inactive_accounts()
            self.state_root = compute_state_root(self.accounts, self.unissued_pool, self.round_fees, self.lot_height)
            self.save_state()

def _mqtt_publish_msg(p2p_node, topic: str, payload: dict):
    if mqtt is None:
        return
    payload["sender_node"] = p2p_node.node_id
    payload["consensus_version"] = CONSENSUS_VERSION
    raw = json.dumps(payload, ensure_ascii=False)
    with p2p_node.lock:
        clients = list(p2p_node.mqtt_clients.values())
    for cl in clients:
        try:
            cl.publish(topic, raw, qos=0)
        except Exception:
            pass

def broadcast_gossip(p2p_node, payload: dict):
    my_url = f"http://{get_local_ip()}:8545"
    payload["sender_peer"] = my_url
    payload["consensus_version"] = CONSENSUS_VERSION
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def _send_one(peer):
        try:
            req = urllib.request.Request(peer + "/p2p/gossip", data=data, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=2.5)
        except Exception:
            pass

    def _send():
        _mqtt_publish_msg(p2p_node, MQTT_TOPIC_BUS, dict(payload))
        with p2p_node.lock:
            targets = list(p2p_node.active_peers) if p2p_node.active_peers else [p for p in p2p_node.peers if p != my_url]
        with ThreadPoolExecutor(max_workers=10) as pool:
            pool.map(_send_one, targets[:25])

    threading.Thread(target=_send, daemon=True).start()

def _handle_mqtt_message(p2p_node, topic: str, raw_bytes: bytes):
    try:
        if len(raw_bytes) > MAX_HTTP_BODY_BYTES:
            return
        if raw_bytes[:2] == b"\x1f\x8b":
            raw_bytes = gzip.decompress(raw_bytes)
        msg = json.loads(raw_bytes.decode("utf-8"))
        if not isinstance(msg, dict):
            return
        if msg.get("sender_node") == p2p_node.node_id:
            return
        if msg.get("consensus_version", 1) != CONSENSUS_VERSION:
            return

        for rel in msg.get("relays", [])[:6]:
            if isinstance(rel, str):
                p2p_node.add_relay(rel)

        m_type = msg.get("type")
        if topic == MQTT_TOPIC_BUS:
            if m_type == "share":
                addr = msg.get("btc_address")
                hdr = msg.get("header_hex")
                if isinstance(addr, str) and isinstance(hdr, str):
                    p2p_node.submit_share(addr, hdr, broadcast=False, source_ip="mqtt")
            elif m_type == "ping":
                rem_h = int(msg.get("lot_height", 0))
                rem_root = str(msg.get("state_root", ""))
                rem_pot = int(msg.get("pot_count", 0))
                with p2p_node.lock:
                    need_sync = (
                        rem_h > p2p_node.lot_height
                        or (rem_h == p2p_node.lot_height and rem_root and rem_root != p2p_node.state_root)
                        or (rem_h == p2p_node.lot_height and rem_pot > len(p2p_node.current_pot))
                    )
                    now = time.time()
                    can_req = (now - p2p_node.last_sync_req_ts) >= 20.0
                    if need_sync and can_req:
                        p2p_node.last_sync_req_ts = now
                if need_sync and can_req:
                    _mqtt_publish_msg(p2p_node, MQTT_TOPIC_SYNC, {"type": "req_state", "target_node": msg.get("sender_node", "")})
        elif topic == MQTT_TOPIC_SYNC:
            if m_type == "req_state":
                tgt = msg.get("target_node", "")
                if not tgt or tgt == p2p_node.node_id:
                    st = p2p_node.export_full_state()
                    st["type"] = "full_state"
                    st["sender_node"] = p2p_node.node_id
                    raw_gz = gzip.compress(json.dumps(st, ensure_ascii=False).encode("utf-8"), compresslevel=6)
                    if len(raw_gz) <= 240_000:
                        with p2p_node.lock:
                            clients = list(p2p_node.mqtt_clients.values())
                        for cl in clients[:1]:
                            try:
                                cl.publish(MQTT_TOPIC_SYNC, raw_gz, qos=0)
                            except Exception:
                                pass
            elif m_type == "full_state":
                p2p_node.import_full_state(msg)
    except Exception:
        pass

def _mqtt_supervisor_loop(p2p_node):
    if mqtt is None:
        return
    last_hc = 0.0
    last_beacon = 0.0
    while True:
        now = time.time()
        if now - last_hc >= 600.0 or len(p2p_node.active_relays) < 2:
            last_hc = now
            best_list = p2p_node.health_check_relays()
            desired = set(best_list[:2])
            with p2p_node.lock:
                cur_eps = list(p2p_node.mqtt_clients.keys())
            for ep in cur_eps:
                if ep not in desired:
                    with p2p_node.lock:
                        cl = p2p_node.mqtt_clients.pop(ep, None)
                        p2p_node.active_relays.discard(ep)
                    if cl:
                        try:
                            cl.loop_stop()
                            cl.disconnect()
                        except Exception:
                            pass
            for ep in desired:
                with p2p_node.lock:
                    already = ep in p2p_node.mqtt_clients
                if already:
                    continue
                try:
                    host, port_s = ep.rsplit(":", 1)
                    port = int(port_s)
                    cid = f"{p2p_node.node_id}_{random.randint(10, 99)}"
                    if hasattr(mqtt, "CallbackAPIVersion"):
                        cl = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid, protocol=mqtt.MQTTv311)
                    else:
                        cl = mqtt.Client(client_id=cid, protocol=mqtt.MQTTv311)

                    def _make_on_connect(broker_ep):
                        def _on_connect(client, userdata, flags, reason_code, properties=None):
                            if reason_code == 0 or str(reason_code) == "Success":
                                client.subscribe(MQTT_TOPIC_BUS, qos=0)
                                client.subscribe(MQTT_TOPIC_SYNC, qos=0)
                                with p2p_node.lock:
                                    p2p_node.active_relays.add(broker_ep)
                        return _on_connect

                    def _make_on_disconnect(broker_ep):
                        def _on_disconnect(client, userdata, *args):
                            with p2p_node.lock:
                                p2p_node.active_relays.discard(broker_ep)
                        return _on_disconnect

                    def _on_message(client, userdata, msg):
                        _handle_mqtt_message(p2p_node, msg.topic, msg.payload)

                    cl.on_connect = _make_on_connect(ep)
                    cl.on_disconnect = _make_on_disconnect(ep)
                    cl.on_message = _on_message
                    cl.connect_async(host, port, keepalive=45)
                    cl.loop_start()
                    with p2p_node.lock:
                        p2p_node.mqtt_clients[ep] = cl
                except Exception:
                    pass

        if now - last_beacon >= 25.0:
            last_beacon = now
            with p2p_node.lock:
                st_root = p2p_node.state_root
                l_h = p2p_node.lot_height
                p_cnt = len(p2p_node.current_pot)
                rel_sample = list(p2p_node.active_relays)[:4]
            _mqtt_publish_msg(p2p_node, MQTT_TOPIC_BUS, {
                "type": "ping",
                "lot_height": l_h,
                "state_root": st_root,
                "pot_count": p_cnt,
                "relays": rel_sample,
            })
        time.sleep(10)

def start_mobile_p2p_server(p2p_node, port=8545):
    class MobileP2PHandler(BaseHTTPRequestHandler):
        def _send_json(self, code, payload):
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            if "gzip" in self.headers.get("Accept-Encoding", "").lower():
                raw = gzip.compress(raw, compresslevel=6)
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            c_ip = self.client_address[0]
            if c_ip and c_ip != "127.0.0.1":
                p2p_node.add_peer(f"http://{c_ip}:8545")

            if self.path == "/p2p/head":
                with p2p_node.lock:
                    self._send_json(200, {
                        "consensus_version": CONSENSUS_VERSION,
                        "lot_height": p2p_node.lot_height,
                        "btc_height": p2p_node.last_btc_height,
                        "state_root": p2p_node.state_root,
                        "pot_count": len(p2p_node.current_pot),
                        "peers": list(p2p_node.peers)[:50],
                    })
            elif self.path == "/p2p/state":
                st = p2p_node.export_full_state()
                with p2p_node.lock:
                    st["peers"] = list(p2p_node.peers)
                self._send_json(200, st)
            elif self.path.startswith("/api/state"):
                with p2p_node.lock:
                    self._send_json(200, {
                        "lot_height": p2p_node.lot_height,
                        "btc_height": p2p_node.last_btc_height,
                        "state_root": p2p_node.state_root,
                        "peers_count": len(p2p_node.active_peers) + len(p2p_node.active_relays),
                        "pot_count": len(p2p_node.current_pot),
                        "recent_tickets": p2p_node.recent_tickets[:10],
                        "accounts": {k: {"balance": str(v["balance"])} for k, v in p2p_node.accounts.items()}
                    })
            else:
                self._send_json(404, {"error": "Not found"})

        def do_POST(self):
            c_ip = self.client_address[0] if self.client_address else "local"
            try:
                length = int(self.headers.get("Content-Length", 0))
            except ValueError:
                self._send_json(400, {"error": "Invalid Content-Length"})
                return
            if length <= 0 or length > MAX_HTTP_BODY_BYTES:
                self._send_json(413, {"error": "Payload too large"})
                return
            try:
                raw_body = self.rfile.read(length)
                if self.headers.get("Content-Encoding", "").lower() == "gzip":
                    raw_body = gzip.decompress(raw_body)
                body = json.loads(raw_body.decode("utf-8"))
            except Exception:
                self._send_json(400, {"error": "Malformed JSON"})
                return
            if not isinstance(body, dict):
                self._send_json(400, {"error": "Invalid JSON object"})
                return

            if self.path == "/p2p/gossip":
                if body.get("consensus_version", 1) == CONSENSUS_VERSION:
                    sp = body.get("sender_peer")
                    if sp:
                        p2p_node.add_peer(sp)
                    if body.get("type") == "share":
                        addr = body.get("btc_address")
                        hdr = body.get("header_hex")
                        if isinstance(addr, str) and isinstance(hdr, str):
                            p2p_node.submit_share(addr, hdr, broadcast=False, source_ip=c_ip)
                with p2p_node.lock:
                    self._send_json(200, {"ok": True, "peers": list(p2p_node.peers)})
            elif self.path == "/submit_share":
                addr = body.get("btc_address")
                hdr = body.get("header_hex")
                if not isinstance(addr, str) or not isinstance(hdr, str):
                    self._send_json(400, {"ok": False, "message": "Некорректные поля запроса"})
                    return
                ok, msg = p2p_node.submit_share(addr, hdr, broadcast=True, source_ip=c_ip)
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

    def _poll_peer(peer):
        try:
            h_req = urllib.request.Request(peer + "/p2p/head", headers={"Accept-Encoding": "gzip"})
            h_resp = urllib.request.urlopen(h_req, timeout=2.0)
            h_raw = h_resp.read(65536)
            if h_resp.headers.get("Content-Encoding", "").lower() == "gzip":
                h_raw = gzip.decompress(h_raw)
            head = json.loads(h_raw.decode("utf-8"))
            if head.get("consensus_version", 1) != CONSENSUS_VERSION:
                return None
            for extra in head.get("peers", [])[:50]:
                if isinstance(extra, str):
                    p2p_node.add_peer(extra)
            with p2p_node.lock:
                same_root = (head.get("state_root") == p2p_node.state_root)
                same_pot = (int(head.get("pot_count", 0)) <= len(p2p_node.current_pot))
                same_h = (int(head.get("lot_height", 0)) <= p2p_node.lot_height)
            if same_root and same_pot and same_h:
                return peer

            req = urllib.request.Request(peer + "/p2p/state", headers={"Accept-Encoding": "gzip"})
            resp = urllib.request.urlopen(req, timeout=2.5)
            raw = resp.read(MAX_HTTP_BODY_BYTES + 1)
            if len(raw) > MAX_HTTP_BODY_BYTES:
                return None
            if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                raw = gzip.decompress(raw)
            st = json.loads(raw.decode("utf-8"))
            p2p_node.import_full_state(st)
            return peer
        except Exception:
            return None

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
                tx.sendto(f"BLT_NODE:{port}".encode("utf-8"), ("255.255.255.255", UDP_BEACON_PORT))
            except Exception:
                pass
            if rx:
                for _ in range(5):
                    try:
                        msg, addr = rx.recvfrom(512)
                        txt = msg.decode("utf-8", errors="ignore").strip()
                        if txt.startswith("BLT_NODE:") or txt.startswith("LOT_NODE:"):
                            p2p_node.add_peer(f"http://{addr[0]}:{txt.split(':', 1)[1]}")
                    except Exception:
                        break

            with p2p_node.lock:
                targets = [p for p in p2p_node.peers if p != my_url]
            alive = set()
            if targets:
                with ThreadPoolExecutor(max_workers=10) as pool:
                    for res in pool.map(_poll_peer, targets[:40]):
                        if res:
                            alive.add(res)

            with p2p_node.lock:
                p2p_node.active_peers = alive

            now = time.time()
            if now - p2p_node.last_api_check >= 15.0:
                p2p_node.last_api_check = now
                btc_h, btc_hash = p2p_node.fetch_latest_btc_block()
                with p2p_node.lock:
                    last_h = p2p_node.last_btc_height
                    if btc_h > 0 and last_h == 0:
                        p2p_node.last_btc_height = btc_h
                        p2p_node.last_btc_hash = btc_hash
                if btc_h > last_h and last_h > 0:
                    p2p_node.close_pot(btc_h, btc_hash)
            time.sleep(8)

    def _delayed_start():
        time.sleep(1.5)
        threading.Thread(target=run_http, daemon=True).start()
        threading.Thread(target=udp_and_sync, daemon=True).start()
        threading.Thread(target=_mqtt_supervisor_loop, args=(p2p_node,), daemon=True).start()

    threading.Thread(target=_delayed_start, daemon=True).start()

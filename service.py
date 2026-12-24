import json
import os
import time
from lot_p2p import broadcast_gossip
from miner_core import MinerEngine, get_android_data_dir

def set_service_foreground_and_locks():
    try:
        os.nice(-10)
    except Exception:
        pass
    try:
        from jnius import autoclass
        PythonService = autoclass("org.kivy.android.PythonService")
        service = PythonService.mService
        if not service:
            return None
        service.setAutoRestartService(True)
        Context = autoclass("android.content.Context")
        PowerManager = autoclass("android.os.PowerManager")
        pm = service.getSystemService(Context.POWER_SERVICE)
        wl = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "BLTMinerService::CPUWakeLock")
        wl.acquire()
        wm = service.getApplicationContext().getSystemService(Context.WIFI_SERVICE)
        wlock = wm.createWifiLock(3, "BLTMinerService::WifiLock")
        wlock.acquire()
        mlock = wm.createMulticastLock("BLTMinerService::MulticastLock")
        mlock.setReferenceCounted(False)
        mlock.acquire()
        return (wl, wlock, mlock)
    except Exception:
        return None

def release_locks(locks):
    if not locks:
        return
    for lk in locks:
        try:
            lk.release()
        except Exception:
            pass

def main():
    data_dir = get_android_data_dir()
    engine = MinerEngine(data_dir=data_dir, client_tag="NerdMinerV2")
    locks = set_service_foreground_and_locks()

    last_cmd_ts = 0.0
    try:
        if os.path.exists(engine.cmd_file):
            with open(engine.cmd_file, "r", encoding="utf-8") as f:
                old_cmd = json.load(f)
            if old_cmd.get("action") == "exit":
                last_cmd_ts = float(old_cmd.get("ts", 0.0))
    except Exception:
        pass

    try:
        if os.path.exists(engine.cfg_file):
            with open(engine.cfg_file, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            if cfg.get("auto_run") and cfg.get("wallet"):
                engine.start_mining(
                    cfg["wallet"],
                    int(cfg.get("cores", 4)),
                    thermal_mode=cfg.get("thermal_mode", "ECO"),
                    preferred_pool=cfg.get("preferred_pool", "AUTO"),
                )
    except Exception:
        pass

    last_ping_ts = 0.0
    tick = 0
    while True:
        try:
            if os.path.exists(engine.cmd_file):
                with open(engine.cmd_file, "r", encoding="utf-8") as f:
                    cmd = json.load(f)
                ts = float(cmd.get("ts", 0.0))
                if ts > last_cmd_ts:
                    last_cmd_ts = ts
                    act = cmd.get("action")
                    if act == "start":
                        engine.start_mining(
                            cmd.get("wallet", ""),
                            int(cmd.get("cores", 4)),
                            thermal_mode=cmd.get("thermal_mode", "ECO"),
                            preferred_pool=cmd.get("preferred_pool", "AUTO"),
                        )
                    elif act == "stop":
                        engine.stop_mining()
                    elif act == "next_pool":
                        engine.switch_next_pool()
                    elif act == "set_pool":
                        engine.set_preferred_pool(cmd.get("preferred_pool", "AUTO"))
                    elif act == "set_mode":
                        engine.set_thermal_mode(cmd.get("thermal_mode", "ECO"))
                    elif act == "add_peer":
                        engine.p2p.add_peer(cmd.get("peer", ""))
                    elif act == "exit":
                        engine.stop_mining()
                        release_locks(locks)
                        os._exit(0)
        except Exception:
            pass

        tick += 1
        if tick >= 8:
            tick = 0
            engine.save_stats()

        now = time.time()
        if now - last_ping_ts >= 30.0:
            last_ping_ts = now
            with engine.p2p.lock:
                ping_payload = {
                    "type": "ping",
                    "ts": now,
                    "lot_height": engine.p2p.lot_height,
                    "state_root": engine.p2p.state_root,
                    "pot_count": len(engine.p2p.current_pot),
                }
            broadcast_gossip(engine.p2p, ping_payload)
        time.sleep(0.25)

if __name__ == "__main__":
    main()

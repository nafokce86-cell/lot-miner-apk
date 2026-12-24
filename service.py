import json
import os
import time

from miner_core import MinerEngine, get_android_data_dir

def main():
    shared_dir = get_android_data_dir()
    os.makedirs(shared_dir, exist_ok=True)
    cfg_file = os.path.join(shared_dir, "lot_cfg.json")
    stats_file = os.path.join(shared_dir, "lot_miner_stats.json")
    cmd_file = os.path.join(shared_dir, "lot_miner_cmd.json")

    engine = MinerEngine(data_dir=shared_dir, client_tag="NerdMinerV2", start_p2p=True)
    last_cmd_ts = 0.0
    wake_lock = None
    wifi_lock = None

    try:
        from jnius import autoclass
        PythonService = autoclass("org.kivy.android.PythonService")
        service = PythonService.mService
        if service:
            service.setAutoRestartService(True)
            Context = autoclass("android.content.Context")
            pm = service.getSystemService(Context.POWER_SERVICE)
            wake_lock = pm.newWakeLock(1, "LOTMiner:BgMinerWakeLock")
            wake_lock.acquire()
            wm = service.getApplicationContext().getSystemService(Context.WIFI_SERVICE)
            wifi_lock = wm.createWifiLock(1, "LOTMiner:BgWifiLock")
            wifi_lock.acquire()
    except Exception:
        pass

    try:
        if os.path.exists(cfg_file):
            with open(cfg_file, "r", encoding="utf-8") as f:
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

    should_exit = False
    while not should_exit:
        try:
            if os.path.exists(cmd_file):
                with open(cmd_file, "r", encoding="utf-8") as f:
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
                    elif act == "set_mode":
                        engine.set_thermal_mode(cmd.get("thermal_mode", "ECO"))
                    elif act == "set_pool":
                        engine.set_preferred_pool(cmd.get("preferred_pool", "AUTO"))
                    elif act == "add_peer":
                        engine.p2p.add_peer(cmd.get("peer", ""))
                    elif act == "add_relay":
                        engine.p2p.add_relay(cmd.get("relay", ""))
                    elif act == "exit":
                        engine.stop_mining()
                        should_exit = True
        except Exception:
            pass

        try:
            st = engine.get_stats()
            st["ts"] = time.time()
            tmp = stats_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(st, f, ensure_ascii=False)
            os.replace(tmp, stats_file)
        except Exception:
            pass

        time.sleep(1.0)

    try:
        if wake_lock and wake_lock.isHeld():
            wake_lock.release()
        if wifi_lock and wifi_lock.isHeld():
            wifi_lock.release()
    except Exception:
        pass

if __name__ == "__main__":
    main()

import json
import os
import time
from lot_p2p import broadcast_gossip
from miner_core import MinerEngine, get_android_data_dir

def set_service_foreground_and_locks():
    notif_builder = None
    notif_manager = None
    locks = []
    try:
        from jnius import autoclass
        PythonService = autoclass("org.kivy.android.PythonService")
        service = PythonService.mService
        if not service:
            return None, None, locks
        service.setAutoRestartService(True)
        Context = autoclass("android.content.Context")
        Build = autoclass("android.os.Build")
        PowerManager = autoclass("android.os.PowerManager")
        NotificationBuilder = autoclass("android.app.Notification$Builder")

        channel_id = "blt_miner_fg"
        notif_manager = service.getSystemService(Context.NOTIFICATION_SERVICE)
        if Build.VERSION.SDK_INT >= 26:
            NotificationChannel = autoclass("android.app.NotificationChannel")
            NotificationManager = autoclass("android.app.NotificationManager")
            chan = NotificationChannel(channel_id, "BLT P2P Node", NotificationManager.IMPORTANCE_LOW)
            notif_manager.createNotificationChannel(chan)
            notif_builder = NotificationBuilder(service, channel_id)
        else:
            notif_builder = NotificationBuilder(service)
        notif_builder.setContentTitle("Bitcoin Lucky Terminal")
        notif_builder.setContentText("Фоновый узел BLT активен 24/7")
        notif_builder.setSmallIcon(service.getApplicationInfo().icon)
        notif_builder.setOngoing(True)
        notif = notif_builder.build()
        try:
            if Build.VERSION.SDK_INT >= 29:
                ServiceInfo = autoclass("android.content.pm.ServiceInfo")
                service.startForeground(1001, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
            else:
                service.startForeground(1001, notif)
        except Exception:
            service.startForeground(1001, notif)

        pm = service.getSystemService(Context.POWER_SERVICE)
        wl = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "BLTMinerService::CPUWakeLock")
        wl.acquire()
        locks.append(wl)

        wm = service.getApplicationContext().getSystemService(Context.WIFI_SERVICE)
        wlock = wm.createWifiLock(3, "BLTMinerService::WifiLock")
        wlock.acquire()
        locks.append(wlock)

        mlock = wm.createMulticastLock("BLTMinerService::MulticastLock")
        mlock.setReferenceCounted(False)
        mlock.acquire()
        locks.append(mlock)
    except Exception:
        pass
    return notif_builder, notif_manager, locks

def release_locks(locks):
    for lk in locks:
        try:
            lk.release()
        except Exception:
            pass

def main():
    data_dir = get_android_data_dir()
    engine = MinerEngine(data_dir=data_dir, client_tag="NerdMinerV2")
    notif_builder, notif_manager, locks = set_service_foreground_and_locks()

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
                        )
                    elif act == "stop":
                        engine.stop_mining()
                    elif act == "next_pool":
                        engine.switch_next_pool()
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
            if notif_builder and notif_manager:
                try:
                    if engine.running:
                        spd = f"{engine.current_khs / 1000.0:.1f} MH/s" if engine.current_khs >= 1000.0 else f"{engine.current_khs:.0f} kH/s"
                        t_str = f" | {engine.bat_temp}°C" if engine.bat_temp > 0 else ""
                        txt = f"{spd} ({engine.effective_cores}/{engine.active_cores}яд){t_str} | Шар: {engine.pool_shares_sent} | Рекорд: {engine.best_difficulty:.1f}"
                    else:
                        txt = "Ожидание подачи питания в BLT"
                    notif_builder.setContentText(txt)
                    notif_manager.notify(1001, notif_builder.build())
                except Exception:
                    pass

        now = time.time()
        if now - last_ping_ts >= 30.0:
            last_ping_ts = now
            broadcast_gossip(engine.p2p, {"type": "ping", "ts": now})
        time.sleep(0.25)

if __name__ == "__main__":
    main()

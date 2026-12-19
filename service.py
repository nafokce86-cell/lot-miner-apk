import json
import os
import time
from lot_p2p import broadcast_gossip
from miner_core import MinerEngine, get_android_data_dir

def acquire_service_locks():
    locks = []
    try:
        from jnius import autoclass
        PythonService = autoclass("org.kivy.android.PythonService")
        service = PythonService.mService
        if not service:
            return locks
        Context = autoclass("android.content.Context")
        PowerManager = autoclass("android.os.PowerManager")
        pm = service.getSystemService(Context.POWER_SERVICE)
        wl = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "BLTService::CPUWakeLock")
        wl.acquire()
        locks.append(wl)
        wm = service.getApplicationContext().getSystemService(Context.WIFI_SERVICE)
        wlock = wm.createWifiLock(3, "BLTService::WifiHighPerfLock")
        wlock.acquire()
        locks.append(wlock)
        mlock = wm.createMulticastLock("BLTService::P2PMulticastLock")
        mlock.setReferenceCounted(False)
        mlock.acquire()
        locks.append(mlock)
    except Exception:
        pass
    return locks

def run_foreground():
    data_dir = get_android_data_dir()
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
        notif_builder.setContentTitle("BLT P2P-узел активен")
        notif_builder.setContentText("Bitcoin Lucky Terminal • Работа в фоне 24/7")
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

    svc_locks = acquire_service_locks()
    engine = MinerEngine(data_dir=data_dir, client_tag="BLT_Chip_BG/4.0")

    try:
        if os.path.exists(engine.cfg_file):
            with open(engine.cfg_file, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            t_mode = cfg.get("thermal_mode", "ECO")
            if cfg.get("auto_run") and cfg.get("wallet"):
                engine.start_mining(cfg["wallet"], int(cfg.get("cores", 4)), thermal_mode=t_mode)
            else:
                engine.set_thermal_mode(t_mode)
    except Exception:
        pass

    last_cmd_ts = 0.0
    tick = 0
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
                        engine.start_mining(
                            cmd.get("wallet", ""),
                            int(cmd.get("cores", 4)),
                            thermal_mode=cmd.get("thermal_mode", "ECO"),
                        )
                    elif action == "stop":
                        engine.stop_mining()
                    elif action == "next_pool":
                        engine.switch_next_pool()
                    elif action == "set_mode":
                        engine.set_thermal_mode(cmd.get("thermal_mode", "ECO"))
                    elif action == "add_peer":
                        engine.p2p.add_peer(cmd.get("peer", ""))
                    elif action == "exit":
                        engine.stop_mining()
                        for lk in svc_locks:
                            try:
                                lk.release()
                            except Exception:
                                pass
                        os._exit(0)
        except Exception:
            pass

        tick += 1
        if tick >= 10:
            tick = 0
            if engine.running and engine.wallet:
                broadcast_gossip(engine.p2p, {"type": "ping", "addr": engine.wallet, "khs": engine.current_khs, "device": "Android BLT"})
            engine.update_thermal_guard()
            engine.save_stats()
            if notif_builder and notif_manager:
                try:
                    if engine.running:
                        spd = f"{engine.current_khs / 1000.0:.1f} MH/s" if engine.current_khs >= 1000.0 else f"{engine.current_khs:.0f} kH/s"
                        t_str = f" | {engine.bat_temp}°C" if engine.bat_temp > 0 else ""
                        txt = f"{spd} ({engine.effective_cores}/{engine.active_cores}яд){t_str} | Шар: {engine.shares_found} | Бил: {engine.tickets_sent}"
                    else:
                        txt = "Ожидание подачи питания в BLT"
                    notif_builder.setContentText(txt)
                    notif_manager.notify(1001, notif_builder.build())
                except Exception:
                    pass

        time.sleep(0.25)

if __name__ == "__main__":
    run_foreground()

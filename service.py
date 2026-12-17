import time


def run_foreground():
    try:
        from jnius import autoclass
        PythonService = autoclass("org.kivy.android.PythonService")
        service = PythonService.mService
        Context = autoclass("android.content.Context")
        Build = autoclass("android.os.Build")
        NotificationBuilder = autoclass("android.app.Notification$Builder")

        channel_id = "lot_miner_fg"
        if Build.VERSION.SDK_INT >= 26:
            NotificationChannel = autoclass("android.app.NotificationChannel")
            NotificationManager = autoclass("android.app.NotificationManager")
            nm = service.getSystemService(Context.NOTIFICATION_SERVICE)
            chan = NotificationChannel(channel_id, "LOT P2P Node", NotificationManager.IMPORTANCE_LOW)
            nm.createNotificationChannel(chan)
            builder = NotificationBuilder(service, channel_id)
        else:
            builder = NotificationBuilder(service)

        builder.setContentTitle("LOT P2P-узел активен")
        builder.setContentText("Майнинг BTC и синхронизация сети")
        builder.setSmallIcon(service.getApplicationInfo().icon)
        builder.setOngoing(True)
        notif = builder.build()

        if Build.VERSION.SDK_INT >= 29:
            ServiceInfo = autoclass("android.content.pm.ServiceInfo")
            service.startForeground(1001, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        else:
            service.startForeground(1001, notif)
    except Exception:
        pass

    while True:
        time.sleep(10)


if __name__ == "__main__":
    run_foreground()

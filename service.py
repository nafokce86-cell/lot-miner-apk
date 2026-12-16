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
            chan = NotificationChannel(channel_id, "LOT Miner Background", NotificationManager.IMPORTANCE_LOW)
            nm.createNotificationChannel(chan)
            builder = NotificationBuilder(service, channel_id)
        else:
            builder = NotificationBuilder(service)

        builder.setContentTitle("LOT Miner активен")
        builder.setContentText("Поиск соло-блока BTC и билетов LOT в фоне")
        builder.setSmallIcon(service.getApplicationInfo().icon)
        builder.setOngoing(True)
        service.startForeground(1001, builder.build())
    except Exception:
        pass

    while True:
        time.sleep(10)

if __name__ == "__main__":
    run_foreground()

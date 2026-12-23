[app]
title = Bitcoin Lucky Terminal
package.name = lotminer
package.domain = org.lotnetwork
source.dir = .
source.include_exts = py,png,jpg,kv,atlas,json
version = 1.7
requirements = python3==3.11.6,hostpython3==3.11.6,kivy==2.3.0,pyjnius,paho-mqtt==1.6.1
services = Minerservice:service.py:foreground
orientation = portrait
fullscreen = 0
android.permissions = INTERNET,WAKE_LOCK,ACCESS_NETWORK_STATE,ACCESS_WIFI_STATE,CHANGE_WIFI_MULTICAST_STATE,FOREGROUND_SERVICE,FOREGROUND_SERVICE_DATA_SYNC,POST_NOTIFICATIONS,REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,RECEIVE_BOOT_COMPLETED
android.api = 33
android.minapi = 24
android.ndk = 25b
android.build_tools = 33.0.2
android.accept_sdk_license = True
android.archs = arm64-v8a
android.add_libs_arm64_v8a = libs/arm64-v8a/libfast_miner.so
android.allow_backup = True
android.uses_cleartext_traffic = True

[buildozer]
log_level = 2
warn_on_root = 0

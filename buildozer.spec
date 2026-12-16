[app]
title = LOT Miner
package.name = lotminer
package.domain = org.lotnetwork
source.dir = .
source.include_exts = py,png,jpg,kv,atlas,json
version = 1.0
requirements = python3==3.11.6,hostpython3==3.11.6,kivy==2.3.0,pyjnius
orientation = portrait
fullscreen = 0
android.permissions = INTERNET,WAKE_LOCK,ACCESS_NETWORK_STATE
android.api = 33
android.minapi = 21
android.sdk_path = /usr/local/lib/android/sdk
android.ndk_path = /usr/local/lib/android/sdk/ndk/27.3.13750724
android.skip_update = False
android.accept_sdk_license = True
android.archs = arm64-v8a
android.allow_backup = True
android.uses_cleartext_traffic = True
p4a.branch = develop

[buildozer]
log_level = 2
warn_on_root = 0

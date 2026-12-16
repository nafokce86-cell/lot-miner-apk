[app]
title = LOT Miner
package.name = lotminer
package.domain = org.lotnetwork
source.dir = .
source.include_exts = py,png,jpg,kv,atlas,json
version = 1.0
requirements = python3==3.11.6,hostpython3==3.11.6,kivy==2.3.0,pyjnius,charset-normalizer==3.3.2
orientation = portrait
fullscreen = 0
android.permissions = INTERNET,WAKE_LOCK,ACCESS_NETWORK_STATE
android.api = 33
android.minapi = 24
android.ndk = 25b
android.build_tools = 33.0.2
android.accept_sdk_license = True
android.archs = arm64-v8a
android.allow_backup = True
android.uses_cleartext_traffic = True

[buildozer]
log_level = 2
warn_on_root = 0

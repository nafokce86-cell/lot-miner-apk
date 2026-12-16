[app]
title = LOT Miner
package.name = lotminer
package.domain = org.lotnetwork
source.dir = .
source.include_exts = py,png,jpg,kv,atlas
version = 1.0
requirements = python3,kivy,pyjnius
orientation = portrait
fullscreen = 0
android.permissions = INTERNET,WAKE_LOCK,ACCESS_NETWORK_STATE
android.api = 33
android.minapi = 21
android.ndk = 25b
android.build_tools = 33.0.2
android.archs = arm64-v8a
android.allow_backup = True
android.uses_cleartext_traffic = True

[buildozer]
log_level = 2
warn_on_root = 0

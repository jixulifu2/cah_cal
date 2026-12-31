# -*- coding: utf-8 -*-
[app]

# 应用显示名称（安装后手机桌面图标下方显示的名称）
title = CAH用药计算器

# 应用包名（仅允许小写英文字母和数字，勿用空格、横杠或中文）
package.name = cahcalculator
package.domain = org.example

# 源码目录与需要打包进 APK 的文件后缀（包含 ttf/ttc 以打包中文字体）
source.dir = .
source.include_exts = py,png,jpg,kv,atlas,ttf,ttc
source.exclude_dirs = tests,bin,venv,.venv,.git,.github,__pycache__

# 应用版本号
version = 1.1

# Python 与 Kivy 依赖（自动匹配 python-for-android 官方配方的 Kivy 2.3.1+ 及补丁）
requirements = python3,kivy

# 屏幕方向：portrait 竖屏
orientation = portrait

# 是否全屏（0 为保留手机顶部状态栏）
fullscreen = 0

# 明确对齐 p4a master 与 Gradle 8.11 的官方推荐版本，并由 CI 预装好稳定版 build-tools;36.0.0
android.api = 36
android.minapi = 24
android.ndk = 28c
android.skip_update = True
android.accept_sdk_license = True

# 使用 CI 中预打了 Android wheel 平台标签补丁的 p4a 源码目录
p4a.source_dir = /tmp/p4a-patched

# 目标 CPU 架构（主流 64 位安卓手机全覆盖）
android.archs = arm64-v8a

# 允许系统备份
android.allow_backup = True

# 输出格式统一设为可直接安装到手机的 apk
android.debug_artifact = apk
android.release_artifact = apk

[buildozer]
log_level = 2
warn_on_root = 0

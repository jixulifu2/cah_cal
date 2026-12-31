# -*- coding: utf-8 -*-
[app]

# 应用显示名称（安装后手机桌面图标下方显示的名称）
title = CAH用药计算器

# 应用包名（仅允许小写英文字母和数字，勿用空格、横杠或中文）
package.name = cahcalculator
package.domain = org.example

# 源码目录与需要打包进 APK 的文件后缀（必须包含 ttf/ttc 以打包中文字体）
source.dir = .
source.include_exts = py,png,jpg,kv,atlas,ttf,ttc
source.exclude_dirs = tests,bin,venv,.venv,.git,.github,__pycache__

# 应用版本号
version = 1.1

# Python 与 Kivy 依赖（锁定稳定版以保证 p4a 编译兼容）
requirements = python3,kivy==2.3.0

# 屏幕方向：portrait 竖屏
orientation = portrait

# 是否全屏（0 为保留手机顶部状态栏）
fullscreen = 0

# 应用图标（可选：在项目根目录放 icon.png 后取消下一行注释）
# icon.filename = %(source.dir)s/icon.png

# 本工具纯离线计算，无需申请额外敏感权限
# android.permissions =

# Android SDK / NDK 目标版本配置
android.api = 33
android.minapi = 21
android.ndk = 25b

# 自动同意 Android SDK 协议（GitHub Actions 无人值守打包必填！）
android.accept_sdk_license = True

# 目标 CPU 架构（注意参数名为复数 android.archs，覆盖现代 64 位与旧 32 位安卓手机）
android.archs = arm64-v8a, armeabi-v7a

# 允许系统备份
android.allow_backup = True

# 输出格式统一设为可直接安装到手机的 apk
android.debug_artifact = apk
android.release_artifact = apk

[buildozer]
log_level = 2
warn_on_root = 0

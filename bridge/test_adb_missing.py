# -*- coding: utf-8 -*-
"""验证包里缺 adb 时必须当场说清（纯逻辑，不碰设备）。

发出去的验证包里天生没有 `engine/adb_tools/` —— 那目录按约定不进仓库，CI 也不产它。
所以「包到别人机器上不好使」的第一种形态就是找不到 adb。2026-11-06 之前它只在设备操作
阶段一条条失败，看不出头绪；现在构造控制器时就要打一行。两个方向一起钉：

  · 找不到 → 那一行必须出现，并且说清后果与两条出路；
  · 找得到 → 一个字都不许多打，否则健康机器的日志被没病的话刷满。

这里绝不碰设备：`target_device=None` 时 `_start_persistent_shell()` 不会被调用
（adb_controller.py 里那句 `if self.device_serial:`）。
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "engine"))
import adb_controller  # noqa: E402

MSG = "未找到 adb"
fails = []


def check(ok, msg):
    print(("  ok   " if ok else "  FAIL ") + msg)
    if not ok:
        fails.append(msg)


def build(adb_path, which_result):
    """按给定的 CURRENT_ADB_PATH 与 which() 结果构造一个控制器，返回它写到 stdout 的内容。"""
    real_path = adb_controller.CURRENT_ADB_PATH
    real_which = adb_controller.shutil.which
    real_out = sys.stdout
    buf = io.StringIO()
    c = None
    try:
        adb_controller.CURRENT_ADB_PATH = adb_path
        adb_controller.shutil.which = lambda name: which_result
        sys.stdout = buf
        c = adb_controller.AdbController(target_device=None, instance_id=99)
    finally:
        sys.stdout = real_out
        adb_controller.shutil.which = real_which
        adb_controller.CURRENT_ADB_PATH = real_path
        # 测试实例不许留在模块注册表里，否则后面任何遍历它的逻辑都会多算一个
        if c is not None and c in adb_controller._adb_instances:
            adb_controller._adb_instances.remove(c)
    return buf.getvalue()


missing = build("adb", None)
check(MSG in missing, "PATH 与 adb_tools 都没有时，构造就报「%s」" % MSG)
check("设备操作会失败" in missing, "要说清后果，不能只报一个名字")
check("adb_tools/" in missing and "ADB 路径" in missing and
      "%APPDATA%\\Better_WOA\\adb\\adb.exe" in missing,
      "要给三条出路（内置 adb / 设置页指定 / 用户级目录）")
check("\u26a0" not in missing and "超时" not in missing, "诊断行不许喂防卡死（不能用 ⚠️/超时）")

found = build(r"C:\fake\adb.exe", r"C:\fake\adb.exe")
check(MSG not in found, "找得到 adb 时一个字都不许多打（实得 %r）" % found.strip())

print("\n%s" % ("ALL ADB-MISSING TESTS PASS" if not fails else "FAILED: %r" % fails))
sys.exit(1 if fails else 0)

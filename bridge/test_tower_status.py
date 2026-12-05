"""塔台状态只读快照：不碰设备，区分未检测、已关闭、开启与剩余时间。

跑法：.venv/Scripts/python.exe bridge/test_tower_status.py
"""
import os
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "engine"))

import bridge  # noqa: E402
from main_adb import WoaBot  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def make_bot():
    b = WoaBot(log_callback=lambda m: None, config_callback=None, instance_id=1)
    b.running = True
    b.paused = False
    b.target_device = "fake-device"
    b.module_flags["lifecycle"] = True
    return b


def tower_snapshot(b):
    old = bridge._bot
    bridge._bot = b
    try:
        return bridge.m_runtime_stats({}).get("tower", {})
    finally:
        bridge._bot = old


class _FakeAdb:
    control_method = "adb"
    screenshot_method = "adb"

    def set_mumu_path(self, path):
        pass

    def ensure_methods_usable(self):
        return {}

    def set_thinking_strategy(self, *args):
        pass

    def get_screenshot(self):
        return np.zeros((900, 1600, 3), dtype=np.uint8)

    def get_resolution_info(self):
        return None

    def close(self):
        pass


class _FakeThread:
    daemon = False

    def start(self):
        pass


def stub_monitor(b, times, menu_opens=True, real_read=False):
    b._tower_delay_deadline = 999.0
    b._collect_tower_async_measure = lambda: None
    b._is_main_interface_ready = lambda **kw: True
    b._is_tower_icon_visible = lambda *a, **kw: True
    b._open_tower_menu = lambda **kw: menu_opens
    if real_read:
        # 保留真正写 _tower_last_remaining 的读取方法，只替换下面的 OCR 与设备帧。
        b.adb = SimpleNamespace(get_screenshot=lambda: object())
        b._measure_tower_times = lambda *a, **kw: (list(times), [set() for _ in range(4)])
        b.sleep = lambda *a, **kw: None
    else:
        b._read_tower_times = lambda **kw: list(times)
    b._close_tower_menu = lambda **kw: None


print("--- 1) 未初始化不能被 _tower_disabled 的兜底值误报成关闭")
b = make_bot()
b._tower_disabled = True
check(tower_snapshot(b) == {"state": "unknown", "remaining_sec": None,
                            "active_slots": 0, "detection_enabled": True},
      "没有检测证据时交未检测，即使旧兜底字段为真")

print("--- 2) 开启时输出四个控制器中的最短剩余，并扣掉流逝时间")
b = make_bot()
b._tower_detection_state = "on"
b._tower_active_slots = [True, True, False, False]
b._tower_last_remaining = 3660
b._tower_last_remaining_ts = 940.0
with patch("time.time", return_value=1000.0):
    check(tower_snapshot(b) == {"state": "on", "remaining_sec": 3600,
                                "active_slots": 2, "detection_enabled": True},
          "3660 秒的测量过 60 秒后应显示 3600 秒")

print("--- 3) 监控确认全关才显示关闭")
b = make_bot()
stub_monitor(b, [0, 0, 0, 0], real_read=True)
with patch("time.time", return_value=1000.0):
    b._check_tower_countdown()
    check(tower_snapshot(b).get("state") == "off", "四行全零 -> 塔台未启动")

print("--- 4) 监控读到正数才显示开启")
b = make_bot()
stub_monitor(b, [3661, 7200, None, None], real_read=True)
with patch("time.time", return_value=1000.0):
    b._check_tower_countdown()
    check(tower_snapshot(b).get("state") == "on" and tower_snapshot(b).get("remaining_sec") == 3661,
          "有正数 -> 开启并显示剩余秒数")

print("--- 5) OCR 空与菜单失败都回到未检测，不沿用旧结论")
b = make_bot()
b._tower_detection_state = "on"
b._tower_active_slots = [True, True, True, True]
b._tower_was_active = True
stub_monitor(b, [None, None, None, None], real_read=True)
with patch("time.time", return_value=1000.0):
    b._check_tower_countdown()
    check(tower_snapshot(b).get("state") == "unknown", "首次 OCR 空不能当成关闭")

b = make_bot()
b._tower_detection_state = "on"
stub_monitor(b, [3600, 3600, 3600, 3600], menu_opens=False)
with patch("time.time", return_value=1000.0):
    b._check_tower_countdown()
    check(tower_snapshot(b).get("state") == "unknown", "菜单打不开 -> 未检测")

b = make_bot()
stub_monitor(b, [None, None, None, None], real_read=True)
with patch("time.time", return_value=1000.0):
    b._check_tower_countdown()
    check(tower_snapshot(b).get("state") == "unknown",
          "没有旧开启缓存时 OCR 全空也不能当成关闭")

print("--- 5b) 初始化 OCR 全空保持未检测，不借用旧关闭分流")
b = make_bot()
b.adb = SimpleNamespace(get_screenshot=lambda: object())
b._is_tower_icon_visible = lambda: True
b._is_tower_off = lambda screen: False
b._is_main_interface_ready = lambda **kw: True
b._open_tower_menu = lambda **kw: True
b._read_tower_times = lambda **kw: [None, None, None, None]
b._close_tower_menu = lambda **kw: None
with patch("time.time", return_value=1000.0):
    b._init_tower_countdown()
    check(tower_snapshot(b).get("state") == "unknown",
          "初始化没读到倒计时 -> 未检测，即使旧逻辑仍走关闭分流")

print("--- 5c) 不起飞模式收到 OCR 全空也不能显示关闭")
b = make_bot()
b.enable_auto_delay = True
b.enable_no_takeoff_mode = True
stub_monitor(b, [None, None, None, None], real_read=True)
with patch("time.time", return_value=1000.0):
    b._check_tower_countdown()
    check(tower_snapshot(b).get("state") == "unknown",
          "不起飞关闭分流不改写未检测结论")

print("--- 6) 切机场与重新启动都丢弃上一个机场/上一段的结论")
b = make_bot()
b._tower_detection_state = "on"
b._tower_active_slots = [True, True, True, True]
b._tower_last_remaining = 3600
b._tower_last_remaining_ts = time.time()
b._reinit_tower_for_airport()
check(tower_snapshot(b).get("state") == "unknown"
      and tower_snapshot(b).get("remaining_sec") is None,
      "切机场后不许继承旧塔台时间")

b = make_bot()
b.running = False
b.target_device = "fake-device"
b._tower_detection_state = "on"
b._tower_last_remaining = 3600
b._tower_last_remaining_ts = time.time()
b._tower_async = {"started": time.time(), "done": False, "times": None}
with patch("main_adb.AdbController", return_value=_FakeAdb()), \
     patch("main_adb.SimpleOCR", return_value=object()), \
     patch("main_adb.threading.Thread", return_value=_FakeThread()):
    b.start()
check(b.running is True and b._tower_async is None
      and tower_snapshot(b).get("state") == "unknown"
      and tower_snapshot(b).get("remaining_sec") is None,
      "完整重启路径先丢弃旧后台任务与剩余值，等本次检测")

print("--- 6b) 切机场后完成的旧异步测量不许写回新机场")
b = make_bot()
old_job = {"started": 900.0, "done": False, "times": None,
           "pre": [0, 0, 0, 0], "target": 30, "baseline_ts": 900.0}
b._tower_async = old_job
b._reinit_tower_for_airport()
old_job["times"] = [3600, 3600, 3600, 3600]
old_job["done"] = True
with patch("time.time", return_value=1000.0):
    collected = b._collect_tower_async_measure()
    check(collected is False and b._tower_async is None
          and tower_snapshot(b).get("state") == "unknown"
          and tower_snapshot(b).get("remaining_sec") is None,
          "旧任务完成被丢弃，不污染新机场的状态与排程")

print("--- 7) 续延实测有数才确认开启；没有数保持未检测")
b = make_bot()
with patch("time.time", return_value=1000.0):
    b._tower_async = {"started": 1000.0, "done": True,
                      "times": [3661, 3661, None, None],
                      "pre": [0, 0, 0, 0], "target": 30, "baseline_ts": 1000.0}
    b._collect_tower_async_measure()
    check(tower_snapshot(b).get("state") == "on", "续延后实测有数 -> 开启")

b = make_bot()
with patch("time.time", return_value=1000.0):
    b._tower_async = {"started": 1000.0, "done": True,
                      "times": [None, None, None, None],
                      "pre": [3600, 3600, 3600, 3600], "target": 30, "baseline_ts": 1000.0}
    b._collect_tower_async_measure()
    check(tower_snapshot(b).get("state") == "unknown", "续延后没读到数 -> 未检测")

print("--- 7b) 续延操作一开始先弃用旧结论")
b = make_bot()
b._tower_detection_state = "off"
b.close_window = lambda *a, **kw: None
b.sleep = lambda *a, **kw: None
b._open_tower_menu = lambda *a, **kw: False
with patch("time.time", return_value=1000.0):
    b._perform_tower_delay()
    check(tower_snapshot(b).get("state") == "unknown",
          "激活结果出来前显示未检测，不沿用塔台未启动")

print("--- 7c) 续延失败但实测仍开着，卡片按实测显示开启")
b = make_bot()
b._tower_detection_state = "unknown"
b._tower_active_slots = [True, True, True, True]
b._tower_last_remaining = 3600
b._tower_last_remaining_ts = 1000.0
with patch("time.time", return_value=1000.0):
    b._finish_tower_delay(False, [3600, 3600, 3600, 3600],
                          [3600, 3600, 3600, 3600], 30, 1000.0)
    check(tower_snapshot(b).get("state") == "on",
          "续延失败只说明没续上，不代表塔台关闭")

print("--- 7d) 红灯触发但菜单打不开同样显示未检测")
b = make_bot()
b.enable_auto_delay = True
b._tower_disabled = False
b.doing_task_forbidden_until = 0.0
b._tower_detection_state = "on"
b._tower_active_slots = [True, True, True, True]
b._tower_last_remaining = 5
b._tower_last_remaining_ts = 1000.0
b._is_tower_icon_visible = lambda *a, **kw: True
b._is_point_red = lambda *a: True
b.close_window = lambda *a, **kw: None
b.sleep = lambda *a, **kw: None
b._open_tower_menu = lambda *a, **kw: False
with patch("time.time", return_value=1000.0):
    b._check_and_perform_auto_delay(np.zeros((900, 1600, 3), dtype=np.uint8))
    check(tower_snapshot(b).get("state") == "unknown",
          "红灯路径菜单失败 -> 未检测")

print("--- 7e) 部分控制器刷新时卡片沿用排程的估算剩余")
b = make_bot()
b._tower_detection_state = "unknown"
b._tower_active_slots = [True, True, True, True]
b._tower_last_remaining = 178
b._tower_last_remaining_ts = 1000.0
with patch("time.time", return_value=1000.0):
    b._finish_tower_delay(True, [1953, 178, 178, 178],
                          [178, 178, 178, 178], 30, 1000.0)
    check(tower_snapshot(b).get("state") == "on"
          and tower_snapshot(b).get("remaining_sec") == 1978,
          "旧格 178 秒不能覆盖到账后的估算 1978 秒")

print("--- 8) 检测门全关时快照明确标记，界面据此显示未检测")
b = make_bot()
b.module_flags["lifecycle"] = False
b.enable_auto_delay = False
b.enable_filter_stand_only_when_tower_open = False
b._tower_detection_state = "on"
check(tower_snapshot(b).get("detection_enabled") is False,
      "生命周期/续延/塔台筛选全关 -> 不运行周期检测")

print("\n%s" % ("全部通过" if not fails else "失败 %d 条：%s" % (len(fails), fails)))
sys.exit(1 if fails else 0)

# -*- coding: utf-8 -*-
"""塔台续延的「够撑到下一轮」门槛不能拿 interval 当基准（2026-11-22 HKG 现场）。

现场（2026-11-22 13:20:46 HKG）：auto_delay_units=3、读数 [1721×4]（28m41s）仍然
点了「到期续延」。旧判据是 `min(valid_times) >= interval + 120`（30 分钟档 = 1920s），
而 `_tower_wait_from_remaining()` 在稳态下每次进场只剩 `DELAY_TRIGGER_FLOOR_SEC`
（300s）就排下一次进场 —— 也就是说「稳态进场剩余」永远够不着旧门槛，这个跳过分支
在 units>=1 时恒不可达。

真实语义是「能不能撑到下一次进场（剩余 >= 300s）再加操作余量」，门槛应是
`DELAY_TRIGGER_FLOOR_SEC + DELAY_CALIBRATE_MARGIN_SEC` = 420s，跟 interval 无关。
这里钉三档：

1. units=3、1721s → 跳过，不调 `_perform_tower_delay`，deadline 按 remaining-300 排。
2. units=3、178s → 仍走到期续延（不能把合法续延也跳掉）。
3. units=12、800s → 新门槛下能进跳过分支（旧门槛 7320s 永远进不去）。

跑法：python bridge/test_tower_skip_gate.py（非零退出码 = 用例失败）
"""
import inspect
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))

from main_adb import WoaBot  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def make_bot(units, times):
    logs = []
    b = WoaBot(log_callback=logs.append, config_callback=None, instance_id=1)
    b.sleep = lambda s: None
    b.enable_auto_delay = True
    b.auto_delay_units = units
    b._tower_delay_deadline = time.time() - 1
    b._tower_active_slots = [True, True, True, True]
    b._tower_disabled = False
    b._collect_tower_async_measure = lambda: False
    b._init_tower_countdown = lambda: None
    b._is_main_interface_ready = lambda **kw: True
    b._is_tower_icon_visible = lambda *a, **kw: True
    b._open_tower_menu = lambda **kw: True
    b._read_tower_times = lambda **kw: list(times)
    b._close_tower_menu = lambda **kw: None
    calls = []
    b._perform_tower_delay = lambda **kw: calls.append(1)
    return b, calls, logs


print("=== 1) units=3、剩 1721s：应跳过，不花钱；deadline = 1721-300 ≈ 1421s")
b, calls, logs = make_bot(3, [1721, 1721, 1721, 1721])
b._check_tower_countdown()
wait = b._tower_delay_deadline - time.time()
check(calls == [], "不许调 _perform_tower_delay（实得 %d 次）" % len(calls))
check(1400 < wait < 1445, "deadline 应按 remaining-300 排（实得 %.0fs）" % wait)
check(any("进场门槛 420s" in l for l in logs),
      "跳过日志要写出新基准 420s，不能留旧措辞（%r）" % (logs,))

print("=== 2) units=3、剩 178s：仍要到期续延（合法续延不许被跳掉）")
b, calls, logs = make_bot(3, [178, 178, 178, 178])
b._check_tower_countdown()
check(len(calls) == 1, "178s < 门槛 420s → 必须走一次 _perform_tower_delay（实得 %d 次）"
      % len(calls))

print("=== 3) units=12、剩 800s：新门槛可达（旧门槛 7320s 恒不可达）")
b, calls, logs = make_bot(12, [800, 800, 800, 800])
b._check_tower_countdown()
wait = b._tower_delay_deadline - time.time()
check(calls == [], "800s ≥ 420s → 应跳过（实得 %d 次）" % len(calls))
check(450 < wait < 520, "deadline 应按 remaining-300 排（实得 %.0fs）" % wait)

print("=== 4) 源码闸：门槛基准必须是 FLOOR+MARGIN，不能退回 interval+MARGIN")
src = inspect.getsource(WoaBot._check_tower_countdown)
check("skip_floor_sec = self.DELAY_TRIGGER_FLOOR_SEC + self.DELAY_CALIBRATE_MARGIN_SEC"
      in src, "新基准必须是 DELAY_TRIGGER_FLOOR_SEC + DELAY_CALIBRATE_MARGIN_SEC")
check("interval_sec + self.DELAY_CALIBRATE_MARGIN_SEC" not in src,
      "旧判据 interval_sec + margin 不许留在源码里")

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

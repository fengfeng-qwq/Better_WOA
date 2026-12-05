# -*- coding: utf-8 -*-
"""塔台槽位账「未知」时，筛选兜底不能只在右栏恰好是 mode2 才动手（Better_WOA#4 方案2）。

现场（HKG 23:56:13.95 启动 → 23:57:36.77 第一次动右栏）：槽位账 0/4、`_tower_disabled`
仍是 False（= 状态未知），旧代码在 `periodic_checks.py` 里只对 `is_mode2` 动一次手；
右栏是四个全 OFF / 收起 / 被弹窗盖住时直接裸 return，既不点、不排复查、也不打日志，
82.8 秒里一条 `[筛选]` 都没有。

钉三件事：
1. 未知 + 任意非 mode1 形状都要拉回模式1 并留一行日志。
2. 已经是 mode1 时不许反复点（否则每 ~8s 一次空动作）。
3. 兜底只切筛选，不许顺手把 `_tower_disabled` 写成 True —— 那是「已确认关闭」，
   会把后续分支带进错误路由；真关闭由塔台读数决定。

不需要设备：截图/识图/点击全部换成桩。
跑法：python bridge/test_filter_tower_unknown.py（非零退出码 = 用例失败）
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "engine"))
from main_adb import WoaBot  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


SCREEN = np.zeros((900, 1600, 3), dtype=np.uint8)


class FakeAdb:
    def get_screenshot(self, force_method=None):
        return SCREEN

    def locate_image(self, *args, **kwargs):
        return None

    def click(self, *args, **kwargs):
        pass


def run_case(state, stand_only=False):
    """让 _periodic_15s_check 走到筛选规则，返回 (bot, 应用过的状态, 日志)。"""
    applied, logs = [], []

    def log(msg):
        logs.append(msg)

    b = WoaBot(log_callback=log, config_callback=None, instance_id=1)
    b.log = log
    b.adb = FakeAdb()
    b.sleep = lambda s: None
    b.last_periodic_check_time = 0.0
    b.enable_no_takeoff_mode = False
    b.enable_filter_stand_only_when_tower_open = stand_only
    b._tower_active_slots = [False, False, False, False]
    b._tower_disabled = False
    b._tower_off_force_mode1 = False
    b._main_anchor_on = lambda screen: True
    b._airport_identity_check = lambda screen: None
    b._airport_rotation_check = lambda: False
    b._ensure_view_mode = lambda screen=None: False
    b._ensure_filter_menu_open = lambda screen=None: screen
    b._detect_filter_state = lambda screen: dict(state)
    b._apply_filter_state = lambda st: applied.append(dict(st))
    b._periodic_15s_check(force_initial_filter_check=True, screen=SCREEN)
    return b, applied, logs


MODE1 = {'arrival': False, 'ground': False, 'departure': False, 'pending': True}
MODE2 = {'arrival': False, 'ground': True, 'departure': False, 'pending': True}

print("=== 1) 右栏四个全 OFF：旧代码裸 return，新代码要拉回模式1")
b, applied, logs = run_case({'arrival': False, 'ground': False,
                             'departure': False, 'pending': False})
check(applied == [MODE1], "非 mode1 的未知形状要切模式1（实得 %r）" % (applied,))
check(any("塔台状态未初始化" in l for l in logs), "切换要留一行说明（日志 %r）" % (logs,))
check(b._tower_disabled is False,
      "未知不是已确认关闭：不许把 _tower_disabled 写成 True（实得 %r）"
      % (b._tower_disabled,))

print("=== 2) 右栏收起/被盖住（状态读成 None）：同样要拉回模式1")
b, applied, logs = run_case({'arrival': None, 'ground': None,
                             'departure': None, 'pending': None})
check(applied == [MODE1], "读不出状态也要切模式1（实得 %r）" % (applied,))
check(any("塔台状态未初始化" in l for l in logs), "这种情况也要留日志（%r）" % (logs,))

print("=== 3) 右栏恰好 mode2：照旧切模式1，但不再冒充「已确认关闭」")
b, applied, logs = run_case(MODE2)
check(applied == [MODE1], "mode2 要切模式1（实得 %r）" % (applied,))
check(b._tower_disabled is False,
      "旧代码这里写 True；未知状态不许冒充关闭（实得 %r）" % (b._tower_disabled,))

print("=== 4) 已经是 mode1：不许反复点、也不许刷日志")
b, applied, logs = run_case(MODE1)
check(applied == [], "mode1 不动作（实得 %r）" % (applied,))
check(not any("塔台状态未初始化" in l for l in logs), "mode1 不刷日志（%r）" % (logs,))
check(b._tower_disabled is False, "mode1 不改路由开关")

print("=== 5) 源码闸：兜底条件不能再只认 mode2")
src = open(os.path.join(os.path.dirname(HERE), "engine", "mixins",
                        "periodic_checks.py"), encoding="utf-8").read()
seg = src.split("if not any(self._tower_active_slots)", 1)[1].split("need_mode1_only", 1)[0]
check("if not is_mode1:" in seg, "放宽后的判据是 if not is_mode1（%r）" % (seg[:200],))
check("self._tower_disabled = True" not in seg,
      "这段里不许再把未知写成已确认关闭（%r）" % (seg[:200],))

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

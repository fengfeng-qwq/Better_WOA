# -*- coding: utf-8 -*-
"""启动那一趟要先把右栏强制拉回模式1（Better_WOA#4 方案4b）。

启动时槽位账还是 0/4（`init_core.py`），而 `_init_tower_countdown()` 要到
`_do_main_loop` 后半段才跑。旧代码只在启动时调一次
`_periodic_15s_check(force_initial_filter_check=True)`：续延开着时它会走进
「塔台状态未知」那条静默出口，右栏就一直停在启动前的形状，直到八十几秒后
第一次读到倒计时才动（HKG 23:56:13.95 → 23:57:36.77 的 82.8 秒空窗）。

方案4b 用现成的 `_force_switch_filter_mode1()` 补上这一趟，但**不删**原来那次
周期检查：主界面锚点、机场识别、视角切换、领奖区防卡死都还归它管。顺序是
先强制模式1，再按原样跑周期检查，不新增别的行为。

钉两件事：
1. 启动段里 `_force_switch_filter_mode1()` 必须存在，且排在
   `_periodic_15s_check(force_initial_filter_check=True)` 之前。
2. 真跑一遍 `_do_main_loop`（running=False 让它不进循环）时调用顺序也是
   force → periodic → 塔台初始化，没有把原职责丢掉。

不需要设备：启动横幅、周期检查、塔台初始化都换成桩。
跑法：python bridge/test_startup_force_mode1.py（非零退出码 = 用例失败）
"""
import inspect
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "engine"))
from main_adb import WoaBot  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


print("=== 1) 源码闸：启动段先 force，再保留原来那趟周期检查")
src = inspect.getsource(WoaBot._do_main_loop)
boot = src.split("while self.running:", 1)[0]
has_force = "self._force_switch_filter_mode1()" in boot
check(has_force, "启动段要调现成的 _force_switch_filter_mode1()（当前源码没有）")
check("self._periodic_15s_check(force_initial_filter_check=True)" in boot,
      "原来那趟周期检查不许被删（主界面锚点/视角/机场检查还在里面）")
if has_force:
    check(boot.index("self._force_switch_filter_mode1()")
          < boot.index("self._periodic_15s_check(force_initial_filter_check=True)"),
          "force 必须排在 periodic 之前，否则未知状态还是先静默退出")
else:
    check(False, "force 必须在 periodic 之前（源码里没有 force，无从比较）")

print("=== 2) 真跑启动段：force → periodic → 塔台初始化，顺序固定")
calls = []
b = WoaBot(log_callback=lambda m: None, config_callback=None, instance_id=1)
b.running = False                      # 不进主循环，只跑进循环前那几行
b.sleep = lambda s: None
b.log = lambda m: None
b._show_startup_banner = lambda: calls.append(("banner",))
b._force_switch_filter_mode1 = lambda: calls.append(("force",))
b._periodic_15s_check = lambda **kw: calls.append(("periodic", dict(kw)))
b._init_tower_countdown = lambda: calls.append(("tower_init",))
b._do_main_loop()
check(calls == [("banner",),
                ("force",),
                ("periodic", {"force_initial_filter_check": True}),
                ("tower_init",)],
      "启动顺序应为 banner → force → periodic(force=True) → 塔台初始化（实得 %r）"
      % (calls,))

print("=== 3) force 这一下没有把原来那趟的 force 参数改掉")
periodic_kw = calls[2][1] if len(calls) > 2 and len(calls[2]) > 1 else None
check(periodic_kw == {"force_initial_filter_check": True},
      "periodic 仍带 force_initial_filter_check=True，8s 节流不会吞掉启动那一趟"
      "（实得 %r）" % (periodic_kw,))

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

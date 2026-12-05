# -*- coding: utf-8 -*-
r"""塔台续延不能被生命周期模块饿死（2026-11-01 现场）。

现场：配置里 `modules.lifecycle=false`，运行时把自动续延打开。启动初始化打了
「🗼 [塔台] 自动续延已开启，马上尝试「全部激活」打开塔台」，可主循环里
`_check_tower_countdown()` 整段挂在 `if _is_module_enabled('lifecycle')` 里面，
于是续延一次都没跑，只剩进场一圈圈打「窗口已关闭，判定为塔台接管」。

钉三条：
1. 源码闸：主循环里 `_check_tower_countdown` 的调用点不再被 lifecycle 门包住，
   且必须先过 `_tower_check_should_run`；
2. 判据真值表：lifecycle 关 + 续延开 = 要跑（就是那个 bug）；两个都关 = 不跑；
3. 两个都关时那句「N 分钟后再确认」要如实说明期间不会自动复查；续延开着时
   「马上尝试全部激活」必须真的把 deadline 设成立即到期。

不碰设备：log 走回调，_close_tower_menu 打桩。
跑法：.venv/Scripts/python.exe bridge/test_tower_gate_not_starved.py
"""
import ast
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
import engine_source as ES  # noqa: E402  源码闸的引擎代码读取器

from main_adb import WoaBot  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


print("--- 1) 源码闸：续延检查不在 lifecycle 门里，且过了新的判据")
sites = []


class _Find(ast.NodeVisitor):
    def __init__(self):
        self.stack = []

    def visit_If(self, node):
        self.stack.append(ast.get_source_segment(self.src, node.test) or "")
        self.generic_visit(node)
        self.stack.pop()

    def visit_Call(self, node):
        f = node.func
        if (isinstance(f, ast.Attribute) and f.attr == "_check_tower_countdown"
                and isinstance(f.value, ast.Name) and f.value.id == "self"):
            sites.append(list(self.stack))
        self.generic_visit(node)


for _path, tree, _src in ES.trees():
    v = _Find()
    v.src = _src
    v.visit(tree)
check(len(sites) >= 1, "找到 %d 处主循环调用点" % len(sites))
for stack in sites:
    own, enclosing = stack[-1], stack[:-1]
    check("lifecycle" not in " ".join(enclosing),
          "调用点没被 lifecycle 门包住（外层条件=%s）" % (enclosing or "无"))
    check("_tower_check_should_run" in own, "调用点先过判据函数：%r" % own)

print("--- 2) 判据真值表")
b = WoaBot(log_callback=lambda m: None, config_callback=None, instance_id=1)
b.module_flags = dict(b.module_flags)
b.module_flags["lifecycle"] = False
b.enable_auto_delay = False
check(b._tower_check_should_run() is False, "lifecycle 关 + 续延关 -> 不跑（纯监控跟着模块走）")
b.enable_auto_delay = True
check(b._tower_check_should_run() is True, "lifecycle 关 + 续延开 -> 必须跑（这就是修掉的那条）")
b.module_flags["lifecycle"] = True
check(b._tower_check_should_run() is True, "lifecycle 开 + 续延开 -> 跑")
b.enable_auto_delay = False
check(b._tower_check_should_run() is True, "lifecycle 开 + 续延关 -> 跑")

print("--- 3) 承诺要如实")
logs = []
b.log_callback = logs.append
b.adb = None                       # 这两条路径不该碰设备，碰了就是 AttributeError
b._close_tower_menu = lambda *a, **k: None
b.enable_no_takeoff_mode = False
b.module_flags["lifecycle"] = False
b.enable_auto_delay = False
b._handle_tower_found_closed(menu_open=True)
check(any("再确认塔台状态" in m and "不会自动复查" in m for m in logs),
      "两个都关 -> 说明期间不会自动复查：%s" % logs)

logs.clear()
b.module_flags["lifecycle"] = True
b._handle_tower_found_closed(menu_open=True)
check(all("不会自动复查" not in m for m in logs), "模块开着 -> 不加那句：%s" % logs)

logs.clear()
b.module_flags["lifecycle"] = False
b.enable_auto_delay = True
b._tower_delay_deadline = time.time() + 9999
b._handle_tower_found_closed(menu_open=False)
check(any("马上尝试" in m for m in logs), "续延开着 -> 仍是那句马上尝试：%s" % logs)
check(b._tower_delay_deadline <= time.time(), "deadline 设成立即到期，下一圈就能兑现")
check(b._tower_disabled is False, "续延开着不把塔台标记成禁用")

print("failed=%d" % len(fails))
sys.exit(1 if fails else 0)
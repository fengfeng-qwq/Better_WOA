# -*- coding: utf-8 -*-
r"""脚本没跑起来时轮转计时必须静止；启动时从头计时。

现场：轮转的计时用的是绝对时刻 `_next_switch_at`。引擎停了两个小时，挂钟照走，
一按启动第一圈就发现"上一段早到期"，当场把机场切走；界面上那个"下次 03:40"
也在停机期间一路往下掉，看起来像轮转在偷偷跑。

钉五条：
1. 不 reset 时，停机 2 小时后 due() 立刻触发（这是旧行为，也是反向对照）；
2. reset() 之后同样的时间差不会触发，改成从当前段重新起算；
3. summary(running=False) 一律不给钟点/剩余/已跑，并标 frozen="stopped"；
4. summary(running=True, paused=True) 的行为一字不变（仍给 frozen="paused"）；
5. 桥的 runtime.status 会把 bot.running 透下去；引擎 start() 里确实调了 reset。

不碰设备。
跑法：.venv/Scripts/python.exe bridge/test_rotation_idle.py
"""
import ast
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
import engine_source as ES  # noqa: E402  源码闸的引擎代码读取器
sys.path.insert(0, HERE)

from core.schedule import RotationPlan  # noqa: E402

fails = []
SEGS = [{"airport": "ZRH", "minutes": 45}, {"airport": "HKG", "minutes": 30}]
T0 = 1_800_000_000.0


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def armed():
    """一个已经为 ZRH 起算好的计划（第一段 45 分钟）。"""
    p = RotationPlan(SEGS, True)
    check(p.due(T0, paused=False, current="ZRH") is None, "起算那一拍不触发切换")
    return p


print("--- 1) 不 reset：停机 2 小时后一启动就当场切走（旧行为，反向对照）")
p = armed()
check(p.due(T0 + 2 * 3600, paused=False, current="ZRH") == "HKG",
      "到期就立刻给下一段 —— 这就是界面上'时间在偷偷流逝'的根源")

print("--- 2) reset()：同样的时间差不触发，改成重新起算")
p = armed()
p.reset()
check(p.due(T0 + 2 * 3600, paused=False, current="ZRH") is None,
      "reset 后第一圈不切")
check(p.summary(T0 + 2 * 3600, current="ZRH")["seconds_left"] is not None,
      "并且重新排出了一个未来的时刻")
left = p.summary(T0 + 2 * 3600, current="ZRH")["seconds_left"]
check(left is not None and 2690 <= left <= 2701, "剩余按整段 45 分钟算：%s" % left)
check(p.summary(T0 + 2 * 3600, current="ZRH")["elapsed_min"] == 0.0, "已跑归零")
check([s["airport"] for s in p.segments] == ["ZRH", "HKG"], "段表本身一个字没动")

print("--- 3) 没跑起来时快照不许给钟点/剩余/已跑")
p = armed()
s = p.summary(T0 + 600, current="ZRH", running=False)
check(s["next_at"] is None and s["seconds_left"] is None, "钟点与剩余都是 None")
check(s["elapsed_min"] is None, "已跑也不报（停机期间它会一直涨）")
check(s["frozen"] == "stopped" and s["running"] is False, "标成 stopped")
check(s["next_target"] == "HKG", "但'接下来会去哪'照样给得出：%s" % s["next_target"])

print("--- 4) 跑起来 / 暂停中的行为不变")
s = p.summary(T0 + 600, current="ZRH", running=True)
check(s["next_at"] is not None and s["frozen"] is None, "在跑 -> 有钟点、frozen=None")
check(s["elapsed_min"] == 10.0, "在跑 -> 已跑 10 分钟：%s" % s["elapsed_min"])
s = p.summary(T0 + 600, current="ZRH", paused=True, running=True)
check(s["next_at"] is None and s["frozen"] == "paused", "暂停 -> 仍是 paused，没被改坏")
s = p.summary(T0 + 600, current="ZRH", paused=True, running=False)
check(s["frozen"] == "paused", "又暂停又没启动 -> 说 paused（更贴近用户能做的动作）")

print("--- 5) 桥把 bot.running 透下去")
import bridge  # noqa: E402


class FakeBot:
    def __init__(self, running):
        self.running = running
        self.paused = False
        self.target_device = "127.0.0.1:16416"
        self.airport_current = "ZRH"
        self.airport_rotation_plan = armed()


old_bot = bridge._bot
try:
    bridge._bot = FakeBot(True)
    r = bridge.m_runtime_status({})
    check(r["running"] is True and r["rotation"]["frozen"] is None,
          "运行中 -> 快照在计时")
    bridge._bot = FakeBot(False)
    r = bridge.m_runtime_status({})
    check(r["rotation"]["frozen"] == "stopped" and r["rotation"]["next_at"] is None,
          "没运行 -> 快照静止")
    bridge._bot = None
    r = bridge.m_runtime_status({})
    check(r["rotation"] is None and r["running"] is False, "桥还没起 bot -> 交 None")
finally:
    bridge._bot = old_bot

print("--- 6) 源码闸：引擎 start() 里确实调了 reset")
hit = False
for _path, tree, _src in ES.trees():
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "start":
            for call in ast.walk(node):
                f = call.func if isinstance(call, ast.Call) else None
                if (isinstance(f, ast.Attribute) and f.attr == "reset"
                        and isinstance(f.value, ast.Attribute)
                        and f.value.attr == "airport_rotation_plan"):
                    hit = True
check(hit, "start() 里调了 airport_rotation_plan.reset()")

print("failed=%d" % len(fails))
sys.exit(1 if fails else 0)
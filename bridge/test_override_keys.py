# -*- coding: utf-8 -*-
"""机场档白名单的"热更门"（配置档 beta 步 1）。

为什么单独一个文件：这条规矩一旦破，症状是**界面说生效了、其实要重启**，
而没人会怀疑到白名单头上。所以它必须是一条会自己响的闸，不是一句注释。

三件事：
  ① 正向门：`OVERRIDE_KEYS` 每个键都要 ⑴ 在 `RUNTIME_KEYS`（config.apply 打得上去）
     ⑵ 不在 `NEEDS_RESTART`，并且**真的能 apply 成功**（不是只在表里挂个名）。
  ② 反向门：故意喂给这道门一个"只在启动时读"的键（adb_path），它必须报出来 ——
     不这么测，① 就可能在某天变成"表里恰好都对"的空转。
  ③ 名单形状：17 个、三个明确踢出的键不在里面。
  ④ 硬约束：`auto_delay_enabled` 可以在档里，但缺键时的默认值必须是 False。

跑法：python bridge/test_override_keys.py（非零退出码 = 用例失败）
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "engine"))

import engine_glue as glue  # noqa: E402
from core.airport_id import OVERRIDE_KEYS  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


class FakeBot(object):
    """记录每一次 setter 调用；任何 set_* 都存在，所以 lambda 里点不到的 setter 会立刻暴露。"""

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        if name.startswith("set_"):
            def rec(*a, **kw):
                self.calls.append((name, a, tuple(sorted(kw.items()))))
            return rec
        raise AttributeError(name)


def gate_problems(keys):
    """返回"这些键里哪些不能进白名单"。①与②共用同一个判据，反证才有意义。"""
    out = []
    for k in keys:
        if k in glue.NEEDS_RESTART:
            out.append((k, "只在启动时读（NEEDS_RESTART）"))
        elif k not in glue.RUNTIME_KEYS:
            out.append((k, "引擎运行中根本不读（不在 RUNTIME_KEYS）"))
    return out


print("=== 1) 正向门：17 个键全在热更路径上，且逐个真能 apply ===")
check(len(OVERRIDE_KEYS) == 17, "白名单正好 17 个（实得 %d）" % len(OVERRIDE_KEYS))
bad = gate_problems(OVERRIDE_KEYS)
check(not bad, "没有一个键落在重启/引擎不读里（实得 %r）" % (bad,))
check(len(set(OVERRIDE_KEYS)) == len(OVERRIDE_KEYS), "名单里没有重复键")

applied, errored = [], []
for k in OVERRIDE_KEYS:
    bot = FakeBot()
    cfg = {"auto_delay_enabled": False, "auto_delay_units": 3, "route_back_minutes": 5,
           "no_takeoff_switch_interval": 15, "no_takeoff_auto_logout_interval": 30,
           "standalone_logout_interval": 30, "bonus_staff": True, "vehicle_buy": True,
           "skip_staff": True, "delay_bribe": True, "random_task_order": True,
           "skip_unassigned": True, "category_processing_enabled": True,
           "tower_open_stand_only": True, "cancel_stand_filter": True,
           "no_takeoff_mode": True, "no_takeoff_logout_enabled": True}
    r = glue.apply_one(bot, k, cfg)
    if r == "applied" and bot.calls:
        applied.append(k)
    else:
        errored.append((k, r, len(bot.calls)))
check(not errored, "逐个 apply_one 都返回 applied 且真的调到了 setter（失败的：%r）" % (errored,))
check(len(applied) == 17, "17 个键全部通过（实得 %d）" % (len(applied),))

print("=== 2) 反向门：这道闸要拦得住「只在启动时读」的键 ===")
for k in ("adb_path", "public_adb_targets", "mumu_path"):
    got = gate_problems([k])
    check(got and got[0][0] == k,
          "%s 假装加进白名单必须被门挡下（实得 %r）" % (k, got))
check(gate_problems(["mobile_notify_enabled"]) and
      gate_problems(["mobile_notify_enabled"])[0][1].startswith("引擎运行中根本不读"),
      "引擎不读的键（手机通知那类）也要被挡下（实得 %r）" % (gate_problems(["mobile_notify_enabled"]),))
check(gate_problems(["bonus_staff"]) == [], "反向门不许见谁报谁 —— 合法键要放行")

print("=== 3) 名单形状：明确踢出的键不在里面 ===")
for k in ("speed_mode", "route_auto_pause", "2d_mode"):
    check(k not in OVERRIDE_KEYS, "%s 跟进程走，不该按机场分（实得在名单里）" % k)
for k in ("category_selection", "modules"):
    check(k not in OVERRIDE_KEYS, "%s 是子映射，beta 不进名单（合并语义没定）" % k)
check("auto_delay_units" in OVERRIDE_KEYS, "续延档位仍要能按机场分（塔台那一组）")

print("=== 4) 硬约束：塔台自动续延缺键时必须是关 ===")
bot = FakeBot()
glue.apply_config_to_bot(bot, {})
calls = [c for c in bot.calls if c[0] == "set_auto_delay_enabled"]
check(calls and calls[0][1] == (False,),
      "没有 config.json 时 auto_delay_enabled 必须是 False（实得 %r）" % (calls,))

print("=== 5) 跨语言那份重复真相：Dart 的 configDefaults 必须等于引擎的内联默认")
# 为什么要钉这一条：界面上「当前生效：X 档（N 项和默认不同）」那个 N，是拿档里的值
# 跟 Dart 侧 `get(k)`（config 缺键时回落 configDefaults）比出来的；而引擎真正用的默认
# 写在 engine_glue 各 lambda 的 `c.get(k, 默认)` 里。两张表分家时症状是"界面说差 0 项、
# 引擎其实按另一个值在跑"，而且没人会怀疑到默认值表头上。
src = open(os.path.join(ROOT, "app", "lib", "design.dart"), encoding="utf-8").read()
body = src[src.index("const configDefaults"):]
dart_defs = {}
# 用 finditer 而不是逐行行首匹配：configDefaults 是**一行写好几个键**的紧凑写法，
# 行首匹配只会读到每行第一个键（上面那条"读少了报警"就是为此而设，它当场响了）。
for m in re.finditer(r"'([a-z_0-9]+)':\s*(true|false|-?[0-9.]+)", body):
    v = m.group(2)
    dart_defs[m.group(1)] = (v == "true") if v in ("true", "false") else float(v)
check(len(dart_defs) > 30, "从 design.dart 读到 %d 个默认值（读少了说明解析失效）"
      % len(dart_defs))


class _Probe(object):
    def __init__(self):
        self.val = None

    def __getattr__(self, name):
        if not name.startswith("set_"):
            raise AttributeError(name)

        def rec(*a, **kw):
            if a:
                self.val = a[0]
        return rec


mismatch = {}
for k in OVERRIDE_KEYS:
    p = _Probe()
    glue.apply_one(p, k, {})          # 空配置 → 引擎自己的默认
    eng = p.val
    dart = dart_defs.get(k)
    if dart is None:
        mismatch[k] = ("Dart 表里没这个键", eng)
    elif isinstance(eng, bool) or isinstance(dart, bool):
        if bool(eng) != bool(dart):
            mismatch[k] = (dart, eng)
    elif float(eng) != float(dart):
        mismatch[k] = (dart, eng)
check(not mismatch, "17 个键的默认值两边必须一样（不一致的：键→(Dart, 引擎) %r）" % (mismatch,))
check(dart_defs.get("auto_delay_enabled") is False,
      "硬约束再钉一次：Dart 侧那份也必须是 False（实得 %r）"
      % (dart_defs.get("auto_delay_enabled"),))

print("=== 6) 热更那条路的「Tk 缺键=开」兜底（test_apply.py 只钉了启动那条）")
# 这三个键的 lambda 以前写的是 `bool(c.get(k))` —— 缺键给 False，而启动那条路用的是
# `b(k, True)`。两条路对同一个缺键给出相反的值，症状是"某次改配置把用户从没关过的
# 功能静默关了"。2026-10-24 是这条测试先把 skip_unassigned / cancel_stand_filter 抓出来的。
for k in ("skip_unassigned", "anti_stuck_enabled", "cancel_stand_filter",
          "2d_mode", "random_task_order"):
    p = _Probe()
    glue.apply_one(p, k, {})
    vals = [v for v in (p.val,) if v is not None]
    check(vals and bool(vals[0]) is True,
          "%s 缺键时热更要给 True（和 apply_config_to_bot 同一条兜底）实得 %r" % (k, p.val))
    check(dart_defs.get(k) is True, "Dart 那份也得是 true（实得 %r）" % (dart_defs.get(k),))
# 反过来：显式写了 False 就必须是 False，不许兜底把用户的关闭吃掉
for k in ("skip_unassigned", "cancel_stand_filter", "anti_stuck_enabled"):
    p = _Probe()
    glue.apply_one(p, k, {k: False})
    check(p.val is False, "%s 显式 False 要被照收，兜底不许把它翻回 True（实得 %r）" % (k, p.val))

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

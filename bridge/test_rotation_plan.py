# -*- coding: utf-8 -*-
"""T8 轮转计划的口径（纯逻辑，不碰设备、不碰时钟以外的东西）。

规格要的五条逐条对上：推进 / 跨段回绕 / 暂停不计时 / 失败跳过且只触发一次 /
enabled=false 完全不动作。再加两条规格没写但同样会咬人的：
单段表不许转、外部手动换机场要自适应。

最后有一段"反证"：拿最直觉的写法（挂钟 + 每圈问一次）跑同一批断言，
它必须在暂停那条上翻车 —— 否则这些断言就是写给空气的。

跑法：python bridge/test_rotation_plan.py（非零退出码 = 用例失败）
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "engine"))
from core.schedule import (RotationPlan, parse_segments, MIN_MINUTES,  # noqa: E402
                           MAX_MINUTES)

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


SEG = [{"airport": "ZRH", "minutes": 45}, {"airport": "HKG", "minutes": 30},
       {"airport": "INN", "minutes": 20}]
MIN = 60.0


def plan(segments=SEG, enabled=True):
    return RotationPlan(segments, enabled)


print("=== 1) 洗表：写坏的一条不许带走整个引擎")
check(parse_segments(SEG) == SEG, "合法表原样")
got = parse_segments([{"airport": "zrh", "minutes": "45"},        # 小写 + 字符串分钟
                      {"airport": "HKG", "minutes": 30.7},        # 浮点
                      {"airport": "XX", "minutes": 10},           # 两位码
                      {"airport": "INN", "minutes": 3},           # 短于下限
                      {"airport": "BRI", "minutes": 10_000},      # 长于上限
                      {"minutes": 10}, {"airport": "SAN"},        # 缺字段
                      "不是对象", None, [1],                      # 垃圾
                      {"airport": " PRG ", "minutes": 60}])       # 带空格
check([s["airport"] for s in got] == ["ZRH", "HKG", "BRI", "PRG"],
      "只留合法的（实得 %r）" % ([s["airport"] for s in got],))
check(got[0]["minutes"] == 45 and got[1]["minutes"] == 30,
      "字符串/浮点分钟要落成整数（实得 %r/%r）" % (got[0]["minutes"], got[1]["minutes"]))
check(got[2]["minutes"] == MAX_MINUTES, "超上限的夹到上限（实得 %r）" % got[2]["minutes"])
check(parse_segments(None) == [] and parse_segments({"a": 1}) == [],
      "整张表是 dict/None 也不能抛")
check(parse_segments([]) == [], "空表")

print("=== 2) enabled=false / 单段表：完全不动作")
p = plan(enabled=False)
check(all(p.due(t, False, "ZRH") is None for t in range(0, 100000, 1000)),
      "关掉的计划问一万次也不该给目标")
check(not p.active, "关掉的计划不算 active")
p = plan(segments=[{"airport": "ZRH", "minutes": 45}])
check(not p.active and p.due(99999, False, "ZRH") is None,
      "只有一段没什么可轮转的（active=%r）" % p.active)
p = plan(segments=[])
check(p.due(0, False, None) is None, "空表也不许抛")

print("=== 3) 推进与回绕")
p = plan()
t0 = 1000.0
check(p.due(t0, False, "ZRH") is None, "刚知道在 ZRH：这一段才开始，不该切")
check(p.due(t0 + 44 * MIN, False, "ZRH") is None, "44 分钟不该切")
check(p.due(t0 + 45 * MIN, False, "ZRH") == "HKG", "45 分钟到点该去 HKG")
check(p.due(t0 + 46 * MIN, False, "ZRH") is None,
      "同一次到点只许触发一次 —— 连着答「该切」会把菜单点好几遍")
p.finish(t0 + 46 * MIN, True, "HKG")
check(p.due(t0 + 46 * MIN, False, "HKG") is None, "切进 HKG 那一刻不该马上再切")
check(p.due(t0 + 46 * MIN + 29 * MIN, False, "HKG") is None, "HKG 段 29 分钟不到")
check(p.due(t0 + 46 * MIN + 30 * MIN, False, "HKG") == "INN", "HKG 到点去 INN")
p.finish(t0 + 76 * MIN, True, "INN")
check(p.due(t0 + 76 * MIN, False, "INN") is None, "切进 INN 那一刻只重新计时，不触发")
check(p.due(t0 + 76 * MIN + 20 * MIN, False, "INN") == "ZRH", "最后一段回绕到表头")
check(p.next_target("INN") == "ZRH" and p.next_target("ZRH") == "HKG", "回绕本身")
check(p.next_target("TNA") == "ZRH", "不在表上的机场给表头（先回到计划里）")

print("=== 4) 暂停不推进计时")
# 0→10 跑 10 分钟，10→40 暂停 30 分钟，40 之后继续。所以挂钟 t 对应实跑 t-30 分钟。
p = plan()
p.due(0, False, "ZRH")
p.due(10 * MIN, True, "ZRH")
p.due(40 * MIN, True, "ZRH")
check(p.due(40 * MIN, False, "ZRH") is None, "刚恢复不该马上到点")
check(p.due(74 * MIN, False, "ZRH") is None, "挂钟 74 分 = 实跑 44 分，不该切")
check(p.due(75 * MIN, False, "ZRH") == "HKG", "挂钟 75 分 = 实跑满 45 分，该切")
# 换档之后再暂停一次：76→80 跑 4 分钟，80→100 暂停 20 分钟
p.finish(75 * MIN, True, "HKG")
check(p.due(76 * MIN, False, "HKG") is None, "切进 HKG 那一刻只重新计时")
p.due(80 * MIN, True, "HKG")
p.due(100 * MIN, True, "HKG")
check(p.due(100 * MIN, False, "HKG") is None, "刚恢复不该马上到点")
check(p.due(125 * MIN, False, "HKG") is None,
      "HKG 实跑 4+25=29 分钟，还差一分钟（暂停那 20 分钟一分钟都不算）")
check(p.due(126 * MIN, False, "HKG") == "INN", "补齐 30 分钟才切")

print("=== 5) 失败：跳过本段、只触发一次、不许原地重试")
p = plan()
p.due(0, False, "ZRH")
check(p.due(45 * MIN, False, "ZRH") == "HKG", "到点给目标")
p.finish(45 * MIN, False)                    # 切换失败（点不到 / OCR 没确认上）
check(all(p.due(45 * MIN + t * MIN, False, "ZRH") is None for t in range(1, 45)),
      "失败后 44 分钟内一次都不许再触发 —— 原地重试会把整晚耗在同一个菜单上")
check(p.due(90 * MIN, False, "ZRH") == "HKG", "重新按 ZRH 段计时，下一轮到点再试")
check(all(p.due(90 * MIN + t * MIN, False, "ZRH") is None for t in range(1, 45)),
      "同一次到点最多给一次")

print("=== 6) 外部手动换机场要自适应")
p = plan()
p.due(0, False, "ZRH")
check(p.due(44 * MIN, False, "INN") is None,
      "用户自己切到 INN：那一刻不该立刻再切")
check(p.due(44 * MIN + 19 * MIN, False, "INN") is None, "INN 段按 20 分钟重算")
check(p.due(44 * MIN + 20 * MIN, False, "INN") == "ZRH", "INN 到点回表头")

print("=== 7) from_config 认的是那两个键")
p = RotationPlan.from_config({"airport_rotation": SEG, "airport_rotation_enabled": True})
check(p.active and p.due(0, False, "ZRH") is None and p.due(45 * MIN, False, "ZRH") == "HKG",
      "开着的配置能读出计划并推进")
p = RotationPlan.from_config({"airport_rotation": SEG})
check(not p.active, "没写开关就是关")
p = RotationPlan.from_config({})
check(not p.active and p.due(1e9, False, "ZRH") is None, "两个键都没有也不能抛")
p = RotationPlan.from_config({"airport_rotation": SEG, "airport_rotation_enabled": "1"})
check(p.active, "开关写成字符串 '1' 也认（配置里什么都可能存进来）")

print("=== 8) 反证：最直觉的「挂钟 + 每圈问一次」会在暂停上翻车")


def naive(next_at, order, t, cur):
    """不用 _paused_from，直接拿挂钟比 —— 这是最容易写出来的版本。"""
    i = order.index(cur) if cur in order else 0
    if t < next_at[0]:
        return None
    nxt = order[(i + 1) % len(order)]
    next_at[0] = t + 45 * MIN
    return nxt


order = ["ZRH", "HKG", "INN"]
nx = [45 * MIN]
p = plan()
p.due(0, False, "ZRH")
p.due(10 * MIN, True, "ZRH")
p.due(40 * MIN, True, "ZRH")
p.due(40 * MIN, False, "ZRH")
check(naive(list(nx), order, 54 * MIN, "ZRH") == "HKG",
      "同一个场景（暂停过 30 分钟）下，naive 在挂钟 54 分钟就答「该切」")
check(p.due(54 * MIN, False, "ZRH") is None,
      "真版本同一时刻不切（实跑只有 24 分钟）—— 这两条只要有一条不成立，"
      "上面那批暂停断言就没有区分度")

print("=== 9) 还不知道在哪个机场：不计时、不触发，也不许抛")
# 接进引擎之前实测到的洞：`now < self._next_switch_at` 拿 float 比 None，
# 开轮转又还没认出徽章时（或这台机器根本没装 OCR）就是 TypeError 打死主循环。
p = plan()
try:
    got = [p.due(t, False, None) for t in (0, 10 * MIN, 1e9)]
    check(got == [None, None, None], "current=None 一路都答「不切」（实得 %r）" % (got,))
except TypeError as e:
    check(False, "current=None 时 due() 抛了 TypeError：%s" % e)
check(p.elapsed_min(1e9) is None, "没起算过就没有「跑了多久」这回事")
check(p.due(0, False, "ZRH") is None and abs(p.elapsed_min(7 * MIN) - 7.0) < 1e-9,
      "认出 ZRH 的那一拍才起算，之后按挂钟走（7 分钟实得 %.1f）" % p.elapsed_min(7 * MIN))
p.due(10 * MIN, True, "ZRH")
p.due(30 * MIN, True, "ZRH")
check(abs(p.elapsed_min(30 * MIN) - 10.0) < 1e-9,
      "暂停那 20 分钟一分钟都不许计进实跑（实得 %.1f）" % p.elapsed_min(30 * MIN))
check(abs(p.elapsed_min(45 * MIN) - 10.0) < 1e-9,
      "暂停还挂着的时候再问一次，读数要钉在 10.0 不动（实得 %.1f）" % p.elapsed_min(45 * MIN))
check(p.due(50 * MIN, False, "ZRH") is None
      and abs(p.elapsed_min(50 * MIN) - 10.0) < 1e-9,
      "恢复之后结算完在途暂停，同一口径的读数不许跳（实得 %.1f）" % p.elapsed_min(50 * MIN))
p.finish(30 * MIN, True, "HKG")
check(abs(p.elapsed_min(31 * MIN) - 1.0) < 1e-9,
      "finish 之后起点换成切换那一刻（1 分钟实得 %.1f）" % p.elapsed_min(31 * MIN))
# 反证：拿 _next_switch_at 反推实跑时长（最省事的那一版）在暂停后必然说谎
naive_elapsed = 45.0 - (p._next_switch_at - 31 * MIN) / 60.0
check(abs(naive_elapsed - 1.0) > 0.5,
      "反证：从 _next_switch_at 反推得到 %.1f 分钟，而真值是 1.0 —— 日志不能那么写"
      % naive_elapsed)

print("=== 10) summary()：界面要的只读快照，且真的只读")
p = plan()
check(p.summary(0, current=None)["segments"] == SEG, "段表原样交出去")
s = p.summary(0, current="ZRH", paused=False)
check(s["enabled"] and s["active"], "开着、够两段 → active（%r）" % (s["enabled"],))
check(s["index"] == 0 and s["next_target"] == "HKG",
      "零基下标 + 下一段（实得 %r/%r）" % (s["index"], s["next_target"]))
check(s["next_at"] is None and s["seconds_left"] is None,
      "还没起算就没有'下一次几点切'（None，不许编一个 0）")
p.due(0, False, "ZRH")
s = p.summary(10 * MIN, current="ZRH", paused=False)
check(s["seconds_left"] == 35 * MIN and s["next_at"] == 45 * MIN,
      "起算之后倒计时与时刻都算得出（实得 %r / %r）" % (s["seconds_left"], s["next_at"]))
check(abs(s["elapsed_min"] - 10.0) < 1e-9, "本段实跑 10 分钟（实得 %r）" % s["elapsed_min"])
s2 = p.summary(30 * MIN, current="ZRH", paused=True)
check(s2["next_at"] is None and s2["seconds_left"] is None,
      "暂停中一律不给钟点 —— 那个时刻会一直往后跑，写死就是骗人")
check(s2["paused"] is True, "暂停标记要带上")
# 只读：连着问 100 次，due() 的行为一点不许变
for t in range(100):
    p.summary(t, current="ZRH", paused=False)
check(p.due(45 * MIN, False, "ZRH") == "HKG",
      "问过一百次 summary 之后，到点仍该给 HKG（说明它没动过计时状态）")
p2 = plan(enabled=False)
s3 = p2.summary(0, current="ZRH")
check(s3["enabled"] is False and s3["active"] is False and s3["segments"] == SEG,
      "关着的时候段表照样交出去（界面要能显示'开开关就有这些段'）")
p3 = plan(segments=[{"airport": "ZRH", "minutes": 45}])
check(p3.summary(0, current="XYZ")["index"] is None,
      "当前机场不在表上时 index 是 None，不是 0（0 会假装它在第一段）")

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

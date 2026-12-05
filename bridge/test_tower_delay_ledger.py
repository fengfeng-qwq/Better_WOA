# -*- coding: utf-8 -*-
"""续延之后「塔台开没开」必须当场记进槽位账；读不到数字时补一次复查。

现场（2026-11-15 04:32-04:50 SXM→NGO）：切到 NGO 后塔台自动续延开着，程序开菜单点了
「全部激活」、拖滑条、二次确认都走完（`✅ 二次确认完成`），随后
`✅ 全部激活完成（后台实测校正），剩余估算 28 分钟` —— 「估算」说明后台那一次一个倒计时
都没读到，于是 `_tower_active_slots` 原样停在续延之前读到的「全关」。
「塔台全开时仅停机位」那条规则只看这份槽位账，账说没开，任务表就照旧排 pending_approach；
可塔台已经把进场的活儿接走了，那块屏幕上的黄底按钮不是落地许可 —— 结果 17 分钟里
一次 `点击降落` 都没有，全程 `进场超时` + 防卡死 6/6 走满两轮。

钉三件事：
1. 读得出数字就按数字记槽位账（`_finish_tower_delay` 是唯一写这份账的地方）。
2. 一个数字都没读到时，把复查提前到 TOWER_DEFER_SEC 之后，别把「无证据」当「已确认」
   沿用二十几分钟。
3. 进场连续点不到降落时，日志要能看出程序以为塔台是开着还是关着的（槽位账 + 三个开关），
   并且这行不许喂防卡死计数。

跑法：python bridge/test_tower_delay_ledger.py（非零退出码 = 用例失败）
"""
import inspect
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))

from main_adb import WoaBot  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def ledger_bot(logs):
    b = WoaBot(log_callback=lambda m: logs.append(m), config_callback=None,
               instance_id=1)
    b.sleep = lambda s: None
    b.enable_auto_delay = True
    b.auto_delay_units = 3                 # 30 分钟一档
    b.enable_filter_stand_only_when_tower_open = True   # NGO 档就是这个配置
    b._tower_active_slots = [False, False, False, False]   # 续延前读到「全关」
    b._tower_disabled = True
    return b


print("=== 1) 读得出数字：按数字记槽位账，长排程不变")
logs = []
b = ledger_bot(logs)
post = [1850, 1790, 1700, 1660]
b._finish_tower_delay(True, post, [None, None, None, None], 30, time.time())
check(b._tower_active_slots == [True, True, True, True],
      "四个控制器都读到正数 → 槽位账全开（实得 %r）" % (b._tower_active_slots,))
check(b._tower_was_active is True, "账上记「塔台开过」，将来关闭时才谈得上恢复筛选")
check(b._tower_delay_deadline > time.time() + 15 * 60,
      "读到数字就照实测剩余长排程（实得 %.0fs）"
      % (b._tower_delay_deadline - time.time()))
check(not any("补一次复查" in l for l in logs), "读到数字时不许多排复查：%r" % (logs,))

logs1b = []
b1b = ledger_bot(logs1b)
b1b._finish_tower_delay(True, [1850, None, None, None],
                        [None, None, None, None], 30, time.time())
check(b1b._tower_active_slots == [True, False, False, False],
      "只读到 1 号就记 1 号，别把没读到的槽位算成开启（实得 %r）"
      % (b1b._tower_active_slots,))

print("=== 2) 一个数字都没读到：排短复查，不许沿用「无证据」")
logs2 = []
b2 = ledger_bot(logs2)
b2._finish_tower_delay(None, [None, None, None, None],
                       [None, None, None, None], 30, time.time())
check(b2._tower_delay_deadline <= time.time() + b2.TOWER_DEFER_SEC + 0.5,
      "估算路径要把复查提前到 %.0fs 内（实得 %.0fs）"
      % (b2.TOWER_DEFER_SEC, b2._tower_delay_deadline - time.time()))
check(any("没读到任何倒计时" in l for l in logs2),
      "提前复查要留一行，否则日志看起来像已经排到 20 分钟后（%r）" % (logs2,))
check(not any("⚠️" in l or "超时" in l for l in logs2),
      "这行不带 ⚠️/超时，不许有资格喂防卡死：%r" % (logs2,))
check(b2._tower_active_slots == [False, False, False, False],
      "没证据时不许编造槽位账（实得 %r）" % (b2._tower_active_slots,))
check(b2._tower_ledger_verify is True, "提前复查要挂上「只补账不续延」的旗标")

print("=== 3) 反证：旧写法只排程、不记槽位账 —— 现场那 17 分钟就是这么来的")


def naive_finish(bot, post):
    """修复前的 _finish_tower_delay：读完数字只用来排下一次续延，槽位账一个字不写。"""
    got = [t for t in post if t is not None and t > 0]
    remaining = min(got) if got else 0
    bot._tower_delay_deadline = time.time() + max(60.0, remaining - 300)


b3 = ledger_bot([])
naive_finish(b3, post)
check(b3._tower_active_slots == [False, False, False, False],
      "反证：旧写法读到了 4/4 的数字，账上却还是「全关」")


def stand_only_gate(bot):
    """照抄 _periodic_15s_check 里那条规则的判据。"""
    return bot.enable_filter_stand_only_when_tower_open and all(bot._tower_active_slots)


check(stand_only_gate(b3) is False, "反证：同一次读数，旧写法下「仅停机位」那条规则不成立")
check(stand_only_gate(b) is True,
      "新写法用同一份 post_times，规则成立 —— 塔台接走的活儿不再排进场")

print("=== 4) 写这份账的只有一处，别让两条路径各写一套")
fsrc = inspect.getsource(WoaBot._finish_tower_delay)
asrc = inspect.getsource(WoaBot._collect_tower_async_measure)
ssrc = inspect.getsource(WoaBot._finish_tower_delay_success)
check("self._tower_active_slots = [t is not None and t > 0 for t in post_times]"
      in fsrc, "槽位账由 _finish_tower_delay 写（三条路径共用它）")
check("self._tower_active_slots" not in asrc,
      "_collect_tower_async_measure 不再自己写一份（原来只有它有，估算路径漏记）")
check("self._tower_active_slots" not in ssrc,
      "_finish_tower_delay_success 的同步兜底也不再自己写一份")
check("self.TOWER_DEFER_SEC" in fsrc, "短复查用的是同一个 TOWER_DEFER_SEC")

print("=== 5) 进场点不到降落时，日志要能区分「程序以为塔台没开」和真坏了")
logs5 = []
b5 = ledger_bot(logs5)
check(b5._approach_click_miss_streak == 0, "计数在 init 里就有初值")
for n in range(1, 12):
    b5._approach_click_miss_streak = n
    b5._note_approach_blocked()
printed = [l for l in logs5 if "没点到降落" in l]
check(len(printed) == 2,
      "第 1 次和第 10 次各报一行，中间不刷屏（实得 %d 行）" % len(printed))
check("连续 1 次" in printed[0] and "连续 10 次" in printed[1],
      "报的是累计次数（%r）" % (printed,))
for key in ("活跃槽=", "已确认关闭=", "全开仅机位=", "自动续延=", "视角2D="):
    check(key in printed[1], "诊断行带 %s" % key)
check("活跃槽=无" in printed[0], "槽位账全关时报「无」，一眼能看出账没写上")
check(not any("⚠️" in l or "超时" in l for l in logs5),
      "诊断行不带 ⚠️/超时（那两个字会让它喂防卡死计数）：%r" % (logs5,))

b5._tower_active_slots = [True, True, True, True]
b5._approach_click_miss_streak = 20
logs5b = []
b5.log = lambda m: logs5b.append(m)
b5._note_approach_blocked()
check("活跃槽=1,2,3,4" in logs5b[0], "账写上了就该在诊断行里看得见（%r）" % (logs5b,))

print("=== 6) 点出去一下就把连击失败计数归零，且接线在进场超时那一步")
b6 = ledger_bot([])
b6._approach_click_miss_streak = 7
b6._current_task = None          # 没有任务指纹：走到早退，但归零已在早退之前
b6._arm_landing_label("C")
check(b6._approach_click_miss_streak == 0,
      "点过降落就归零（实得 %r）" % b6._approach_click_miss_streak)
ta = inspect.getsource(WoaBot.handle_approach_task)
check("self._approach_click_miss_streak += 1" in ta
      and "self._note_approach_blocked()" in ta,
      "handle_approach_task 的超时出口负责累加并打诊断行")
asrc2 = inspect.getsource(WoaBot._arm_landing_label)
check(asrc2.index("self._approach_click_miss_streak = 0")
      < asrc2.index("if not fp:"),
      "归零排在早退之前：没有任务指纹的那几次点击也算点过")

print("=== 7) 补账那一趟只读不动手：不许把补账当成到期续延再花一份银币")
closed = []


def verify_bot(flag):
    """一台刚把 deadline 排到补账时刻的假机：菜单能开、四个倒计时都读得出 300s。

    300s 压在「跳过门槛」420s 之下（新门槛 = 300 下限 + 120 余量）：补账那趟若没有
    旗标，就会真的走一次付费续延。用低于门槛的读数，才能继续钉「有没有旗标」这件事。
    """
    b = ledger_bot([])
    b._tower_delay_deadline = time.time() - 1
    b._tower_ledger_verify = flag
    b._tower_active_slots = [False, False, False, False]
    b._collect_tower_async_measure = lambda: False
    b._init_tower_countdown = lambda: inits.append(1)
    b._is_main_interface_ready = lambda **kw: True
    b._is_tower_icon_visible = lambda *a, **kw: True
    b._open_tower_menu = lambda **kw: True
    b._read_tower_times = lambda **kw: [300, 300, 300, 300]
    b._close_tower_menu = lambda **kw: closed.append(1)
    b._perform_tower_delay = lambda **kw: delays.append(1)
    return b


inits, delays = [], []
logs7 = []
b7 = verify_bot(True)
delays = []
b7.log = lambda m: logs7.append(m)
b7._check_tower_countdown()
check(delays == [], "补账那趟不许调 _perform_tower_delay（实得 %d 次）" % len(delays))
check(b7._tower_active_slots == [True, True, True, True],
      "但槽位账必须写上（实得 %r）" % (b7._tower_active_slots,))
check(b7._tower_ledger_verify is False, "旗标一次即收，不许吞掉将来合法的续延")
check(any("槽位账已按这次读数补上" in l for l in logs7),
      "补账成功要留一行（%r）" % (logs7,))
check(0 < b7._tower_delay_deadline - time.time() <= 120,
      "按实测剩余重排下一次进场（300s 读数 → 60s 后复查，实得 %.0fs）"
      % (b7._tower_delay_deadline - time.time()))
check(inits == [], "补账那趟不许回头调启动初始化")

# 反证：05:25:41 现场就是没有这面旗标 —— 同一份读数，它顺手又激活了一次。
# 新门槛 420s 下 300s 会被判「不够」；旗标仍是阻止「补账」变「付费续延」的唯一开关，
# 所以保留旗标，只把读数换到门槛之下。
delays = []
b7b = verify_bot(False)
b7b._check_tower_countdown()
check(len(delays) == 1,
      "反证：没有旗标时同一份读数会走「到期续延」（实得 %d 次）—— 现场那次白花一份银币"
      % len(delays))

print("=== 8) 现读基线没数字时，续延量的基准时刻只能是现在（不许跨小时/跨机场倒推）")
finished = []


def delay_bot(baseline, stale_ts, stale_left):
    b = ledger_bot([])
    b.sleep = lambda s: None
    b._tower_last_remaining = stale_left
    b._tower_last_remaining_ts = stale_ts
    b._do_delay_all = lambda target: True
    b._close_tower_menu = lambda **kw: None
    b._finish_tower_delay_success = lambda pre, target, ts: finished.append(
        {"pre": list(pre), "ts_age": time.time() - ts})
    b._perform_tower_delay(menu_already_open=True, baseline_times=baseline)
    return b


# 现场形状：05:26 在同一个机场激活时实测过 59 分钟，75 分钟后塔台已关、这次现读全空
stale = time.time() - 75 * 60
delay_bot([None, None, None, None], stale, 3540)
check(len(finished) == 1 and finished[0]["ts_age"] < 5,
      "现读全空 → 基准时刻取现在（实得 %.0fs 前）" % (finished[0]["ts_age"] if finished else -1))
finished.clear()
delay_bot([1700, 1700, 1700, 1700], stale, 3540)
check(len(finished) == 1 and 74 * 60 < finished[0]["ts_age"] < 76 * 60,
      "反证：现读得到数字时仍按上次实测的时刻倒推（实得 %.0fs 前）"
      % (finished[0]["ts_age"] if finished else -1))

b8 = ledger_bot([])
b8._tower_last_remaining = 1700
b8._tower_last_remaining_ts = time.time() - 60
b8._reinit_tower_for_airport()
check(b8._tower_last_remaining is None and b8._tower_last_remaining_ts == 0.0,
      "换机场要把上一个机场的剩余实测一起清掉（实得 %r/%r）"
      % (b8._tower_last_remaining, b8._tower_last_remaining_ts))
check(b8._tower_ledger_verify is False, "换机场不许留下待补账的旗标")

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

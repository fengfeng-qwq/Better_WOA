# -*- coding: utf-8 -*-
"""轮转切机场后：塔台账清零 + 排延后复查，右栏筛选交给下一圈（不碰设备/模型）。

钉住三次复发各自的根因：

1. 切成功后只归零两个防卡死节拍，塔台判定状态与不起飞策略仍沿用上一个机场的结论，
   后续机场整轮不重检测。→ 修复：helper 先归零，再把 deadline 排到将来。
2. 修复 1 时就地调 `_periodic_15s_check(force=True)` 补查筛选，而本方法正是从
   `_periodic_15s_check`（经 `_airport_rotation_check`）被调起的——重入；外层还拿切换前
   那张旧帧再跑一遍筛选，把刚设好的右栏改坏。→ 修复：helper 只置
   `_filter_recheck_pending`，`_airport_rotation_check` 返回 True 让外层立即收手。
3. 修复 1 时 helper 就地调 `_init_tower_countdown()`，而切换刚落地那一秒画面还在
   3D→2D 的过渡里（2026-11-15 04:32 SXM→NGO 现场：+0.12s 读到「图标全灰」，+0.57s
   才发现视角仍是 3D），那条短路又排在 `_is_main_interface_ready` **前面**，等于拿过渡
   帧定塔台状态，判成「已关闭」还会让下一圈立刻开菜单做整套「全部激活」，跟视角切换、
   右栏补查抢同一块屏幕。→ 修复：helper 不碰设备，只排 TOWER_DEFER_SEC 的延后复查，
   交给带守卫的 `_check_tower_countdown`（它不在主界面时会自己再延后）。

反证（缺了它上面那些断言就是写给空气的）：
  §2 旧路径（只归零两个节拍）把上一个机场的塔台结论原样留给新机场。
  §3b deadline 留 0.0（修复 3 之前的值）会让 `_check_tower_countdown` 每圈重入初始化。
  §5 把 `_airport_rotation_check` 退回「不报告切换」（旧行为），外层就会拿旧帧查筛选。

跑法：python bridge/test_rotation_tower_reinit.py（非零退出码 = 用例失败）
"""
import inspect
import os
import sys
import time

import numpy as np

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


SEG = [{"airport": "ZRH", "minutes": 45}, {"airport": "HKG", "minutes": 30}]


def stale_bot(logs):
    """一台停在 ZRH、塔台判定状态全是「上一个机场读出来的」假机。

    不接 adb / textocr：切换动作本身用假 `_switch_airport` 顶掉，设备侧读取一律不进
    helper（新设计的要点就是 helper 不碰设备）。
    """
    b = WoaBot(log_callback=lambda m: logs.append(m), config_callback=None,
               instance_id=1)
    b.running = True
    b.paused = False
    b.sleep = lambda s: None
    b.airport_current = "ZRH"
    b.set_airport_rotation(True, SEG)
    base = time.time()
    b.airport_rotation_plan.due(base, False, "ZRH")
    b.airport_rotation_plan._next_switch_at = time.time() - 1
    b.airport_rotation_plan._seg_start = time.time() - 45 * 60
    # ZRH（上一个机场）留下的陈旧塔台/不起飞判定状态
    b._tower_delay_deadline = time.time() + 1800
    b._tower_disabled = True
    b._tower_active_slots = [True, True, True, True]
    b._tower_was_active = True
    b._tower_off_force_mode1 = True
    b._tower_none_read_count = 2
    b._tower_icon_miss = 1
    b._tower_open_fail_streak = 2
    b._no_takeoff_last_strategy = 'landing_stand_cycle'
    b._no_takeoff_strategy_stable_count = 5

    def fake_switch(target):
        b.airport_current = target
        return True
    b._switch_airport = fake_switch
    return b


print("=== 1) 切成功后：状态清零、复查排到将来、helper 一个设备调用都不发")
logs = []
b = stale_bot(logs)
init_seen = []
periodic_seen = []
b._init_tower_countdown = lambda: init_seen.append(1)
b._periodic_15s_check = lambda **kw: periodic_seen.append(kw)
b._filter_recheck_pending = False
before = time.time()
ret = b._airport_rotation_check()
after = time.time()

check(ret is True, "切成功要返回 True，让外层知道手里那帧过期了（实得 %r）" % ret)
check(b.airport_current == "HKG", "到点真切到 HKG（实得 %r）" % b.airport_current)
check(b._tower_off_force_mode1 is False, "旧机场的 _tower_off_force_mode1 已归零")
check(b._no_takeoff_last_strategy == 'stand_only'
      and b._no_takeoff_strategy_stable_count == 0,
      "不起飞策略已归零重推导（实得 %r/%r）"
      % (b._no_takeoff_last_strategy, b._no_takeoff_strategy_stable_count))
check(b._tower_disabled is False and b._tower_was_active is False
      and b._tower_active_slots == [False, False, False, False],
      "塔台活跃/关闭/曾开启状态都归零，不继承 ZRH 的结论")
check(before + b.TOWER_DEFER_SEC <= b._tower_delay_deadline
      <= after + b.TOWER_DEFER_SEC + 0.5,
      "复查排在 %.0fs 之后（实得 %.1fs）"
      % (b.TOWER_DEFER_SEC, b._tower_delay_deadline - time.time()))
check(b._tower_delay_deadline > 0.0, "deadline 不许留 0.0（留 0 = 每圈重入初始化）")
check(init_seen == [],
      "helper 不许就地调 _init_tower_countdown（那会拿 3D 过渡帧定塔台状态）")
check(periodic_seen == [],
      "helper 不许就地重入 _periodic_15s_check（实得 %r）" % (periodic_seen,))
check(b._filter_recheck_pending is True,
      "右栏筛选要置 _filter_recheck_pending，交给下一圈用新帧补查")
check(any("[轮转] 第 2 段 ZRH→HKG" in l for l in logs),
      "轮转那一行日志照旧（%r）" % (logs,))
check(any("塔台状态已清零" in l and "8s 后按新机场重读" in l for l in logs),
      "要留一行说清楚复查排在几秒后（%r）" % (logs,))
check(not any("⚠️" in l or "超时" in l for l in logs),
      "本段日志不带 ⚠️/超时（免得喂防卡死）：%r" % (logs,))

print("=== 2) 反证：旧路径（只归零两个节拍）把 ZRH 的塔台结论原样留给 HKG")
logs2 = []
b2 = stale_bot(logs2)


def naive_ok_branch(bot):
    """修复前 ok 分支的全部动作：只归零两个防卡死节拍。"""
    bot.last_seen_main_interface_time = time.time()
    bot.last_periodic_check_time = 0.0


b2.airport_current = "HKG"
naive_ok_branch(b2)
check(b2._init_tower_countdown is not None
      and b2._tower_off_force_mode1 is True
      and b2._no_takeoff_last_strategy == 'landing_stand_cycle'
      and b2._tower_delay_deadline > time.time() + 1700,
      "反证：旧路径既不清判定状态也不排新复查 —— §1 那些断言正是钉这件事")

print("=== 2b) 反证：deadline 留 0.0（修复 3 之前的值）会让塔台检查每圈重入初始化")
logs2b = []
b2b = WoaBot(log_callback=lambda m: logs2b.append(m), config_callback=None,
             instance_id=1)
b2b.enable_auto_delay = True
b2b._tower_delay_deadline = 0.0
reinit_calls = []
b2b._collect_tower_async_measure = lambda: False
b2b._init_tower_countdown = lambda: reinit_calls.append(1)
for _ in range(3):
    b2b._check_tower_countdown()
check(len(reinit_calls) == 1,
      "留 0.0 也只重入初始化一次，剩下的圈由自己排上的退避挡住（Better_WOA#5 之前"
      "是三圈三次：那条出口不留时间、不打日志，监控静默停摆）（实得 %d 次）"
      % len(reinit_calls))
check(b2b._tower_delay_deadline > time.time(),
      "重入过一次就必须把下一次排到将来（实得 %.1fs）"
      % (b2b._tower_delay_deadline - time.time()))
b2b._tower_delay_deadline = time.time() + b2b.TOWER_DEFER_SEC
reinit_calls.clear()
for _ in range(3):
    b2b._check_tower_countdown()
check(reinit_calls == [],
      "现在的设计：deadline 排在将来 → 一条初始化都不发，画面落定后由周期检查重读")

print("=== 3) 接线：helper 只清零+排延后，不碰设备；外层见切换即收手")
src = inspect.getsource(WoaBot._airport_rotation_check)
check("self._reinit_tower_for_airport()" in src,
      "_airport_rotation_check 的 ok 分支必须调 _reinit_tower_for_airport")
check(src.index("self.last_periodic_check_time = 0.0")
      < src.index("self._reinit_tower_for_airport()"),
      "helper 排在两个节拍归零之后（同一 ok 分支内）")
check("return True" in src, "切换发生要返回 True（外层据此收手）")
hsrc = inspect.getsource(WoaBot._reinit_tower_for_airport)
check("self._init_tower_countdown(" not in hsrc,
      "helper 不许调 _init_tower_countdown（切换刚落地那 1s 画面还在 3D→2D 过渡里）")
check("self._periodic_15s_check(" not in hsrc,
      "helper 不许再就地调 _periodic_15s_check（那就是重入 + 旧帧改坏新筛选的根因）")
check(hsrc.index("self._tower_off_force_mode1 = False")
      < hsrc.index("self._tower_delay_deadline = time.time() + self.TOWER_DEFER_SEC"),
      "helper 必须先归零判定状态、再排延后复查")
check("self._filter_recheck_pending = True" in hsrc,
      "helper 末尾置 _filter_recheck_pending（延迟补查）")
check("self.TOWER_DEFER_SEC" in inspect.getsource(WoaBot._check_tower_countdown),
      "带守卫的那条路用的必须是同一个 TOWER_DEFER_SEC，不是散着的 8.0")
psrc = inspect.getsource(WoaBot._periodic_15s_check)
check("if self._airport_rotation_check():" in psrc,
      "外层周期检查必须接住轮转返回值，切换发生即 return，不再拿旧帧判视角/筛选")

print("=== 3b) 三个消费者都关着时，延后复查不会变成空头支票")
logs3 = []
b3 = stale_bot(logs3)
b3.module_flags['lifecycle'] = False
b3.enable_auto_delay = False
b3.enable_filter_stand_only_when_tower_open = False
b3._airport_rotation_check()
check(any("期间不会自动重读" in l for l in logs3),
      "复查没人跑时要说明白，别让日志看起来像已经排好了（%r）" % (logs3,))
logs3b = []
b3b = stale_bot(logs3b)
b3b.enable_filter_stand_only_when_tower_open = True
b3b._reinit_tower_for_airport()
check(not any("期间不会自动重读" in l for l in logs3b),
      "有消费者时不许报这条（%r）" % (logs3b,))

print("=== 4) 切换后的画面判据：外层拿到的是新帧，不是切换前的旧帧")


class MiniAdb(object):
    def __init__(self, frame):
        self.frame = frame

    def get_screenshot(self, force_method=None):
        return self.frame

    def get_screenshot_cached(self, max_age_ms=50):
        return self.frame

    def locate_image(self, path, confidence=0.8, screen_image=None):
        return None

    def click(self, x, y, random_offset=5):
        pass


NEW_FRAME = np.zeros((900, 1600, 3), np.uint8)   # 切换后假机交出的新帧
OLD_FRAME = np.zeros((900, 1600, 3), np.uint8)   # 切换前 caller 手里那张


def filter_bot(logs):
    b = stale_bot(logs)
    b.adb = MiniAdb(NEW_FRAME)
    b._airport_identity_check = lambda screen=None: None
    b._main_anchor_on = lambda screen=None: True
    b._ensure_view_mode = lambda screen=None: False
    return b


logs4 = []
b4 = filter_bot(logs4)
ensure4 = []
b4._ensure_filter_menu_open = lambda frame=None: ensure4.append(frame)
b4._filter_recheck_pending = False
b4._periodic_15s_check(screen=OLD_FRAME)
check(ensure4 == [],
      "切换发生即收手，外层不拿旧帧查筛选（实得 %d 次）" % len(ensure4))
check(b4._filter_recheck_pending is True, "筛选留给下一圈补查")
check(b4.airport_current == "HKG", "机场确实切过去了")

logs5 = []
b5 = filter_bot(logs5)
b5._airport_rotation_check = lambda: False   # 旧行为：不报告切换
ensure5 = []
b5._ensure_filter_menu_open = lambda frame=None: ensure5.append(frame)
b5._periodic_15s_check(screen=OLD_FRAME)
check(any(f is OLD_FRAME for f in ensure5),
      "反证：旧行为下外层确实拿切换前的旧帧查了筛选 —— §4 上面那条断的正是这件事")

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

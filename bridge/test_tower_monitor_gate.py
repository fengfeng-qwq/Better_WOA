# -*- coding: utf-8 -*-
"""塔台状态缓存的生产者必须跟着消费者跑（2026-11-08 现场）。

现场：lifecycle 模块关 + 自动续延关 + 「塔台全开时仅停机位」开。启动初始化不受门控地
把 4/4 活跃写进 _tower_active_slots，并排了 156s 后复查；但唯一周期复查入口
(_do_main_loop 里 _tower_check_should_run() 门) 被 lifecycle/续延双关挡掉 → 复查永远
不跑 → 塔台到期关闭后缓存仍是 4/4 → 筛选每 15s 拿过期缓存强制模式2。

钉两件事：
1) 门必须认「仅停机位」这个消费者：它开着就要跑复查（与续延同一条道理）。
2) 监控模式读到全关后必须重新排退避，否则新放行的复查跑一次就死（deadline 留 0），
   功能退化成"只认启动那一眼"。

不需要设备：WoaBot.__init__ 只置属性；_check_tower_countdown 的 I/O 全换成桩。
跑法：python bridge/test_tower_monitor_gate.py（非零退出码 = 用例失败）
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "engine"))
from main_adb import WoaBot  # noqa: E402


def make_bot(lifecycle=False, auto_delay=False, stand_only=False):
    b = WoaBot(log_callback=lambda m: None, config_callback=None, instance_id=1)
    b.module_flags['lifecycle'] = lifecycle
    b.enable_auto_delay = auto_delay
    b.enable_filter_stand_only_when_tower_open = stand_only
    return b


def check(cond, msg):
    if not cond:
        print("FAIL: %s" % msg)
        sys.exit(1)
    print("ok: %s" % msg)


# 1) 门的真值表：消费者开着就必须跑
check(make_bot(lifecycle=True)._tower_check_should_run() is True,
      "lifecycle 开 → 跑")
check(make_bot(auto_delay=True)._tower_check_should_run() is True,
      "续延开 → 跑")
check(make_bot(stand_only=True)._tower_check_should_run() is True,
      "仅停机位开 → 必须跑复查（旧代码这里是 False，缓存会 rot）")
check(make_bot()._tower_check_should_run() is False,
      "三个都关 → 不跑")

# 2) 监控模式读到全关：清缓存 + 重新排退避（不许把 deadline 留成 0）
b = make_bot(stand_only=True)
b._tower_active_slots = [True, True, True, True]
b._tower_was_active = True
b.enable_cancel_stand_filter = True
b._tower_delay_deadline = time.time() - 1
b._collect_tower_async_measure = lambda: None
b._is_main_interface_ready = lambda **kw: True
b._is_tower_icon_visible = lambda *a, **kw: True
b._open_tower_menu = lambda **kw: True
b._read_tower_times = lambda **kw: [0, 0, 0, 0]
b._close_tower_menu = lambda **kw: None
before = time.time()
check(b._check_tower_countdown() is True, "监控模式到期跑了一圈")
check(b._tower_active_slots == [False, False, False, False], "全关要清缓存")
check(b._tower_disabled is True, "全关要标记关闭")
check(b._tower_off_force_mode1 is True, "曾经活跃过 → 要求恢复模式1")
check(b._tower_delay_deadline > before, "全关后必须重新排退避，否则复查跑一次就死")

# 3) 运行时关掉续延：deadline 必须留成正的过期时刻，而不是 0.0
# 界面文案（copy.dart「关 = 只盯着塔台状态」）承诺关续延后监控还在；旧代码写 0.0，
# 下一圈只有 enable_auto_delay 才肯重新初始化，于是监控永久静默停摆。
b = make_bot()
b.enable_auto_delay = True
b._tower_delay_deadline = 0.0
b.set_auto_delay_enabled(False)
check(b._tower_delay_deadline > 0,
      "关续延后 deadline 必须是正的过期时刻（旧代码留 0.0，实得 %r）"
      % (b._tower_delay_deadline,))

# 4) 续延关 + deadline 仍为 0.0（旧状态/初始化失败）：这一圈也要自己排退避并留一行，
# 否则 _check_tower_countdown 每圈都从同一个静默出口返回，状态监控永远不恢复。
logs = []
b = make_bot(stand_only=True)
b.log = lambda m: logs.append(m)
b._tower_delay_deadline = 0.0
b._collect_tower_async_measure = lambda: None
before = time.time()
check(b._check_tower_countdown() is False, "deadline=0.0 + 续延关：这一圈不进场")
check(b._tower_delay_deadline > before,
      "这一圈没排上程也必须退避到将来（旧代码留 0.0，实得 %r）"
      % (b._tower_delay_deadline,))
check(any("再确认塔台状态" in l for l in logs),
      "退避要留一行说明，不能继续静默（日志 %r）" % (logs,))
check(not any("超时" in l or "⚠️" in l for l in logs),
      "这行不带 ⚠️/超时，不许有资格喂防卡死：%r" % (logs,))

print("ALL PASS")

# -*- coding: utf-8 -*-
"""续延成功后部分控制器还没刷新时，下一次进场不能退化成 60 秒（2026-11-22 HKG 现场）。

现场（2026-11-22 13:16:55 HKG）：`✅ 全部激活完成，实测剩余 2 分钟，1 分钟后再续延`。
3 分 51 秒后真实读数是 1721s —— 30 分钟明明到账了，排程却按「还剩 2 分钟」排，60 秒
后又进场。原因不是 `_delay_grew` 判错（它只要任一格变大就算成功），而是排程用
`min(got)`：付费后截图早于面板逐个重绘，部分格还是旧值，`min` 必然取到旧格。

判定（i 读太早 vs ii min 语义错）：若只是读太早、四格全旧，`_delay_grew` 会返回 False
并走「倒计时未变长」，不会打「实测剩余」；能打出「实测剩余 2 分钟」说明至少一格已
刷新、其余仍旧 → 主因是 ii。读太早是诱因，只重读一次也不能保证四格全刷新。

钉三件事：
1. `pre=[178×4]`、`post=[1953,178,178,178]`（部分刷新）→ 下一次进场按真实到账后的
   剩余排（≈1953-300=1653s），不得 floor 到 60s。
2. `post` 全部刷新（[1953×4]）→ 仍按 min(got)=1953 排。
3. `post` 全 None → 保持原有「短复查 + 补账旗标」兜底，别把这条链改坏。

跑法：python bridge/test_tower_delay_partial_refresh.py（非零退出码 = 用例失败）
"""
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


def make_bot(pre):
    logs = []
    b = WoaBot(log_callback=logs.append, config_callback=None, instance_id=1)
    b.sleep = lambda s: None
    b.enable_auto_delay = True
    b.auto_delay_units = 3
    b._tower_active_slots = [False, False, False, False]
    b._tower_disabled = True
    b._tower_was_active = False
    b._tower_ledger_verify = False
    b._tower_delay_deadline = 0.0
    return b, logs


print("=== 1) 部分刷新：min(got) 会取到旧格 178s，新逻辑要按到账后的 1953s 排")
b, logs = make_bot([178, 178, 178, 178])
ts = time.time()
b._finish_tower_delay(True, [1953, 178, 178, 178],
                      [178, 178, 178, 178], 30, ts)
wait = b._tower_delay_deadline - time.time()
check(1600 < wait < 1700,
      "下一次进场应落在 ≈1953-300=1653s，不得 floor 到 60s（实得 %.0fs）" % wait)
check(any("部分刷新" in l and "估算剩余" in l for l in logs),
      "日志要说明这是部分刷新后的估算（%r）" % (logs,))
check(b._tower_active_slots == [True, True, True, True],
      "槽位账仍按同一份 post_times 写（实得 %r）" % (b._tower_active_slots,))

print("=== 2) 全部刷新：仍按 min(got)=1953 排，不走估算")
b, logs = make_bot([178, 178, 178, 178])
b._finish_tower_delay(True, [1953, 1953, 1953, 1953],
                      [178, 178, 178, 178], 30, time.time())
wait = b._tower_delay_deadline - time.time()
check(1600 < wait < 1700, "全刷新时 wait ≈1653s（实得 %.0fs）" % wait)
check(not any("部分刷新" in l for l in logs),
      "全刷新时不许误报部分刷新（%r）" % (logs,))

print("=== 3) post 全 None：保持原有短复查 + 补账旗标，不许沿用长排程")
b, logs = make_bot([178, 178, 178, 178])
b._finish_tower_delay(None, [None, None, None, None],
                      [178, 178, 178, 178], 30, time.time())
check(b._tower_delay_deadline <= time.time() + b.TOWER_DEFER_SEC + 0.5,
      "全 None 要把复查提前到 %.0fs 内（实得 %.0fs）"
      % (b.TOWER_DEFER_SEC, b._tower_delay_deadline - time.time()))
check(b._tower_ledger_verify is True, "全 None 要挂上只补账不续延的旗标")
check(any("没读到任何倒计时" in l for l in logs),
      "全 None 要留一行说明（%r）" % (logs,))
check(b._tower_active_slots == [False, False, False, False],
      "全 None 不许编造槽位账（实得 %r）" % (b._tower_active_slots,))

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

# -*- coding: utf-8 -*-
"""暂停/恢复必须顺延塔台 deadline，且手按暂停也要走引擎的 pause()/resume()（2026-11-22 HKG 现场）。

现场（2026-11-22 13:17:39 暂停 → 13:20:44 恢复）：暂停 185.6 秒期间 deadline 照旧过期，
恢复后主循环第一圈（`run_loop.py:230` 是 `_check_tower_countdown()` 的唯一调用点）立刻
判定「延时续延到期」并点「全部激活」——玩家暂停本来就是为了不自动买东西。

钉四件事：
1. 恢复时把「暂停时长」加到 deadline 上（选项 b）：deadline 在暂停开始时还没到期，
   就整体后移暂停时长；已经过期的，至少推到 now + TOWER_DEFER_SEC，绝不当圈进场。
2. 反证：不调整 deadline 的旧形状，同一份读数会立刻调 `_perform_tower_delay`。
3. `pause()`/`resume()` 留 ⏸️/▶️ 日志，且 `_check_paused` 的阻塞语义不变。
4. 桥的 `bot.pause` RPC 走 `bot.pause()`/`bot.resume()`，不再直接改 `bot.paused`。

跑法：python bridge/test_tower_pause_resume.py（非零退出码 = 用例失败）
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


def make_bot():
    logs = []
    b = WoaBot(log_callback=logs.append, config_callback=None, instance_id=1)
    b.running = True
    b.paused = False
    b.enable_auto_delay = True
    b.auto_delay_units = 3
    b._tower_paused_at = 0.0
    b._tower_delay_deadline = 0.0
    b._tower_active_slots = [True, True, True, True]
    b._tower_disabled = False
    b.sleep = lambda s: None
    b._collect_tower_async_measure = lambda: False
    b._init_tower_countdown = lambda: None
    b._is_main_interface_ready = lambda **kw: True
    b._is_tower_icon_visible = lambda *a, **kw: True
    b._open_tower_menu = lambda **kw: True
    b._read_tower_times = lambda **kw: [178, 178, 178, 178]
    b._close_tower_menu = lambda **kw: None
    calls = []
    b._perform_tower_delay = lambda **kw: calls.append(1)
    return b, calls, logs


print("=== 1) 恢复时顺延：暂停 180s、暂停开始时 deadline 还剩 80s → 恢复后约 80s")
b, calls, logs = make_bot()
now = time.time()
b.paused = True
b._tower_paused_at = now - 180
b._tower_delay_deadline = now - 100       # 暂停开始时还剩 80s，恢复时已过期
b.resume()
shifted = b._tower_delay_deadline
check(b.paused is False, "resume() 解除暂停（实得 %r）" % (b.paused,))
check(60 < shifted - time.time() < 100,
      "deadline 必须顺延到约 80s 后，不能留在过去（实得 %.0fs）"
      % (shifted - time.time()))
before = b._tower_delay_deadline
b._check_tower_countdown()
check(calls == [], "恢复后这一圈不许打开塔台菜单/续延（实得 %d 次）" % len(calls))
check(b._tower_delay_deadline == before, "没到期时 deadline 不许被二次改写（实得 %.0fs）"
      % (b._tower_delay_deadline - time.time()))

print("=== 1b) 暂停开始时 deadline 已经过期：至少推到 now + TOWER_DEFER_SEC")
b, calls, logs = make_bot()
now = time.time()
b.paused = True
b._tower_paused_at = now - 180
b._tower_delay_deadline = now - 200       # 暂停开始前就已过期
b.resume()
wait_1b = b._tower_delay_deadline - time.time()
check(b.TOWER_DEFER_SEC - 1 <= wait_1b <= b.TOWER_DEFER_SEC + 1,
      "已过期时至少顺延 %.0fs，别当圈进场（实得 %.0fs）"
      % (b.TOWER_DEFER_SEC, wait_1b))

print("=== 2) 反证：不调整 deadline 的旧形状，同一份读数当圈就付费续延")
b, calls, logs = make_bot()
b.paused = False
b._tower_paused_at = 0.0
b._tower_delay_deadline = time.time() - 100
b._check_tower_countdown()
check(len(calls) == 1, "旧写法下 _perform_tower_delay 恰好被调 1 次（实得 %d 次）"
      % len(calls))
print("=== 3) 手按暂停/恢复要有 ⏸️/▶️ 痕迹，暂停起点要清零")
b, calls, logs = make_bot()
b.pause()
check(any("⏸️" in l for l in logs), "pause() 要留 ⏸️ 日志（%r）" % (logs,))
check(b._tower_paused_at > 0, "pause() 要记下暂停起点")
b.resume()
check(any("▶️" in l for l in logs), "resume() 要留 ▶️ 日志（%r）" % (logs,))
check(b._tower_paused_at == 0.0, "resume() 要把暂停起点清零（实得 %r）"
      % (b._tower_paused_at,))

print("=== 4) 源码闸：_check_paused 仍然阻塞等待，只是走出暂停后顺延")
src = inspect.getsource(WoaBot._check_paused)
check("while self.paused and self.running:" in src, "阻塞语义不许改")
check("self._note_pause_end()" in src, "走出暂停必须调用顺延入口")
check("self._filter_recheck_pending = True" in src, "补查旗标仍然保留")

print("=== 5) 桥的 bot.pause RPC 走 pause()/resume()，不再直接写 paused")
import bridge  # noqa: E402  （与 test_bot_state_events.py 同样的引入方式）

class FakeSink(object):
    def notify(self, method, params=None):
        return True


class FakeBot(object):
    def __init__(self):
        self.running = True
        self.paused = False
        self.calls = []

    def pause(self):
        self.calls.append("pause")
        self.paused = True

    def resume(self):
        self.calls.append("resume")
        self.paused = False


fake = FakeBot()
bridge.sink = FakeSink()
bridge.get_bot = lambda: fake
r1 = bridge.m_bot_pause({"paused": True})
r2 = bridge.m_bot_pause({"paused": False})
check(r1.get("paused") is True and fake.calls == ["pause", "resume"],
      "RPC 必须调用引擎 pause()/resume()（实得 %r）" % (fake.calls,))
check(r2.get("paused") is False, "继续后返回 paused=False（实得 %r）" % (r2,))

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

# -*- coding: utf-8 -*-
"""非主界面恢复：退出返回、标题页进场、50 次检测失败后暂停。"""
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


class FakeAdb:
    def __init__(self, state, transitions=None, scripted_screens=None):
        self.state = state
        self.transitions = transitions or {}
        self.scripted_screens = list(scripted_screens or [])
        self.clicks = []
        self.reads = 0

    def get_screenshot_cached(self, max_age_ms=0):
        self.reads += 1
        if self.scripted_screens:
            self.state = self.scripted_screens.pop(0)
        return self.state

    def click(self, x, y, random_offset=0):
        self.clicks.append((x, y))
        if (x, y) == (59, 55):
            self.state = self.transitions.get(self.state, self.state)
        elif (x, y) == (800, 840):
            self.state = "airport"
        elif (x, y) == (230, 825):
            self.state = "main"


def make_bot(adb):
    logs, events, sleeps = [], [], []
    bot = WoaBot(log_callback=logs.append,
                 config_callback=lambda key, value: events.append((key, value)),
                 instance_id=1)
    bot.running = True
    bot.paused = False
    bot.adb = adb
    bot.sleep = sleeps.append
    bot._test_sleeps = sleeps
    bot.log = logs.append
    bot._main_anchor_on = lambda screen: screen == "main"

    def locate(name, screen, confidence=0.8, region=None):
        if name == "back.png" and screen in ("route", "airport"):
            return (59, 55)
        if name == "game_start.png" and screen == "title":
            return (800, 840)
        return None

    def wait(name, region, timeout):
        current = {
            "main_interface.png": "main",
            "game_start.png": "title",
            "airport_start.png": "airport",
        }[name]
        if adb.state != current:
            return None
        return {
            "main_interface.png": (59, 53),
            "game_start.png": (800, 840),
            "airport_start.png": (230, 825),
        }[name]

    bot._locate_on_screen = locate
    bot._wait_for_template = wait
    return bot, logs, events


print("=== 1) 正常主界面不恢复、不点击")
adb = FakeAdb("main")
bot, logs, events = make_bot(adb)
check(bot._recover_non_main_interface("main") is True, "主界面直接成功")
check(adb.clicks == [] and not bot.paused, "主界面零点击且不暂停")

print("=== 2) 有退出按钮：点击后回主界面")
adb = FakeAdb("route", {"route": "main"})
bot, logs, events = make_bot(adb)
check(bot._recover_non_main_interface("route") is True, "退出后回主界面成功")
check(adb.clicks == [(59, 55)], "只点退出按钮（实得 %r）" % (adb.clicks,))
check(not bot.paused and events == [], "成功后不暂停、不发暂停事件")

print("=== 3) 有退出按钮：返回后到标题页，再完成两次开始")
adb = FakeAdb("route", {"route": "title"})
bot, logs, events = make_bot(adb)
check(bot._recover_non_main_interface("route") is True, "退出→标题页→机场→主界面成功")
check(adb.clicks == [(59, 55), (800, 840), (230, 825)],
      "点击顺序为退出、标题页开始、机场开始（实得 %r）" % (adb.clicks,))
check(not bot.paused, "完整恢复后不暂停")

print("=== 4) 有退出按钮：返回后既非主界面也非标题页，立即暂停")
adb = FakeAdb("route", {"route": "unknown"})
bot, logs, events = make_bot(adb)
check(bot._recover_non_main_interface("route") is False, "无法恢复时返回失败")
check(adb.clicks == [(59, 55)], "只点退出，不进入 50 次循环（实得 %r）" % (adb.clicks,))
check(bot.paused and events == [("paused", True)], "暂停并通知界面（实得 %r）" % (events,))

print("=== 5) 无退出按钮：标题页直接完成两次开始")
adb = FakeAdb("title")
bot, logs, events = make_bot(adb)
check(bot._recover_non_main_interface("title") is True, "标题页恢复成功")
check(adb.clicks == [(800, 840), (230, 825)], "依次点两次开始（实得 %r）" % (adb.clicks,))
check(not bot.paused, "成功后不暂停")

print("=== 6) 无退出按钮且非标题页：50 次全失败后暂停")
adb = FakeAdb("unknown", scripted_screens=["unknown"] * 50)
bot, logs, events = make_bot(adb)
check(bot._recover_non_main_interface("unknown") is False, "50 次失败返回失败")
check(adb.reads == 50, "恰好检测 50 次（实得 %d）" % adb.reads)
check(len(bot._test_sleeps) == 49 and all(s == 10.0 for s in bot._test_sleeps),
      "每次检测间隔 10 秒（实得 %r）" % sorted(set(bot._test_sleeps)))
check(adb.clicks == [] and bot.paused, "零点击并暂停（实得 %r）" % (adb.clicks,))

print("=== 7) 无退出按钮：第 5 次检测到标题页则提前恢复")
adb = FakeAdb("unknown", scripted_screens=["unknown"] * 4 + ["title"])
bot, logs, events = make_bot(adb)
check(bot._recover_non_main_interface("unknown") is True, "延迟出现标题页仍能恢复")
check(adb.reads == 5, "第 5 次命中后停止检测（实得 %d）" % adb.reads)
check(adb.clicks == [(800, 840), (230, 825)] and not bot.paused,
      "完成进场且不暂停（实得 %r）" % (adb.clicks,))

print("=== 8) 无退出按钮：等待期间回到主界面则直接继续")
adb = FakeAdb("unknown", scripted_screens=["unknown", "unknown", "main"])
bot, logs, events = make_bot(adb)
check(bot._recover_non_main_interface("unknown") is True, "等待期间回主界面成功")
check(adb.reads == 3 and adb.clicks == [] and not bot.paused,
      "第 3 次命中后零点击继续（reads=%d clicks=%r）" % (adb.reads, adb.clicks))

print("=== 9) 周期检查在恢复失败时不再尝试视角或筛选")
bot = WoaBot(log_callback=None, config_callback=None, instance_id=1)
bot.last_periodic_check_time = 0.0
bot._main_anchor_on = lambda screen: False
bot._recover_non_main_interface = lambda screen: False
bot._ensure_view_mode = lambda screen: (_ for _ in ()).throw(AssertionError("不应再检查视角"))
bot._periodic_15s_check(force_initial_filter_check=True, screen="unknown")
check(True, "恢复失败后周期检查安全返回")

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

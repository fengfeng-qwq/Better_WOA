# -*- coding: utf-8 -*-
"""启停两条通知必须把 paused 一起报回来。

用户报的是"暂停→停止→再启动，它还记得暂停"。根因有两半：
  1) 引擎的 start() 不清 paused（只有 stop() 清，main_adb.py:2123），
     Tk 是在 start_bot 里显式 var_paused.set(False)（gui_launcher.py:5497）；
  2) 桥的 running 通知不带 paused，而前端按 kind 二选一地合并，于是界面停在旧值上。
这里钉住第 1 条（桥侧）：启动前把 paused 清掉，并且通知里带上两个字段。
跑法：python bridge/test_bot_state_events.py（非零退出码 = 用例失败）
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bridge  # noqa: E402


class FakeSink(object):
    def __init__(self):
        self.notes = []

    def notify(self, method, params=None):
        self.notes.append((method, params or {}))
        return True


class FakeBot(object):
    def __init__(self):
        self.running = False
        self.paused = True          # 故意带着暂停态进来
        self.paused_at_start = None
        self.target_device = None
        self.stopped = False

    def set_device(self, serial):
        self.target_device = serial

    def start(self):
        self.paused_at_start = self.paused
        self.running = True
        self.paused = False         # 照抄引擎：stop() 才清，start() 不清

    def stop(self):
        self.running = False
        self.paused = False         # main_adb.py:2123


def _install(bot):
    """把 m_bot_start / m_bot_stop 会碰到的外部依赖换成假的。"""
    sink = FakeSink()
    bridge.sink = sink
    bridge._bot = bot
    bridge._cfg_now = lambda: {}
    bridge.get_bot = lambda: bot
    bridge.glue.connect_public_targets = lambda targets: []
    bridge.glue.parse_public_targets = lambda raw: []
    bridge.glue.try_mumu_adb = lambda serial, cfg: False
    bridge.glue.apply_config_to_bot = lambda b, cfg: {}
    return sink


def case_start_clears_paused():
    bot = FakeBot()
    sink = _install(bot)
    r = bridge.m_bot_start({"serial": "127.0.0.1:1"})
    state = [p for m, p in sink.notes if m == "state"]
    ok = (bot.paused_at_start is False
          and r.get("running") is True and r.get("paused") is False
          and state and state[-1].get("running") is True
          and state[-1].get("paused") is False)
    return ok, {"paused_at_start": bot.paused_at_start, "reply": r,
                "state": state[-1] if state else None}


def case_stop_reports_both():
    bot = FakeBot()
    _install(bot)
    bridge.m_bot_start({"serial": "127.0.0.1:1"})
    sink = _install(bot)          # 换个新 sink，只留这次停止产生的通知
    r = bridge.m_bot_stop({})
    state = [p for m, p in sink.notes if m == "state"]
    ok = (r.get("running") is False and r.get("paused") is False
          and state and "paused" in state[-1] and "running" in state[-1])
    return ok, {"reply": r, "state": state[-1] if state else None}


def main():
    checks = [("启动前清掉暂停，通知带 running+paused", case_start_clears_paused),
              ("停止通知同时带两个字段", case_stop_reports_both)]
    bad = 0
    for name, fn in checks:
        ok, info = fn()
        print("%-38s %s  %s" % (name, "PASS" if ok else "FAIL", info))
        bad += 0 if ok else 1
    print("failed=%d" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

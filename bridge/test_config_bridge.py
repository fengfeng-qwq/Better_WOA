# -*- coding: utf-8 -*-
"""_config_bridge 签名回归（不碰设备）：引擎的两参事件式回调必须接住。

2026-10-25 16:11 真机：前台自动暂停第一次触发 `config_callback("paused", True)`，
旧的一参签名直接 TypeError —— 每次前台暂停/恢复、每次防卡死自动停机都会炸一次
「运行出错」并丢通知。要钉住：
  · 一参与两参两种调用都不许抛
  · 四个真实事件键（paused/bot_stopped/mumu_path/auto_delay_enabled）逐一过
  · 两参时 data 里必须同时看得见键和值（UI 侧靠这句人肉对账）

跑法：python bridge/test_config_bridge.py（非零退出码 = 用例失败）
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
os.environ["WOA_DATA_DIR"] = ""
import bridge  # noqa: E402

fails = []
captured = []
bridge.emit_state = lambda **kw: captured.append(kw)


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


print("=== 1) 一参（Tk 老路：整份配置）")
try:
    bridge._config_bridge({"auto_delay_enabled": False})
    check(len(captured) == 1 and captured[0]["kind"] == "config",
          "一参调用不抛、照常 emit（实得 %r）" % (captured,))
except TypeError as e:
    check(False, "一参调用抛了 TypeError：%r" % (e,))

print("=== 2) 两参事件式：四个真机在用的键逐一过")
for key, val in [("paused", True), ("paused", False),
                 ("bot_stopped", "防卡死多次触发且自修复失败，已自动停止"),
                 ("mumu_path", r"E:\Program Files\Netease\MuMuPlayer-12.0"),
                 ("auto_delay_enabled", False)]:
    n = len(captured)
    try:
        bridge._config_bridge(key, val)
    except TypeError as e:
        check(False, "config_callback(%r, %r) 炸出 %r" % (key, val, e))
        continue
    got = captured[-1] if len(captured) > n else None
    ok = got and key in got.get("data", "") and str(val) in got.get("data", "")
    check(ok, "两参 (%r, %r) 的 data 要同时看得见键与值（实得 %r）"
          % (key, val, got and got.get("data")))

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

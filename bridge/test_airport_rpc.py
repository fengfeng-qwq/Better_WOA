# -*- coding: utf-8 -*-
"""T9 后半：机场档面板那两个 RPC（不碰设备、不碰模型）。

规格要的是"机场档管理（当前档、覆盖键编辑入口复用配置页控件）"，而写 airports.json
只有桥拿得住路径，所以桥要开 airports.get / airports.put 两个口。这三条口径必须钉住：

  · **只写 airports.json**：config.json 逐字节不许变（它和 Tk 共用，切档才是写它的角色）
  · **合并而不是整份替换**：面板一次只改一两个键，替换会把没在这一次改动里的键抹掉
  · 白名单外的键报成 refused 且不落盘 —— 用的是引擎切档同一个 `split_overrides`，
    所以"界面能存"和"切档会用"不可能脱钩
  · 不打到活的 bot 上：如实回 effective=next_switch，别让界面说"已生效"

跑法：python bridge/test_airport_rpc.py（非零退出码 = 用例失败）
"""
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
from core import paths  # noqa: E402

TMP = paths.tmp_dir()
SANDBOX = os.path.join(TMP, "airport_rpc_test")
os.environ["WOA_DATA_DIR"] = ""
import bridge  # noqa: E402
from core.airport_id import AirportStore, OVERRIDE_KEYS  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


class sandbox(object):
    """每个用例换一个 WOA_DATA_DIR，桥里的 _airports 单例跟着复位。"""

    def __enter__(self):
        self.dir = os.path.join(SANDBOX, "case_%d" % os.getpid())
        shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(self.dir)
        os.environ["WOA_DATA_DIR"] = self.dir
        with open(os.path.join(self.dir, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"auto_delay_enabled": False, "auto_delay_units": 3,
                       "speed_mode": True, "adb_path": r"E:\somewhere\adb.exe",
                       "modules": {"scanner": True}}, f, indent=4, ensure_ascii=False)
        self.config_bytes = open(os.path.join(self.dir, "config.json"), "rb").read()
        s = AirportStore(os.path.join(self.dir, "airports.json"))
        s.put_profile("ZRH", note="苏黎世",
                      overrides={"auto_delay_enabled": False, "auto_delay_units": 4})
        s.put_profile("BRI", note="布里斯班", overrides={"auto_delay_enabled": True})
        s.set_current("ZRH")
        bridge._airports = s
        self.events = []
        self.real_emit = bridge.emit_state
        bridge.emit_state = lambda **kw: self.events.append(kw)
        return self

    def __exit__(self, *a):
        bridge.emit_state = self.real_emit
        bridge._airports = None
        bridge._bot = None
        os.environ["WOA_DATA_DIR"] = ""
        shutil.rmtree(self.dir, ignore_errors=True)
        return False

    def cfg(self):
        return json.load(open(os.path.join(self.dir, "config.json"), encoding="utf-8"))

    def cfg_same(self):
        return open(os.path.join(self.dir, "config.json"), "rb").read() == self.config_bytes

    def ap(self):
        return json.load(open(os.path.join(self.dir, "airports.json"), encoding="utf-8"))


print("=== 1) airports.get：当前档、档位表、白名单都从桥里拿（界面不许抄）")
with sandbox() as sb:
    g = bridge.m_airports_get({})
    check(g["current"] == "ZRH", "当前档要报出来（实得 %r）" % (g["current"],))
    check(sorted(g["override_keys"]) == sorted(list(OVERRIDE_KEYS)),
          "可覆盖键直接交白名单本身（实得 %r vs %r）" % (g["override_keys"], OVERRIDE_KEYS))
    check(set(g["profiles"]) == {"ZRH", "BRI"}, "档位表逐档给出（实得 %r）" % (sorted(g["profiles"]),))
    check(g["profiles"]["ZRH"]["note"] == "苏黎世"
          and g["profiles"]["ZRH"]["overrides"] == {"auto_delay_enabled": False,
                                                    "auto_delay_units": 4},
          "备注与覆盖键原样（实得 %r）" % (g["profiles"]["ZRH"],))
    check("error" not in g, "好文件不该带错误（实得 %r）" % (g.get("error"),))

print("=== 2) airports.put：只写 airports.json，config.json 逐字节不变")
with sandbox() as sb:
    r = bridge.m_airports_put({"code": "BRI", "overrides": {"auto_delay_units": 7}})
    check(r.get("error") is None, "写入不该报错（实得 %r）" % (r,))
    check(r.get("saved") == "BRI" and r.get("applied_now") is False
          and r.get("effective") == "next_switch",
          "要如实说这次没打到活的引擎上、下一次切档才生效（实得 %r）" % (r,))
    ap = sb.ap()
    check(ap["profiles"]["BRI"]["overrides"] == {"auto_delay_enabled": True,
                                                 "auto_delay_units": 7},
          "新键写进去、没改的那个键不许被整份替换抹掉（实得 %r）"
          % (ap["profiles"]["BRI"]["overrides"],))
    check(sb.cfg_same(), "config.json 一个字节都不许多改（面板写的是档，不是运行配置）")
    check(sb.cfg()["auto_delay_units"] == 3,
          "盘上的运行配置仍是旧值 —— 这正是 effective=next_switch 的意思")
    check(any(e.get("profiles", {}).get("BRI", {}).get("auto_delay_units") == 7
              for e in sb.events), "要发一次事件让界面重读档位表（实得 %r）" % (sb.events,))

print("=== 3) 白名单：界面上存不进切档不会用的键")
with sandbox() as sb:
    r = bridge.m_airports_put({"code": "SYD", "note": "悉尼",
                               "overrides": {"auto_delay_enabled": True,
                                             "adb_path": r"X:\bad\adb.exe",
                                             "speed_mode": False}})
    check(sorted(r["refused"]) == ["adb_path", "speed_mode"],
          "白名单外两个都要报 refused（实得 %r）" % (r["refused"],))
    check(r["overrides"] == {"auto_delay_enabled": True},
          "白名单内那个照写（实得 %r）" % (r["overrides"],))
    ap = sb.ap()
    check("adb_path" not in ap["profiles"]["SYD"]["overrides"]
          and "speed_mode" not in ap["profiles"]["SYD"]["overrides"],
          "refused 的键一个都不许落盘（实得 %r）" % (ap["profiles"]["SYD"],))
    check(ap["profiles"]["SYD"]["note"] == "悉尼", "备注照存（%r）" % (ap["profiles"]["SYD"],))
    check(sb.cfg_same(), "被拒的键也不许顺着写进 config.json")

print("=== 4) 三字码的形状与备注长度：拒掉的要说清收到的是什么")
with sandbox() as sb:
    for bad in ("ZR", "ZRH1", "", "  ", "机场"):
        r = bridge.m_airports_put({"code": bad, "overrides": {"auto_delay_units": 5}})
        check(r.get("error") and r.get("code") == "BAD_CODE",
              "%r 该被拒（实得 %r）" % (bad, r))
    check("BRI" in sb.ap()["profiles"] and len(sb.ap()["profiles"]) == 2,
          "被拒的写入一个都没落到盘上（实得 %r）" % (sorted(sb.ap()["profiles"]),))
    r = bridge.m_airports_put({"code": "zrh", "note": "苏黎世" + "很长" * 40})
    check(r.get("saved") == "ZRH", "小写带空格洗成 ZRH 再存（实得 %r）" % (r.get("saved"),))
    check(len(sb.ap()["profiles"]["ZRH"]["note"]) <= 40,
          "备注夹到 40 字（实得 %d）" % (len(sb.ap()["profiles"]["ZRH"]["note"]),))
    r = bridge.m_airports_put({"code": "ZRH", "overrides": "不是对象"})
    check(r.get("code") == "BAD_OVERRIDES", "overrides 给字符串要拒（实得 %r）" % (r,))

print("=== 5) 别人（Tk / 手改文件）加的那一档不许被抹掉")
with sandbox() as sb:
    raw = sb.ap()
    raw["profiles"]["PRG"] = {"note": "布拉格", "overrides": {"auto_delay_units": 9}}
    with open(os.path.join(sb.dir, "airports.json"), "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False)
    bridge.m_airports_put({"code": "BRI", "overrides": {"auto_delay_units": 2}})
    ap = sb.ap()
    check("PRG" in ap["profiles"] and ap["profiles"]["PRG"]["overrides"] == {"auto_delay_units": 9},
          "写 BRI 不许把外部新加的 PRG 带走（实得 %r）" % (sorted(ap["profiles"]),))
    check(ap["current"] == "ZRH", "current 不许被写档动作改掉（实得 %r）" % (ap["current"],))

print("=== 6) 坏文件：读要带原因，写不许崩")
with sandbox() as sb:
    with open(os.path.join(sb.dir, "airports.json"), "w", encoding="utf-8") as f:
        f.write("{这不是 json")
    bridge._airports = None            # 逼它重新 load
    g = bridge.m_airports_get({})
    check(g.get("error") and g["current"] is None,
          "坏文件按空档继续并报出原因（实得 %r）" % (g.get("error"),))
    r = bridge.m_airports_put({"code": "ZRH", "overrides": {"auto_delay_enabled": True}})
    check(r.get("saved") == "ZRH", "坏文件也要能重新写出一档（实得 %r）" % (r,))
    check(json.load(open(os.path.join(sb.dir, "airports.json"), encoding="utf-8"))
          ["profiles"]["ZRH"]["overrides"] == {"auto_delay_enabled": True},
          "写出来的要能再读回去")

print("=== 7) dispatch 认这两个方法名（界面走的是 METHODS 表，不是直接调函数）")
for m in ("airports.get", "airports.put"):
    check(m in bridge.METHODS, "%s 要挂进 METHODS（实得 %r）" % (m, sorted(bridge.METHODS)))

shutil.rmtree(SANDBOX, ignore_errors=True)
print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

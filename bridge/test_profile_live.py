# -*- coding: utf-8 -*-
"""配置档 beta 步 3：编辑当前档即时生效 + 建档=完整快照（不碰设备）。

两条要钉住的语义，各配一个反向对照，不然断言可能在空转：

  §1 改**当前这一档** → 当场打到活的引擎上，回 `effective:"live"`
     改**别的档** → 只存盘，setter 一次都不许多被调（这才是"live"的反证）
  §2 建档 → 快照正好 17 键、每个值 == 建档前那一刻的生效值；不是空字典
     而且 config.json 一个字节都不许多写（真源规矩在建档这条路上也要成立）

跑法：python bridge/test_profile_live.py（非零退出码 = 用例失败）
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
from core import paths  # noqa: E402

TMP_ROOT = paths.tmp_dir()
os.environ["WOA_DATA_DIR"] = ""
import bridge  # noqa: E402
from core.airport_id import AirportStore, OVERRIDE_KEYS  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


class RecBot(object):
    def __init__(self, running=True):
        self.calls = []
        self.running = running
        self.paused = False

    def __getattr__(self, name):
        if name.startswith("set_"):
            def rec(*a, **kw):
                self.calls.append((name, a))
            return rec
        raise AttributeError(name)

    def value_of(self, setter):
        last = None
        for n, a in self.calls:
            if n == setter and a:
                last = a[0]
        return last

    def hit(self, setter):
        return [a for n, a in self.calls if n == setter]


CFG = {"bonus_staff": False, "vehicle_buy": False, "auto_delay_enabled": False,
       "auto_delay_units": 3, "route_back_minutes": 5, "speed_mode": True,
       "no_takeoff_mode": False, "skip_unassigned": True}


def sandbox(current="HKG", profiles=None):
    d = tempfile.mkdtemp(prefix="profile_live_", dir=TMP_ROOT)
    os.environ["WOA_DATA_DIR"] = d
    with open(os.path.join(d, "config.json"), "w", encoding="utf-8") as f:
        json.dump(CFG, f, indent=4, ensure_ascii=False)
    s = AirportStore(os.path.join(d, "airports.json"))
    for code, ov in (profiles or {}).items():
        s.put_profile(code, note=code, overrides=ov)
    if current:
        s.set_current(current)
    bridge._airports = s
    bridge.emit_state = lambda **kw: None
    return d


def cleanup(d):
    shutil.rmtree(d, ignore_errors=True)
    bridge._airports = None
    bridge._bot = None
    os.environ["WOA_DATA_DIR"] = ""


print("=== 1) 改当前档：当场打到活对象，回 effective=live")
d = sandbox(current="HKG", profiles={"HKG": {"bonus_staff": False}, "ZRH": {}})
try:
    bot = RecBot()
    bridge._bot = bot
    r = bridge.m_airports_put({"code": "HKG", "overrides": {"bonus_staff": True}})
    check(r.get("effective") == "live" and r.get("applied_now") is True,
          "改的就是当前档、引擎在跑 → 该回 live（实得 %r）" % (r.get("effective"),))
    check(r.get("applied") == ["bonus_staff"], "applied 要列出真打上去的键（实得 %r）" % (r.get("applied"),))
    check(bot.value_of("set_bonus_staff_feature") is True,
          "值必须当场打到活对象（实得 %r）" % (bot.value_of("set_bonus_staff_feature"),))
    check(json.load(open(os.path.join(d, "airports.json"), encoding="utf-8"))
          ["profiles"]["HKG"]["overrides"]["bonus_staff"] is True, "盘上的档也要跟着变")
    check(json.load(open(os.path.join(d, "config.json"), encoding="utf-8"))["bonus_staff"] is False,
          "全局那份仍是 False —— live 生效不等于回写全局（步 2 的真源规矩）")
finally:
    cleanup(d)

print("=== 2) 反向：改的不是当前档 → 只存盘，一次都不许多打")
d = sandbox(current="HKG", profiles={"HKG": {}, "ZRH": {"bonus_staff": False}})
try:
    bot = RecBot()
    bridge._bot = bot
    r = bridge.m_airports_put({"code": "ZRH", "overrides": {"bonus_staff": True}})
    check(r.get("effective") == "next_switch" and r.get("applied_now") is False,
          "改别的档不该说 live（实得 %r）" % (r.get("effective"),))
    check(bot.calls == [], "活对象一次都不许被动到（实得 %d 次调用）" % len(bot.calls))
    ov = json.load(open(os.path.join(d, "airports.json"), encoding="utf-8"))["profiles"]["ZRH"]["overrides"]
    check(ov == {"bonus_staff": True}, "但盘上的 ZRH 档要写进去（实得 %r）" % (ov,))
    # 引擎没跑时同样不许谎称 live
    bot2 = RecBot(running=False)
    bridge._bot = bot2
    r2 = bridge.m_airports_put({"code": "HKG", "overrides": {"vehicle_buy": True}})
    check(r2.get("effective") == "next_switch" and bot2.calls == [],
          "引擎没在跑：存盘可以，说 live 不行（实得 %r / %d 次）"
          % (r2.get("effective"), len(bot2.calls)))
    # 只改备注：没有键要应用，也不该谎称 live
    r3 = bridge.m_airports_put({"code": "HKG", "note": "香港改过了"})
    check(r3.get("effective") == "next_switch" and r3.get("applied") == [],
          "只改备注不该报 applied（实得 %r）" % (r3.get("applied"),))
    check(bridge.airports().note("HKG") == "香港改过了", "备注还是要存进去")
finally:
    cleanup(d)

print("=== 3) 建档=完整快照：正好 17 键、值等于建档前的生效值")
d = sandbox(current="HKG", profiles={"ZRH": {"bonus_staff": True}})
try:
    bridge._bot = None
    r = bridge.m_airports_create({"code": "HKG"})
    snap = r.get("overrides") or {}
    check(r.get("created") == "HKG", "建的是当前机场这一档（实得 %r）" % (r.get("created"),))
    check(len(snap) == 17, "快照正好 17 键（实得 %d）" % len(snap))
    check(sorted(snap) == sorted(OVERRIDE_KEYS), "键集合与白名单逐一对齐（不是前端抄的那份）")
    check(snap != {}, "反向：快照不许是空字典（那是步 3 之前建空档的老行为）")
    # 「等于建档前的生效值」要分两种键来断，用同一个基准比是假的：
    # config.json 里写过的键，基准就是盘上那份（独立）；没写过的键，生效值是引擎
    # 自己的默认，不是 None —— 下面 d2 那一段用手工写死的期望盯着这一类。
    present = [k for k in snap if k in CFG]
    wrong = {k: (CFG[k], snap[k]) for k in present if CFG[k] != snap[k]}
    check(len(present) >= 6 and not wrong,
          "盘上写过的 %d 个键，快照必须照抄（对不上的：%r）" % (len(present), wrong))
    holes = {k: v for k, v in snap.items() if v is None}
    check(not holes, "17 个键一个都不许留成 None（缺失的键要取引擎默认，否则档里就是个空值）"
                     "实得 %r" % (holes,))
    check(snap["bonus_staff"] is False and snap["auto_delay_enabled"] is False,
          "config.json 里是 False 的键，快照也该是 False（实得 %r/%r）"
          % (snap["bonus_staff"], snap["auto_delay_enabled"]))
    check("speed_mode" not in snap, "被踢出白名单的键不进快照（跟进程走）")
    check(json.load(open(os.path.join(d, "config.json"), encoding="utf-8")) == CFG,
          "建档只写 airports.json，config.json 一字不变")
    # config.json 里没写过的键，快照要拿引擎自己的默认，而不是留空
    d2 = sandbox(current="BRI", profiles=None)
    try:
        with open(os.path.join(d2, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"bonus_staff": True}, f)     # 故意只留一个键
        bridge._bot = None
        r2 = bridge.m_airports_create({"code": "BRI"})
        s2 = r2["overrides"]
        check(len(s2) == 17, "全局只写了 1 个键时快照仍是 17 个（实得 %d）" % len(s2))
        check(s2["route_back_minutes"] == 5 and s2["auto_delay_units"] == 3,
              "缺失的键取引擎自己的默认（5 / 3），不是 None 也不是 0（实得 %r / %r）"
              % (s2.get("route_back_minutes"), s2.get("auto_delay_units")))
        check(s2["bonus_staff"] is True, "写过的那个键照 config.json（实得 %r）" % (s2.get("bonus_staff"),))
    finally:
        cleanup(d2)
finally:
    cleanup(d)

print("=== 4) 重新建档：拍的是「现在生效的那一套」，不是全局那一套")
# 规格 §4 步3 明写：取值 = 全局 config 先叠**当前档**的 overrides，再挑 17 键。
# 所以给"别的机场"建档，复制过来的是当前机场正在用的值；而给当前机场自己重建，
# 它自己的旧 overrides 已经在生效值里，重建等于原样保留 —— 这两件事都要钉住，
# 否则以后有人把"重新快照"改成"读全局"，症状是档悄无声息地被全局覆盖掉。
d = sandbox(current="HKG", profiles={"HKG": {"bonus_staff": True},
                                     "ZRH": {"bonus_staff": False, "vehicle_buy": True}})
try:
    bridge._bot = None
    with open(os.path.join(d, "config.json"), "w", encoding="utf-8") as f:
        json.dump(dict(CFG, bonus_staff=False, vehicle_buy=False), f)
    r = bridge.m_airports_create({"code": "ZRH"})
    check(r.get("replaced") is True, "已有档时要报 replaced（实得 %r）" % (r.get("replaced"),))
    check(r["overrides"]["bonus_staff"] is True,
          "给 ZRH 建档复制的是当前机场（HKG）正在生效的 True，不是全局的 False（实得 %r）"
          % (r["overrides"]["bonus_staff"],))
    check(r["overrides"]["vehicle_buy"] is False,
          "ZRH 档里旧的 vehicle_buy=True 要被刷掉 —— 重建就是重来一遍（实得 %r）"
          % (r["overrides"]["vehicle_buy"],))
    r2 = bridge.m_airports_create({"code": "HKG"})
    check(r2["overrides"]["bonus_staff"] is True,
          "当前机场重建等于原样保留（它的旧值本来就在生效值里）实得 %r"
          % (r2["overrides"]["bonus_staff"],))
    check(json.load(open(os.path.join(d, "config.json"), encoding="utf-8"))["bonus_staff"] is False,
          "两次重建都不许动全局那份")
finally:
    cleanup(d)

print("=== 5) 形状与入口：坏三字码要拒、方法要挂进 METHODS")
d = sandbox(current="HKG")
try:
    for bad in ("ZR", "HKGK", "", "机场"):
        r = bridge.m_airports_create({"code": bad})
        check(r.get("error") and r.get("code") == "BAD_CODE", "%r 该被拒（实得 %r）" % (bad, r))
    check("airports.create" in bridge.METHODS, "airports.create 要注册进 METHODS")
finally:
    cleanup(d)

print("=== 6) 「跟默认对齐」：整套刷回 config.json 现值，并点名被刷掉的差异键")
# 这一段的 config.json 故意写满 17 个键：这样"默认是什么"有盘上那份独立基准可比。
# 用缺键的 config 比会退化成"拿实现跟自己比"，那条断言就白写了。
FULL = dict(CFG, skip_staff=False, delay_bribe=False, random_task_order=True,
            category_processing_enabled=False, tower_open_stand_only=False,
            cancel_stand_filter=True, no_takeoff_switch_interval=15,
            no_takeoff_logout_enabled=False, no_takeoff_auto_logout_interval=30,
            standalone_logout_interval=30)
d = sandbox(current="HKG", profiles={"HKG": {"bonus_staff": True, "vehicle_buy": True,
                                             "auto_delay_units": 9, "no_takeoff_mode": True}})
try:
    with open(os.path.join(d, "config.json"), "w", encoding="utf-8") as f:
        json.dump(FULL, f, indent=4, ensure_ascii=False)
    bridge._bot = None
    before = bridge.m_airports_get({})["profiles"]["HKG"]["overrides"]
    r = bridge.m_airports_align_default({"code": "HKG"})
    check(r.get("error") is None, "对齐不该报错（实得 %r）" % (r.get("error"),))
    check(sorted(r["changed"]) == ["auto_delay_units", "bonus_staff", "no_takeoff_mode",
                                   "vehicle_buy"],
          "只有档里本来就有、且值确实不同的键才算被刷掉（config 里这 4 项分别是 "
          "False/False/3/False）实得 %r" % (r.get("changed"),))
    after = bridge.m_airports_get({})["profiles"]["HKG"]["overrides"]
    diff = {k: (after.get(k), FULL.get(k)) for k in OVERRIDE_KEYS
            if after.get(k) != FULL.get(k)}
    check(not diff, "对齐后这一档的 17 键必须逐项等于盘上的默认（还不同的：%r）" % (diff,))
    check(len(after) == 17, "对齐仍是整套快照，不是把档掏空（实得 %d 键）" % len(after))
    check(sorted(before) == ["auto_delay_units", "bonus_staff", "no_takeoff_mode", "vehicle_buy"],
          "反向：对齐前档里确实只有那 4 个键（否则 §6 上面几条是在跟空气比）")
    check(json.load(open(os.path.join(d, "config.json"), encoding="utf-8")) == FULL,
          "对齐只动 airports.json，config.json 一字不变")
    # 档里缺的键不算差异：只带一个键的老档，对齐后补齐 17 个但 changed 只报那一个
    cleanup(d)
    d = sandbox(current="HKG", profiles={"HKG": {"bonus_staff": True}})
    with open(os.path.join(d, "config.json"), "w", encoding="utf-8") as f:
        json.dump(FULL, f, indent=4, ensure_ascii=False)
    bridge._bot = None
    r2 = bridge.m_airports_align_default({"code": "HKG"})
    check(r2["changed"] == ["bonus_staff"],
          "老档只有 1 个键时，不许把另外 16 个「补齐」也算成被刷掉的差异（实得 %r）"
          % (r2["changed"],))
    check(len(r2["overrides"]) == 17, "补齐到 17 键这件事照做（实得 %d）" % len(r2["overrides"]))
finally:
    cleanup(d)

print("=== 7) 对齐当前档且引擎在跑 → 当场打上去；对齐别的档 → 一次都不许多打")
d = sandbox(current="HKG", profiles={"HKG": {"bonus_staff": True},
                                     "ZRH": {"bonus_staff": True}})
try:
    bot = RecBot()
    bridge._bot = bot
    r = bridge.m_airports_align_default({"code": "HKG"})
    check(r.get("applied_now") is True and r.get("effective") == "live",
          "对齐的是当前档、引擎在跑 → 该回 live（实得 %r）" % (r.get("effective"),))
    check(bot.value_of("set_bonus_staff_feature") is False,
          "档里旧的 True 要被刷成全局的 False 并当场打上去（实得 %r）"
          % (bot.value_of("set_bonus_staff_feature"),))
    bot2 = RecBot()
    bridge._bot = bot2
    r2 = bridge.m_airports_align_default({"code": "ZRH"})
    check(r2.get("effective") == "next_switch" and bot2.calls == [],
          "对齐的不是当前档 → 只存盘，活对象一次都不许被动（实得 %r / %d 次）"
          % (r2.get("effective"), len(bot2.calls)))
    r3 = bridge.m_airports_align_default({"code": "TNA"})
    check(r3.get("error") and r3.get("code") == "NO_PROFILE",
          "没建档的机场没什么可对齐，要如实报错（实得 %r）" % (r3,))
    check("airports.align_default" in bridge.METHODS, "要注册进 METHODS 才走得到 RPC")
finally:
    cleanup(d)

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

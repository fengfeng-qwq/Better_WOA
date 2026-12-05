# -*- coding: utf-8 -*-
"""E：机场档管理（order 真源、删除、重排、建档追加）——离线，不碰设备。

钉住的口径（specs/tidy_execution_plan.md §8）：
  · airports.json 的显式 `order` 是显示顺序唯一真源；旧文件没有 order 时用 profiles
    插入序生成一次，老档不会凭空换顺序。
  · load 时把 order 与 profiles 键集合对账（剔没档的、补漏的、去重）。
  · 删一档 = profiles 与 order 一起少掉它；`current` 不动，生效值自然回退默认。
  · 重排只动 order，一个 overrides 字节都不许变。
  · 建档（任意合法三字码）追加到末尾。
  · 删除/重排都不写 config.json。

跑法：python bridge/test_airport_manage.py（非零退出码 = 用例失败）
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

SANDBOX = os.path.join(paths.tmp_dir(), "airport_manage_test")
os.environ["WOA_DATA_DIR"] = ""
import bridge  # noqa: E402
from core.airport_id import AirportStore  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def fresh(data=None, name="airports.json"):
    """换一个干净的沙箱目录，返回 airports.json 路径。"""
    if os.path.isdir(SANDBOX):
        shutil.rmtree(SANDBOX)
    os.makedirs(SANDBOX)
    p = os.path.join(SANDBOX, name)
    if data is not None:
        with open(p, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    return p


def use(p):
    """让桥用这份沙箱档（bridge.airports() 是惰性单例，这里直接换实例）。"""
    store = AirportStore(p)
    store.load()
    bridge._airports = store
    return store


def raw(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def snap_overrides(store):
    return {c: dict((v or {}).get("overrides") or {})
            for c, v in (store.data.get("profiles") or {}).items()}


print("--- 1) 迁移：旧文件没有 order")
P = fresh({"current": "ZRH", "profiles": {
    "ZRH": {"note": "苏黎世", "overrides": {"speed_mode": 2}},
    "HKG": {"overrides": {}},
    "INN": {"overrides": {"slide_min_ms": 90}}}})
st = use(P)
check(st.order() == ["ZRH", "HKG", "INN"],
      "order 用 profiles 插入序生成（实得 %s）" % (st.order(),))
g = bridge.m_airports_get({})
check(g.get("order") == ["ZRH", "HKG", "INN"], "airports.get 回 order（实得 %s）" % g.get("order"))

print("--- 2) 对账：order 里有没档的码 / 漏了档 / 重复")
P = fresh({"current": None, "profiles": {"ZRH": {}, "HKG": {}, "INN": {}},
           "order": ["HKG", "HKG", "XXX", "ZRH"]})
st = use(P)
check(st.order() == ["HKG", "ZRH", "INN"],
      "去重 + 剔掉没建档的 XXX + 漏掉的 INN 追加末尾（实得 %s）" % (st.order(),))

print("--- 3) 重排：合法排列落盘并读回一致")
P = fresh({"current": "ZRH", "profiles": {"ZRH": {"overrides": {"speed_mode": 2}},
                                          "HKG": {"overrides": {"slide_min_ms": 70}},
                                          "INN": {"overrides": {}}},
           "order": ["ZRH", "HKG", "INN"]})
st = use(P)
before = snap_overrides(st)
r = bridge.m_airports_reorder({"order": ["INN", "ZRH", "HKG"]})
check(r.get("order") == ["INN", "ZRH", "HKG"], "回包就是新顺序（实得 %s）" % r)
check(raw(P)["order"] == ["INN", "ZRH", "HKG"], "落盘 order 一致")
check(raw(P)["current"] == "ZRH", "反向断言：重排不许动 current")
check(snap_overrides(use(P)) == before, "反向断言：一个 overrides 字节都没变")

print("--- 4) 重排：非法排列整笔拒绝且 order 不变")
for bad, why in [
    (["INN", "ZRH"], "少一档"),
    (["INN", "ZRH", "HKG", "PVG"], "多一档"),
    (["ZRH", "ZRH", "HKG"], "重复"),
    ("ZRH,HKG,INN", "不是列表"),
    (None, "空请求"),
]:
    r = bridge.m_airports_reorder({"order": bad})
    check(r.get("code") == "BAD_ORDER", "%s 要报 BAD_ORDER（实得 %s）" % (why, r))
    check(raw(P)["order"] == ["INN", "ZRH", "HKG"], "%s 之后 order 不变" % why)

print("--- 5) 删除：profiles 与 order 一起少掉它")
P = fresh({"current": "ZRH", "profiles": {"ZRH": {"overrides": {"speed_mode": 2}},
                                          "HKG": {"overrides": {"slide_min_ms": 70}}},
           "order": ["ZRH", "HKG"]})
st = use(P)
r = bridge.m_airports_delete({"code": "hkg"})     # 小写也要吃得下（内部 upper）
check(r.get("deleted") == "HKG" and r.get("was_current") is False,
      "删掉 HKG 且它不是当前档（实得 %s）" % r)
d = raw(P)
check("HKG" not in d["profiles"] and d["order"] == ["ZRH"], "档与 order 同时少掉（实得 %s）" % d["order"])
check(d["current"] == "ZRH", "反向断言：删别的档不动 current")
check(d["profiles"]["ZRH"]["overrides"] == {"speed_mode": 2}, "另一档的 overrides 不受影响")

print("--- 6) 删除当前生效那档：current 不动，生效值回退默认")
P = fresh({"current": "ZRH", "profiles": {"ZRH": {"overrides": {"speed_mode": 2}}},
           "order": ["ZRH"]})
st = use(P)
r = bridge.m_airports_delete({"code": "ZRH"})
check(r.get("was_current") is True and r.get("effective") == "reverted_to_default",
      "回包要说清「这档正是当前生效的、将回退默认」（实得 %s）" % r)
check(raw(P)["current"] == "ZRH", "识别态 current 保持 ZRH（删档不等于换机场）")
check(bridge.m_airports_get({})["profiles"] == {}, "档表空了")
check(bridge.m_airports_get({})["order"] == [], "order 也空了")

print("--- 7) 删除不存在的档 / 非法码")
P = fresh({"current": None, "profiles": {"ZRH": {}}, "order": ["ZRH"]})
st = use(P)
check(bridge.m_airports_delete({"code": "PVG"}).get("code") == "NO_PROFILE", "没建档就该报 NO_PROFILE")
check(bridge.m_airports_delete({"code": "ZH"}).get("code") == "BAD_CODE", "两字母要拒")
check(bridge.m_airports_delete({"code": "12345"}).get("code") == "BAD_CODE", "长串要拒")
check(raw(P)["order"] == ["ZRH"], "被拒的删除不改盘")

print("--- 8) 建档：任意合法码追加末尾，重复建不换位置")
P = fresh({"current": "ZRH", "profiles": {"ZRH": {"overrides": {"speed_mode": 1}}},
           "order": ["ZRH"]})
st = use(P)
r = bridge.m_airports_create({"code": "PVG"})
check(r.get("created") == "PVG" and r.get("replaced") is False, "建 PVG（实得 %s）" % r)
check(raw(P)["order"] == ["ZRH", "PVG"], "新档追加到末尾")
r2 = bridge.m_airports_create({"code": "PVG"})
check(r2.get("replaced") is True and raw(P)["order"] == ["ZRH", "PVG"],
      "重复建档只换快照，位置不动")
check(bridge.m_airports_create({"code": "ZZ"}).get("code") == "BAD_CODE", "建档也拒非法码")

print("--- 9) 反向断言：删除与重排都不碰 config.json")
cfgp = os.path.join(SANDBOX, "config.json")
with open(cfgp, "w", encoding="utf-8") as f:
    f.write('{"keepme": 1}')
before_cfg = open(cfgp, encoding="utf-8").read()
P = fresh({"current": "ZRH", "profiles": {"ZRH": {}, "HKG": {}, "INN": {}},
           "order": ["ZRH", "HKG", "INN"]})
# 沙箱换目录后 config.json 要重新落一次（fresh 把目录删了）
with open(cfgp, "w", encoding="utf-8") as f:
    f.write(before_cfg)
st = use(P)
bridge.m_airports_delete({"code": "INN"})
bridge.m_airports_reorder({"order": ["HKG", "ZRH"]})
check(open(cfgp, encoding="utf-8").read() == before_cfg,
      "config.json 一个字节没变（档操作只写 airports.json）")

print("failed=%d" % len(fails))
if os.path.isdir(SANDBOX):
    shutil.rmtree(SANDBOX, ignore_errors=True)
sys.exit(1 if fails else 0)

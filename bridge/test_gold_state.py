# -*- coding: utf-8 -*-
"""GoldStateStore 离线用例（自 redirect 到 tmp 下 pid 目录并清理）。"""
import os, sys, json, shutil, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "engine"))
from core import paths
from core.gold_state import GoldStateStore
from core.gold_shop import PERIOD_SEC

def check(cond, msg):
    if not cond:
        print("FAIL:", msg); sys.exit(1)

base = os.path.join(paths.tmp_dir(), "gold_state_test_%d" % os.getpid())
os.makedirs(base, exist_ok=True)
try:
    p = os.path.join(base, "gold_shop.json")
    st = GoldStateStore(p); st.load()
    check(st.data["packs"]["10"]["next_due"] is None, "缺文件=空_schema")
    check(st.error is None, "缺文件不算错误")
    now = 1_000_000.0
    st.record_purchase("10", now)
    check(st.data["packs"]["10"]["last_purchase"] == now, "last 落盘内存")
    check(st.data["packs"]["10"]["next_due"] == now + PERIOD_SEC["10"], "next=now+7d")
    check(st.data["packs"]["10"]["source"] == "local", "source local")
    st2 = GoldStateStore(p); st2.load()
    check(st2.data == st.data, "round-trip 相等")
    check(not [f for f in os.listdir(base) if ".tmp-" in f], "原子写不留 tmp")
    st.set_next_due("1", now, 23 * 3600 + 59 * 60, 59)
    check(st.data["packs"]["1"]["source"] == "game", "校准 source game")
    check(st.data["packs"]["1"]["next_due"] == now + 23 * 3600 + 59 * 60 + 59, "校准含余量")
    with open(p, "w", encoding="utf-8") as f:
        f.write("{坏json")
    st3 = GoldStateStore(p); st3.load()
    check(st3.data["packs"]["1"]["next_due"] is None and st3.error, "坏文件退空+记错误")
    print("OK test_gold_state")
finally:
    shutil.rmtree(base, ignore_errors=True)

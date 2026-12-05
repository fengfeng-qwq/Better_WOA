# -*- coding: utf-8 -*-
"""金币配置链路与桥 RPC 离线用例。跑法：python bridge/test_gold_glue.py

覆盖三段：启动灌入（缺键必须默认关）、热更（apply_one 必须真的打到活对象）、
桥单例与 gold_shop.state（内存即真源，且绝不写进共用的 config.json）。
"""
import os, sys, json, shutil
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, HERE)
from core import paths

def check(cond, msg):
    if not cond:
        print("FAIL:", msg); sys.exit(1)

base = os.path.join(paths.tmp_dir(), "gold_glue_test_%d" % os.getpid())
os.makedirs(base, exist_ok=True)
os.environ["WOA_DATA_DIR"] = base
try:
    import importlib
    import bridge
    importlib.reload(bridge)
    import engine_glue as glue

    class FakeBot:
        """只关心金币那一条；其余 31 个 setter 一律记成 no-op（照 test_apply 的口径）。"""
        def __init__(self):
            self.enabled = None
            self.gold_store = None
            self.other_calls = 0

        def set_gold_shop_enabled(self, v):
            self.enabled = bool(v)

        def __getattr__(self, name):
            def noop(*a, **k):
                self.other_calls += 1
            return noop

    b = FakeBot()
    glue.apply_config_to_bot(b, {})
    check(b.enabled is False, "缺键默认关（实得 %r）" % (b.enabled,))
    b2 = FakeBot()
    glue.apply_config_to_bot(b2, {"gold_shop_enabled": True})
    check(b2.enabled is True, "启动灌入开")

    b3 = FakeBot()
    check(glue.apply_one(b3, "gold_shop_enabled", {"gold_shop_enabled": True}) == "applied",
          "热更分类 applied")
    check(b3.enabled is True, "热更真的打到活对象")
    check(glue.apply_one(b3, "gold_shop_enabled", {"gold_shop_enabled": False}) == "applied",
          "关也要 applied")
    check(b3.enabled is False, "热更关掉同样打到活对象（反向）")
    check("gold_shop_enabled" in glue.RUNTIME_KEYS, "必须登记进 RUNTIME_KEYS，否则热更变 unknown_key")

    st = bridge.gold_store()
    check(st is bridge.gold_store(), "单例同一对象")
    check(st.path == os.path.join(base, "gold_shop.json"), "路径跟 WOA_DATA_DIR（实得 %s）" % st.path)
    st.record_purchase("1", 123.0)
    r = bridge.m_gold_state({})
    check(r["packs"]["1"]["next_due"] == 123.0 + 86400, "RPC 读到的就是单例内存")
    check(r["enabled"] is False, "RPC 带配置开关现值（没配置=关）")
    check(r["path"] == st.path, "RPC 带文件路径")
    check(bridge.METHODS.get("gold_shop.state") is bridge.m_gold_state,
          "必须登记进 METHODS 表，否则前端发过去就是 -32601")
    # 接线闸：漏了注入只会让真机日志出现「没有状态存储，本功能不动作」，
    # 离线必须当场抓到，不能留给挂机现场去发现。
    import inspect
    check("bot.gold_store = gold_store()" in inspect.getsource(bridge.m_bot_start),
          "m_bot_start 必须把单例注入引擎")
    check(r["packs"]["10"] is not st.data["packs"]["10"],
          "RPC 交出去的是快照不是活引用（引擎同时改也不给半状态）")
    with open(st.path, "r", encoding="utf-8") as f:
        on_disk = json.load(f)
    check(on_disk["packs"]["1"]["last_purchase"] == 123.0, "内存与磁盘同值")
    check(not os.path.exists(os.path.join(base, "config.json")),
          "金币状态绝不写进共用的 config.json（Tk 整份写会丢键）")
    # 反向：坏文件不许把桥拖崩，load 退空 schema 并留错误
    with open(st.path, "w", encoding="utf-8") as f:
        f.write("{坏")
    bridge._gold_store = None
    st2 = bridge.gold_store()
    check(st2.data["packs"]["1"]["next_due"] is None and st2.error, "坏文件退空+记错误")
    check(bridge.m_gold_state({})["packs"]["1"]["next_due"] is None, "RPC 照样答得上来")
    print("OK test_gold_glue")
finally:
    os.environ.pop("WOA_DATA_DIR", None)
    shutil.rmtree(base, ignore_errors=True)

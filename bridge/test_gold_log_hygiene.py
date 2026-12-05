# -*- coding: utf-8 -*-
"""金币模块日志卫生闸：禁 ⚠️/超时（会喂防卡死）。跑法：python bridge/test_gold_log_hygiene.py

防卡死会读带 ⚠️/「超时」的日志行去点恢复按钮 —— 那套动作在商店里就是乱点，
所以这两串在本模块的**源码**里就不许出现，不靠运行时抽查。
扫描集按「定义在金币 mixin 里的方法」∪「按名字前缀认出来的方法」取并集：
只按名字筛会漏（比如 _init_gold_shop 就不以 _gold 开头），只按文件筛又盖不住
配置链路那头的 setter。正向基线（塔台方法确实含 ⚠️）证明扫的不是空集合。
"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import engine_source as ES

def check(cond, msg):
    if not cond:
        print("FAIL:", msg); sys.exit(1)

ALL = ES.woa_bot_method_names()
BY_NAME = ("set_gold_shop_enabled", "_check_gold_shop")
in_gold_file = [n for n in ALL
                if str(ES.method_file(n)).replace("\\", "/").endswith("mixins/gold_shop.py")]
by_prefix = [n for n in ALL if n.startswith("_gold") or n in BY_NAME]
names = sorted(set(in_gold_file) | set(by_prefix))

check(len(in_gold_file) >= 9, "按文件枚举到的金币方法数 %d（%s）" % (len(in_gold_file), in_gold_file))
check(set(BY_NAME) <= set(names), "setter 与调度门必须在扫描集里")
check("_check_gold_shop" in in_gold_file or "_check_gold_shop" in by_prefix,
      "调度门那条方法必须被盖住")
for n in names:
    src = ES.method_source(n)
    check("⚠️" not in src, "%s 含 ⚠️" % n)
    check("超时" not in src, "%s 含 超时" % n)
check("⚠️" in ES.method_source("_check_tower_countdown"),
      "正向基线：塔台确实有 ⚠️（闸非空集）")
# 前缀口径：成功行 ✅、诊断行 🔬、模块行 🪙，三类都必须在源码里真的出现过
src_all = "".join(ES.method_source(n) for n in names)
for mark in ("🪙", "🔬", "✅"):
    check(mark in src_all, "本模块日志缺 %s 这一类" % mark)
print("OK test_gold_log_hygiene（扫 %d 个方法）" % len(names))

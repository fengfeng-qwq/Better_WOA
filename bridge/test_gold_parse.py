# -*- coding: utf-8 -*-
"""金币商店纯解析/排程 helper 离线用例。跑法：python bridge/test_gold_parse.py"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "engine"))
from core.gold_shop import (PACKS, PERIOD_SEC, PRICE, QTY, normalize_num,
                            classify_price, parse_remaining, next_check_after)

def check(cond, msg):
    if not cond:
        print("FAIL:", msg); sys.exit(1)

check(PACKS == ("10", "1"), "PACKS 顺序先10后1")
check(PERIOD_SEC["10"] == 7 * 24 * 3600 and PERIOD_SEC["1"] == 24 * 3600, "周期常量")
check(PRICE == {"10": 10000, "1": 1500} and QTY == {"10": 10, "1": 1}, "价格/数量常量")
check(normalize_num("10 000") == 10000, "空格千分位")
check(normalize_num("1 500") == 1500, "1 500")
check(normalize_num("506 976") == 506976, "余额六位")
check(normalize_num("10.000") == 10000, "OCR 把千分位读成点（真帧 ROI 偏上时实测会这样）")
check(normalize_num("9.99") is None, "两位小数不是千分位，不许当成 999")
check(classify_price("10.000") == "10", "点千分位也认得 10 档")
check(normalize_num("US$9.99") is None, "US$ 不是数字")
check(normalize_num("") is None and normalize_num(None) is None, "空串")
check(classify_price("10 000") == "10", "10档价格分类")
check(classify_price("1 500") == "1", "1档价格分类")
for bad in ("15 000", "2 000", "35 000", "50", "10", "100", "150", "US$114.99"):
    check(classify_price(bad) is None, "非目标价格必须拒: %s" % bad)
check(parse_remaining("距下次刷新：6d 23h") == 6 * 86400 + 23 * 3600, "d+h 格式")
check(parse_remaining("距下次刷新：23h 59m") == 23 * 3600 + 59 * 60, "h+m 格式")
check(parse_remaining("距下次刷新：59m") == 59 * 60, "仅 m（容忍式）")
check(parse_remaining("距下次刷新：6d 23h") is not None, "全角冒号")
check(parse_remaining("购买") is None and parse_remaining("") is None, "无单位拒")
check(parse_remaining("10 000") is None, "价格串不是剩余")
# 排程：无记录=探针；有记录=min+抖动且不低于 now+60
now = 1_000_000.0
data = {"packs": {p: {"next_due": None} for p in PACKS}}
check(next_check_after(data, now, lambda a, b: a) == now + 20, "无记录 20s 探针")
data["packs"]["1"]["next_due"] = now + 3600
data["packs"]["10"]["next_due"] = now + 7 * 86400
check(next_check_after(data, now, lambda a, b: a) == now + 3600 + 60, "取 min 加抖动下界")
check(next_check_after(data, now - 99999, lambda a, b: a) >= now - 99999 + 60, "过期也不早于 now+60")
print("OK test_gold_parse")

# -*- coding: utf-8 -*-
"""机场码 ROI 阶梯：新版主区（3.9.0）读不出时回退旧版徽章 ROI（不碰设备）。

WoA 3.9.0 把顶栏拆成多块卡片，机场三字码从 x≈160..196 右移到 x≈223..258，新旧两版
几何不兼容。read_airport 接受单个 ROI 或 ROI 阶梯，按顺序试，先读出合法三字码的为准；
全空手时返回最后一个区的 (文本, 置信度) 供日志分型。

跑法：python bridge/test_airport_code_ladder.py（非零退出码 = 用例失败）
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
os.environ["WOA_DATA_DIR"] = ""
from core.airport_id import (read_airport, REGION_AIRPORT_CODE,  # noqa: E402
                             REGION_AIRPORT_CODE_LEGACY, AIRPORT_CODE_ROIS)

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


class FakeOcr(object):
    def __init__(self, by_roi):
        self.by_roi = by_roi          # roi -> (text, conf)
        self.rois = []
        self.pads = []

    def read_text(self, frame, roi, pad=6, do_trim=True):
        self.rois.append(roi)
        self.pads.append(pad)
        return self.by_roi.get(roi, ("", 0.0))


print("=== 1) 阶梯定义：新版主区在前，旧版徽章兜底")
check(AIRPORT_CODE_ROIS == (REGION_AIRPORT_CODE, REGION_AIRPORT_CODE_LEGACY),
      "阶梯 = (新 ROI, 旧 ROI)")
check(REGION_AIRPORT_CODE != REGION_AIRPORT_CODE_LEGACY, "新旧 ROI 不同")

print("=== 2) 新版帧：主区直接读出三字码，不再去旧区")
o = FakeOcr({REGION_AIRPORT_CODE: ("LHR", 0.99)})
code, conf, raw = read_airport(o, object(), AIRPORT_CODE_ROIS)
check(code == "LHR" and conf == 0.99 and raw == "LHR", "主区命中：%r %r %r" % (code, conf, raw))
check(o.rois == [REGION_AIRPORT_CODE], "读出合法码即停（实得 %r）" % (o.rois,))
check(o.pads == [2], "保持 pad=2（实得 %r）" % (o.pads,))

print("=== 3) 旧版帧：主区读到非三字码 → 回退旧区读出真码")
o = FakeOcr({REGION_AIRPORT_CODE: ("等级", 0.99),
             REGION_AIRPORT_CODE_LEGACY: ("ZRH", 0.99)})
code, conf, raw = read_airport(o, object(), AIRPORT_CODE_ROIS)
check(code == "ZRH" and conf == 0.99, "回退旧区读出 ZRH（实得 %r conf %r）" % (code, conf))
check(o.rois == [REGION_AIRPORT_CODE, REGION_AIRPORT_CODE_LEGACY],
      "主区空手才去旧区，顺序 新→旧（实得 %r）" % (o.rois,))

print("=== 4) 两区都读不出：返回 None 且保留最后一个区的原文用于日志")
o = FakeOcr({REGION_AIRPORT_CODE: ("等级", 0.98), REGION_AIRPORT_CODE_LEGACY: ("f", 0.99)})
code, conf, raw = read_airport(o, object(), AIRPORT_CODE_ROIS)
check(code is None and raw == "f" and conf == 0.99,
      "两区空手交回最后一个区的原文（实得 %r %r %r）" % (code, conf, raw))

print("=== 5) 单 ROI 调用兼容（旧调用方传元组，按单区读一次）")
o = FakeOcr({REGION_AIRPORT_CODE_LEGACY: ("HKG", 0.99)})
code, conf, raw = read_airport(o, object(), REGION_AIRPORT_CODE_LEGACY)
check(code == "HKG" and o.rois == [REGION_AIRPORT_CODE_LEGACY],
      "单 ROI 只读该区（实得 %r rois=%r）" % (code, o.rois))

if fails:
    print("\nfailed=%d" % len(fails))
    sys.exit(1)
print("\n全部通过")

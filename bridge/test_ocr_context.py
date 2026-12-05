# -*- coding: utf-8 -*-
"""上下文裁片的几何（纯逻辑，不碰设备）。

失败裁片只存主 ROI + 6px，某些界面状态下胶囊底部会被切掉；人标时用
context_crop 往外扩一圈，保证完整胶囊在画面里。
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "engine"))
from core.textocr import context_crop  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


frame = np.zeros((900, 1600, 3), np.uint8)
c = context_crop(frame, (565, 87, 80, 30), 40)
check(c is not None and c.shape == (110, 160, 3),
      "中心 ROI 扩 40px 后尺寸为 160x110（实得 %s）" % ("None" if c is None else str(c.shape)))

frame[87, 565] = (10, 20, 30)
c = context_crop(frame, (565, 87, 80, 30), 40)
check(c is not None and tuple(c[40, 40]) == (10, 20, 30),
      "ROI 左上角落在上下文图的 (40,40)")

c2 = context_crop(frame, (1520, 870, 80, 30), 40)
check(c2 is not None and c2.shape == (70, 120, 3),
      "右下越界要夹到画面内（实得 %s）" % ("None" if c2 is None else str(c2.shape)))

c3 = context_crop(frame, (0, 0, 80, 30), 40)
check(c3 is not None and c3.shape == (70, 120, 3),
      "左上越界也要夹住（实得 %s）" % ("None" if c3 is None else str(c3.shape)))

check(context_crop(None, (0, 0, 1, 1)) is None, "None 帧返回 None")
check(context_crop(np.zeros((0, 0, 3), np.uint8), (0, 0, 1, 1)) is None,
      "空帧返回 None")
check(context_crop(frame, (1700, 1000, 10, 10), 40) is None,
      "完全在画面外的 ROI 返回 None")

print("\n%s" % ("ALL CONTEXT-CROP TESTS PASS" if not fails else ("FAILED: %r" % fails)))
sys.exit(1 if fails else 0)

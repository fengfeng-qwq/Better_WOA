# -*- coding: utf-8 -*-
"""视角切换只在正常主界面且模板置信度明确时执行。"""
import os
import sys
from unittest.mock import patch

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "engine"))
from main_adb import WoaBot  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


SCREEN = np.zeros((900, 1600, 3), dtype=np.uint8)


def run_case(main_hit, enable_2d, score_on, score_off):
    clicks, logs, anchor_calls = [], [], []
    bot = WoaBot(log_callback=None, config_callback=None, instance_id=1)
    bot.log = logs.append
    bot.enable_2d_mode = enable_2d
    bot.VIEW_2D_BTN = (1162, 44)
    bot.VIEW_3D_BTN = (1204, 44)
    bot._click_filter_point = lambda x, y: clicks.append((x, y))

    def anchor(screen):
        anchor_calls.append(screen)
        return main_hit

    def validate(name, roi, log_label=""):
        if not main_hit:
            raise AssertionError("非主界面不应读取视角模板")
        value = score_on if name == "2D_on.png" else score_off
        return np.full((2, 2, 3), value, dtype=np.float32), 2, 2

    def match(screen, template, method):
        return np.array([[float(template[0, 0, 0])]], dtype=np.float32)

    bot._main_anchor_on = anchor
    bot._validate_template_roi = validate
    with patch("cv2.matchTemplate", side_effect=match):
        changed = bot._ensure_view_mode(SCREEN)
    return changed, clicks, logs, anchor_calls


print("=== 1) 非主界面：不读模板、不点视角")
changed, clicks, logs, anchors = run_case(False, True, 0.1, 0.9)
check(changed is False and clicks == [], "非主界面必须零点击（实得 %r）" % (clicks,))
check(len(anchors) == 1 and anchors[0] is SCREEN, "必须用当前帧做正常界面检测")
check(logs == [], "非主界面不应打“当前为3D”误导日志（实得 %r）" % (logs,))

print("=== 2) 正常主界面：明确 2D/3D 才切换")
changed, clicks, logs, anchors = run_case(True, True, 0.1, 0.9)
check(changed is True and clicks == [(1162, 44)], "2D 模式需求下确认 3D 应点 2D 按钮")
changed, clicks, logs, anchors = run_case(True, True, 0.9, 0.1)
check(changed is False and clicks == [], "已经是 2D 时不点击")
changed, clicks, logs, anchors = run_case(True, False, 0.9, 0.1)
check(changed is True and clicks == [(1204, 44)], "3D 模式需求下确认 2D 应点 3D 按钮")

print("=== 3) 模板都弱或分不清：按未知处理，不猜成 3D")
for enable_2d in (True, False):
    for score_on, score_off in ((0.2, 0.3), (0.7, 0.7)):
        changed, clicks, logs, anchors = run_case(True, enable_2d, score_on, score_off)
        check(changed is False and clicks == [],
              "enable_2d=%r scores=%r/%r 不应点击（实得 %r）"
              % (enable_2d, score_on, score_off, clicks))

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

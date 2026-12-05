# -*- coding: utf-8 -*-
r"""车辆购买弹窗的按钮搜索带：「航食供应」的弹窗偏右，旧带把它切掉了。

真机现象：地勤车自动购买对多数车型好用，唯独「航食供应」买不成。量出来是——
那个弹窗的黄色「购买」按钮实际占 x 852..959，而搜索带右边界只有 875，
被切剩 23px 宽，过不了"宽 60..140"的形状约束，于是 `_vehicle_popup_open()`
回 False：既点不到「购买」，`_exit_vehicle_buy_scene()` 还以为已经离开了界面。

用合成帧钉五条（不提交真机截图，帧是照真机量到的几何与颜色画的）：
1. 偏右的按钮（航食那台位置）现在要能找到；
2. 同一帧在**旧带**下必须仍然找不到 —— 证明这条用例不是空跑；
3. 左上角那个黄色小块（真机上确实存在）不许被当成购买按钮；
4. 偏左的弹窗（旧覆盖范围）不能因为放宽而丢掉；
5. 找到的中心要落在按钮正中，点击才不会飘。

不碰设备。
跑法：.venv/Scripts/python.exe bridge/test_vehicle_buy_popup.py
"""
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))

from main_adb import WoaBot  # noqa: E402

fails = []
YELLOW = (0, 187, 233)        # 真机「购买」描边中位色 BGR
BG = (52, 38, 24)             # 真机停机坪底色
OLD_WIN = (375, 619, 500, 63)  # 出问题时那一版：右边界 875


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def frame(with_button_at=None, with_decoy=True):
    s = np.zeros((900, 1600, 3), np.uint8)
    s[:, :] = BG
    if with_button_at:
        # 真机整块（膨胀后）是 107x42，而形状约束上限是 140x45 —— 所以描边框本身
        # 画成 104x30，膨胀 8px 后正好落在约束内，跟真机同一档。
        x, y = with_button_at
        cv2.rectangle(s, (x, y), (x + 104, y + 30), YELLOW, 3)
        cv2.putText(s, "99", (x + 32, y + 24), cv2.FONT_HERSHEY_SIMPLEX,
                    0.8, YELLOW, 2)
    if with_decoy:                          # 真机左上角那种小黄块（70x24）
        cv2.rectangle(s, (130, 56), (200, 80), YELLOW, 2)
    return s


bot = WoaBot(log_callback=lambda m: None, config_callback=None, instance_id=9)
print("当前搜索带 =", bot.VEHICLE_POPUP_BTN_WIN)

print("--- 1) 偏右的「航食供应」按钮要能找到")
s = frame((852, 625))
got = bot._find_vehicle_popup_button(s, "yellow")
check(got is not None, "找到按钮：%r" % (got,))
check(bot._vehicle_popup_open(s) is True, "弹窗状态要判成「开着」")

print("--- 2) 同一帧在旧带下必须仍然找不到（证明用例能区分）")
old_blobs = bot._color_blobs(s, OLD_WIN, "yellow", 9, (60, 140, 18, 45))
check(old_blobs == [], "旧带 (375,619,500,63) 右边界 875 把它切成 23px -> %r" % (old_blobs,))
new_blobs = bot._color_blobs(s, bot.VEHICLE_POPUP_BTN_WIN, "yellow", 9, (60, 140, 18, 45))
check(len(new_blobs) == 1, "新带找到整块：%r" % (new_blobs,))

print("--- 3) 左上角的黄块不许被当成购买按钮")
only_decoy = frame(None)
check(bot._find_vehicle_popup_button(only_decoy, "yellow") is None,
      "只有左上角那块的帧 -> 判成没有弹窗")
check(bot._vehicle_popup_open(only_decoy) is False, "弹窗判据也不许误报")

print("--- 4) 偏左的弹窗（旧覆盖范围）不能丢")
left = frame((440, 625))
got_left = bot._find_vehicle_popup_button(left, "yellow")
check(got_left is not None and abs(got_left[0] - 492) <= 6,
      "偏左位置仍然认：%r（期望中心 x≈492）" % (got_left,))

print("--- 5) 中心要落在按钮正中")
if got:
    cx, cy = got
    check(abs(cx - (852 + 52)) <= 6 and abs(cy - (625 + 18)) <= 6,
          "中心 (%d,%d) 应在 (904,643) 附近" % (cx, cy))

print("--- 6) 确认按钮（绿）在没点购买之前不该误报")
check(bot._find_vehicle_popup_button(s, "green") is None,
      "黄框帧里没有绿色确认按钮 -> None")

print("failed=%d" % len(fails))
sys.exit(1 if fails else 0)

# -*- coding: utf-8 -*-
"""花费 ONNX 优先判定（不碰设备）：高置信直过跳阶梯、低置信兜底、off 模式零回归。

开关 `WOA_COST_DECIDER=off|shadow|on`（与地勤同款三档）。要钉住的语义：
  · on + 高置信 ONNX：返回值来自 ONNX，且**模板阶梯一次都没被调**（省 2.63s 的根据）
  · off：同帧同值下阶梯照跑、判定与模板一致 —— 现网默认路径不许被这个提交改变
  · on + 低置信 ONNX + 模板读得出：判定仍走模板（门槛不许放水）
  · on + 模板空手 + 低置信 ONNX 有值：兜底用 ONNX，并留 🔬 行（不许用告警符喂防卡死）
  · on + 两边都没有：仍返回 None（盲做语义不变）

跑法：python bridge/test_cost_decider.py（非零退出码 = 用例失败）
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
os.environ["WOA_DATA_DIR"] = ""
from main_adb import WoaBot  # noqa: E402
from simple_ocr import SimpleOCR  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


class FakeTx(object):
    def __init__(self, text, conf):
        self.text = text
        self.conf = conf
        self.reads = 0

    def available(self):
        return True

    def read(self, crop):
        self.reads += 1
        return self.text, self.conf


def make_bot(mode, onnx_text, onnx_conf, tmpl_text):
    logs = []
    b = WoaBot(log_callback=lambda m: logs.append(str(m)),
               config_callback=None, instance_id=9)
    ocr = SimpleOCR(None, os.path.join(ROOT, "engine", "icon"))
    calls = {"n": 0}

    def fake_recognize(region, mode="task", screen_image=None):
        calls["n"] += 1
        return tmpl_text
    ocr.recognize_number = fake_recognize
    b.ocr = ocr
    b.textocr = FakeTx(onnx_text, onnx_conf)
    b.cost_decider_mode = mode
    b._frame_vote = lambda f: (f, "桩：不比帧")
    frame = np.zeros((900, 1600, 3), np.uint8)
    return b, logs, calls, frame


print("=== 1) on + 高置信：ONNX 直过，模板阶梯一次都不许被调")
b, logs, calls, frame = make_bot("on", "12/20", 0.97, "5/18")
got = b._read_task_cost(budget=5.0, screen_image=frame)
check(got == 20, "判定应为 ONNX 的 20（实得 %r）" % (got,))
check(calls["n"] == 0, "模板阶梯必须被跳过（实调 %d 次）" % (calls["n"],))

print("=== 2) off 反向：同输入下阶梯照跑、判定走模板（默认路径零回归）")
b2, logs2, calls2, _ = make_bot("off", "12/20", 0.97, "5/18")
got2 = b2._read_task_cost(budget=5.0, screen_image=frame)
check(calls2["n"] > 0, "off 模式阶梯必须照跑（实调 %d 次）" % (calls2["n"],))
check(got2 == 18, "off 模式判定仍是模板的 18（实得 %r）" % (got2,))

print("=== 3) on + 低置信 ONNX + 模板读得出：判定仍走模板")
b3, logs3, calls3, _ = make_bot("on", "12/20", 0.50, "5/18")
got3 = b3._read_task_cost(budget=5.0, screen_image=frame)
check(got3 == 18 and calls3["n"] > 0,
      "conf 0.50 不过门槛就该落回模板（实得 %r，阶梯 %d 次）" % (got3, calls3["n"]))

print("=== 4) on + 模板空手 + 低置信 ONNX：兜底用 ONNX，留 🔬 行")
b4, logs4, calls4, _ = make_bot("on", "9/22", 0.60, None)
got4 = b4._read_task_cost(budget=5.0, screen_image=frame)
check(got4 == 22, "模板空手时低置信 ONNX 也比盲做便宜（实得 %r）" % (got4,))
rescue = [l for l in logs4 if "花费判定" in l and "onnx" in l]
check(len(rescue) == 1 and "🔬" in rescue[0] and "⚠" not in rescue[0],
      "兜底要留一条不带告警符的 🔬 行（实得 %r）" % (rescue,))

print("=== 5) on + 两边都没有：仍 None（盲做语义不变）")
b5, logs5, _, _ = make_bot("on", "", 0.0, None)
got5 = b5._read_task_cost(budget=5.0, screen_image=frame)
check(got5 is None, "两边空手仍须 None（实得 %r）" % (got5,))

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

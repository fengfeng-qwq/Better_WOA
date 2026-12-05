# -*- coding: utf-8 -*-
"""塔台延长滑条「持续时间」校验切 ONNX（不碰设备）。

判错方向决定闸口：这一处判成"滑到位了"就会直接点延长，比慢半拍贵得多，所以沿用塔台
倒计时那两道闸 —— conf≥0.85 **且**串里带 h/m 标记；任一条不满足就退回模板，行为与
切之前完全一致。要钉住：
  · 高置信带分钟位：采用 ONNX，模板一次都不调用（这就是省下来的那一次 recognize_number）
  · 低置信 / 无分钟位（'30s'）：走模板，值也用模板的
  · available() False：只走模板，且不许抛
  · 反向对照：把切换前那两行原样当参照函数跑，它无论如何都会调一次模板

跑法：python bridge/test_delay_duration.py（非零退出码 = 用例失败）
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
import history_fixtures  # noqa: E402  （同目录兄弟模块，脚本目录天然在 sys.path[0]）
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
os.environ["WOA_DATA_DIR"] = ""
from main_adb import WoaBot  # noqa: E402
from simple_ocr import SimpleOCR  # noqa: E402

BASELINE = "delay_and_tower_main_adb.py"

fails = []
FRAME = np.zeros((900, 1600, 3), np.uint8)


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


class FakeTx(object):
    def __init__(self, text, conf, ok=True):
        self.text, self.conf, self.ok = text, conf, ok
        self.reads = 0

    def available(self):
        return self.ok

    def read_text(self, frame, roi, pad=6, do_trim=True):
        self.reads += 1
        return self.text, self.conf

    def read(self, crop):
        return self.read_text(None, None)


def make_bot(text, conf, tmpl_text, ok=True):
    logs = []
    b = WoaBot(log_callback=lambda m: logs.append(str(m)), config_callback=None, instance_id=9)
    b._tmpl_calls = [0]
    ocr = SimpleOCR(None, os.path.join(ROOT, "engine", "icon"))

    def rec(region, mode="task", screen_image=None):
        b._tmpl_calls[0] += 1
        return tmpl_text
    ocr.recognize_number = rec
    b.ocr = ocr
    b.textocr = FakeTx(text, conf, ok)
    return b, logs


print("=== 1) 高置信且带分钟位：用 ONNX，模板一次都不调")
b, _ = make_bot("30m00s", 0.98, "20m00s")
secs, raw = b._read_delay_duration(FRAME)
check(secs == 1800 and raw == "30m00s", "采用 ONNX 的 1800（实得 %r/%r）" % (secs, raw))
check(b._tmpl_calls[0] == 0, "模板一次都没跑（实得 %d 次）" % b._tmpl_calls[0])
check(b.textocr.reads == 1, "ONNX 只读一次（实得 %d）" % b.textocr.reads)

print("=== 2) 低置信：回落模板，值也用模板的")
b2, _ = make_bot("30m00s", 0.60, "20m00s")
secs2, raw2 = b2._read_delay_duration(FRAME)
check(secs2 == 1200 and raw2 == "20m00s", "低置信不许直采（实得 %r/%r）" % (secs2, raw2))
check(b2._tmpl_calls[0] == 1, "回落跑了模板（实得 %d 次）" % b2._tmpl_calls[0])

print("=== 3) conf 够但串是 '30s'（无分钟位）：照样走模板")
b3, _ = make_bot("30s", 0.99, "20m00s")
secs3, raw3 = b3._read_delay_duration(FRAME)
check(secs3 == 1200 and b3._tmpl_calls[0] == 1,
      "漏位形状不直采（实得 %r，模板 %d 次）" % (secs3, b3._tmpl_calls[0]))

print("=== 4) 分数正好压在 0.85：算达标")
b4, _ = make_bot("30m00s", 0.85, "20m00s")
check(b4._read_delay_duration(FRAME)[0] == 1800, "conf=0.85 采用 ONNX")

print("=== 5) 模型不在：只走模板、不抛")
b5, logs5 = make_bot("30m00s", 0.99, "20m00s", ok=False)
secs5, raw5 = b5._read_delay_duration(FRAME)
check(secs5 == 1200 and b5.textocr.reads == 0, "没模型就完全走模板（实得 %r）" % (secs5,))
check(b5._tmpl_calls[0] == 1, "模板跑一次（实得 %d）" % b5._tmpl_calls[0])

print("=== 6) ONNX 读不出（空串）：模板补上；模板也空手时交回 None")
b6, _ = make_bot("", 0.0, "20m00s")
check(b6._read_delay_duration(FRAME)[0] == 1200, "空串回落模板")
b7, _ = make_bot("", 0.0, None)
check(b7._read_delay_duration(FRAME) == (None, ""), "两边都空手 = (None,'')")

print("=== 7) 反向对照：切换前那两行无论如何都会调一次模板")
old_src = history_fixtures.read_text(BASELINE)
seg = old_src.split("def _set_delay_slider", 1)[1].split("def _reliable_click", 1)[0]
check("text = self.ocr.recognize_number(self.DELAY_DURATION_OCR_REGION" in seg,
      "参照函数照抄的那两行确实来自固定基线 %s 的 _set_delay_slider" % BASELINE)
check("_read_delay_duration" not in seg, "那一版里还没有这个helper")


def old_read(b, frame):
    text = b.ocr.recognize_number(b.DELAY_DURATION_OCR_REGION, mode='task', screen_image=frame)
    return (b.ocr.parse_tower_time(text) if text else None), (text or "")


b8, _ = make_bot("30m00s", 0.98, "20m00s")
old_secs, _ = old_read(b8, FRAME)
check(old_secs == 1200 and b8._tmpl_calls[0] == 1,
      "旧写法在高置信帧上仍然只信模板（实得 %r/%d 次）" % (old_secs, b8._tmpl_calls[0]))

print("failed=%d" % len(fails))
sys.exit(1 if fails else 0)

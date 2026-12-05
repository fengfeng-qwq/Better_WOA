# -*- coding: utf-8 -*-
"""地勤判定器的纯逻辑测试（不碰设备）。

用 2026-10-24 金标里的两个真实边界做锚：
- L0009：模板 70、ONNX 19、conf 0.97 → 应选 ONNX 19；
- L0063：模板 6、ONNX 11、conf 0.77 → 应回退模板 6。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "engine"))
from core.staff_decider import choose_staff, CONF_THRESHOLD  # noqa: E402

fails = []


def check(got, want, msg):
    print(("  ok   " if got == want else "  FAIL ") + msg)
    if got != want:
        fails.append(msg)


check(choose_staff(70, 19, 0.97), (19, "onnx_high_conf"),
      "L0009：高置信 ONNX 覆盖模板（实得 %r）" % (choose_staff(70, 19, 0.97),))
check(choose_staff(6, 11, 0.77), (6, "template_fallback"),
      "L0063：低置信 ONNX 回退模板（实得 %r）" % (choose_staff(6, 11, 0.77),))
check(choose_staff(None, 11, 0.77), (11, "onnx_only"),
      "模板没有、ONNX 低置信也要用 ONNX（总比没有强）")
check(choose_staff(6, None, 0.0), (6, "template_fallback"),
      "ONNX 没读出来就用模板")
check(choose_staff(None, None, 0.9), (None, "none"),
      "两边都没有返回 None")
check(choose_staff(70, 19, CONF_THRESHOLD), (19, "onnx_high_conf"),
      "恰好等于阈值也走 ONNX（>=，不是 >）")
check(choose_staff(70, 19, "bad"), (70, "template_fallback"),
      "置信度不是数字时保守回退模板")
check(choose_staff(70, 19, 0.849), (70, "template_fallback"),
      "0.849 低于阈值走模板")
check(choose_staff(2, 23, 0.88), (23, "onnx_high_conf"),
      "52/75 这类 conf 0.88 的切边读数也要用 ONNX（2026-10-24 真机）")

print("\n%s" % ("ALL STAFF-DECIDER TESTS PASS" if not fails else ("FAILED: %r" % fails)))
sys.exit(1 if fails else 0)

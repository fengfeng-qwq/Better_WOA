# -*- coding: utf-8 -*-
"""影子解析器的真机边界（纯逻辑，不碰设备）。

2026-10-24 14:49 真机：ONNX 把 '52/75' 的斜杠读成 '1'，交回 '52175'；
模板读成 73/75（可用 2），真值是 23。解析器必须能拆这一种，且不猜普通杂串。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "engine"))
from main_adb import WoaBot  # noqa: E402

parse = WoaBot._parse_staff_val
fails = []


def check(got, want, msg):
    print(("  ok   " if got == want else "  FAIL ") + msg)
    if got != want:
        fails.append(msg)


check(parse(None, "45/75"), 30, "正常 45/75 → 30")
check(parse(None, "52175"), 23, "斜杠读成 1 的 52175 → 52/75 → 23")
check(parse(None, "40/71 4"), 31, "分母后隔空格的杂点仍按 40/71 读（旧解析器会读成 714）")
check(parse(None, "49/103"), 54, "三位数总数 49/103 → 54（2026-10-24 20:03 真机）")
check(parse(None, "199/422"), 223, "总人数 422 的大机场照常解析（2026-10-25 15:12 真机，上限已提到 700）")
check(parse(None, "68/714"), None, "总数超过 700 的含糊串不猜")
check(parse(None, "49/1030"), None, "三位分母后还有数字仍不猜")
check(parse(None, "¥41/71"), 30, "前缀杂点跳过")
check(parse(None, "5/75"), 70, "短分子照常解析")
check(parse(None, "12345"), None, "5 位但中间不是 1 不按斜杠拆")
check(parse(None, ""), None, "空串")

print("\n%s" % ("ALL STAFF-PARSE TESTS PASS" if not fails else ("FAILED: %r" % fails)))
sys.exit(1 if fails else 0)

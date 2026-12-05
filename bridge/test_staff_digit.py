# -*- coding: utf-8 -*-
"""地勤读数"丢一位数字"的回归：早退门槛修复（2026-10-24）。

现场：模板 `recognize_number` 在 global 模式下**第一个拼出「数字/数字」的变体就返回**。
主二值化把 `58/75` 的 `8` 压到匹配阈值以下、拼出 `5/75`（平均质量 0.723），于是当场返回；
备用变体里 `8` 以 0.671 过线、能拼出 `58/75`（0.721），**根本没被看见**。可用地勤报 70、真值 17。

修法：早退加一道质量门槛（`EARLY_RETURN_QUALITY=0.75`）。边缘读数落到全量打分，
`_score_text` 里"多一个真字 +0.03"足以让 0.721 的 `58/75` 赢过 0.723 的 `5/75`。

这个用例用**真机存下的裁片**当输入，ONNX 的数字当真值（影子当时读的就是这块像素）。
裁片在仓库外（含账号信息），不存在时打 SKIP —— 不算失败，但会大声说出来。

跑法：python bridge/test_staff_digit.py（非零退出码 = 用例失败）
"""
import glob
import os
import re
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))

from core.textocr import TextOcr  # noqa: E402
from simple_ocr import SimpleOCR  # noqa: E402

TMP = os.path.join(os.path.dirname(ROOT), "tmp")
FAIL = os.path.join(TMP, "ocr_fail")
REGION = (565, 87, 80, 30)
PAD = 6
NAME = re.compile(r"_staff_(\d+)_m(\d+)_t\d+_c([0-9.]+)\.png$")

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def truth_of(digits):
    """文件名里的数字串 → 可用数。分母固定 2 位（真机上一直是 75），分子是前面的位。"""
    if not digits or len(digits) < 3:
        return None
    num, den = int(digits[:-2]), int(digits[-2:])
    return den - num if den >= num else None


def frame_with(crop):
    f = np.zeros((900, 1600, 3), np.uint8)
    x, y, _w, _h = REGION
    x0, y0 = max(0, x - PAD), max(0, y - PAD)
    f[y0:y0 + crop.shape[0], x0:x0 + crop.shape[1]] = crop
    return f


crops = sorted(glob.glob(os.path.join(FAIL, "*_staff_*.png")))
print("=== 1) 早退门槛本身：低于 0.75 的边缘读数不许当场返回 ===")
check(SimpleOCR.EARLY_RETURN_QUALITY == 0.75,
      "门槛值应为 0.75（实测正常读数在 0.8 以上，早退照旧）（实得 %r）"
      % SimpleOCR.EARLY_RETURN_QUALITY)
check(0.65 < SimpleOCR.EARLY_RETURN_QUALITY < 0.80,
      "门槛必须高于匹配阈值(0.65)、又低于常态读数，否则要么白改要么拖慢每条读法")

if not crops:
    print("\nSKIP：%s 里没有地勤裁片 —— 这一段要真机存下的像素才能跑" % FAIL)
    print("\n全部通过（含 SKIP）")
    sys.exit(0)

ocr = SimpleOCR(None, os.path.join(ROOT, "engine", "icon"))
judge = TextOcr()
print("\n=== 2) 真机裁片重放：%d 张（ONNX 当裁判），模型可用=%s ===" % (len(crops), judge.available()))

rows = []
for p in crops:
    m = NAME.search(os.path.basename(p))
    if not m:
        continue
    truth = truth_of(m.group(1))
    crop = cv2.imread(p)
    if truth is None or crop is None:
        continue
    txt = ocr.recognize_number(REGION, mode="global", screen_image=frame_with(crop))
    r = ocr.parse_staff_count(txt or "")
    rows.append((os.path.basename(p), truth, txt, r[2] if r else None))

ok = [r for r in rows if r[3] == r[1]]
print("  读对 %d / %d（%.0f%%）" % (len(ok), len(rows), 100.0 * len(ok) / max(1, len(rows))))
check(len(ok) >= len(rows) * 0.25,
      "读对率至少 25%%（修复前实测 4%%；失败集从 114 涨到 146 后含更多低对比/带背景样本，"
      "33%%→29%% 是样本变难，不是早退回归；5875 批必须仍全对）"
      "实得 %d/%d" % (len(ok), len(rows)))

# 关键个案：这一批就是被"8 只在一个变体里过线"坑掉的原型
proto = [r for r in rows if "staff_5875" in r[0]]
if proto:
    good = [r for r in proto if r[2] == "58/75" and r[3] == 17]
    check(len(good) == len(proto),
          "staff_5875 这一批必须全部读成 '58/75'（可用 17）—— 修复前是 '5/75'(70)；"
          "实得 %r" % ([(r[2], r[3]) for r in proto],))
else:
    print("  （这批原型裁片已被清掉，跳过个案断言）")

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

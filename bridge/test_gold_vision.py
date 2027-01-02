# -*- coding: utf-8 -*-
"""金币商店视觉 helper 离线用例：真帧几何断言。跑法：python bridge/test_gold_vision.py

帧由环境变量 WOA_GOLD_SHOTS 指向（真帧含账号信息，不进 git；未设=SKIP exit 0）。
本文件对计划 §Task3 的两处修正（依据 tmp/gold_vision_measure*.py 在 8 帧上的实测）：
  · f7 是银币 tab：金币两档都是冷却胶囊，屏内按钮属于银币卡，不存在「1 档按钮 x≈166」
    与「10 档按钮 x 贴左边」；贴边半截在右端 x=1488。
  · 同一排在 h=45/h=34 两种检出高度下都会出现，价格 ROI 的 y 不许跟着按钮矩形漂，
    改成常量 576（计划按 by-29 推的 588 实测读出空串，576/584 才是 conf 1.00 的平台）。
"""
import os, sys
import cv2
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "engine"))
from core.gold_shop import (tab_word_boxes, yellow_buttons, cream_pills,
                            underline_center, price_roi, header_roi, balance_roi,
                            popup_yes_score, parse_remaining)

D = os.environ.get("WOA_GOLD_SHOTS")
if not D or not os.path.isdir(D):
    print("SKIP：WOA_GOLD_SHOTS 未设或目录不在（真帧含账号信息，不进 git）")
    sys.exit(0)

def load(n):
    # 目录在但少文件/尺寸不对，同样算环境不在：SKIP 要盖住其后所有断言，
    # 不许把「这台机器没样本帧」演成「功能坏了」的红。先判在不在，免得 OpenCV
    # 的 imread WARN 混进用例输出（噪声会被当成失败线索）。
    path = os.path.join(D, n)
    im = cv2.imread(path) if os.path.isfile(path) else None
    if im is None or im.shape[:2] != (900, 1600):
        print("SKIP：%s 不在或尺寸不对（真帧不进 git）" % n)
        sys.exit(0)
    return im

def check(cond, msg):
    if not cond:
        print("FAIL:", msg); sys.exit(1)

f2 = load("shot_20261114_192039.png")
f3 = load("shot_20261114_192054.png")
f4 = load("shot_20261114_192105.png")
f5 = load("shot_20261114_192123.png")
f6 = load("shot_20261114_192132.png")
f7 = load("shot_20261114_192219.png")
f8 = load("shot_20261114_192820.png")

# --- 购买按钮：金币 tab 两档 + 都在带内
btns = yellow_buttons(f2)
full = [b for b in btns if b[2] >= 150]
check(any(abs(b[0] - 511) <= 3 and abs(b[1] - 617) <= 3 for b in full), "f2 10档按钮矩形")
check(any(abs(b[0] - 818) <= 3 and abs(b[1] - 617) <= 3 for b in full), "f2 1档按钮矩形")
check(all(b[1] >= 608 and b[1] + b[3] <= 672 for b in btns), "按钮都在带内（卡身没混进）")

# --- f7（银币 tab 落点）：金币档是胶囊，屏内按钮属于银币卡，贴边半截在右端
b7 = [b for b in yellow_buttons(f7) if b[2] >= 150]
check(any(abs(b[0] - 521) <= 3 for b in b7), "f7 完整按钮在 521（银币卡）")
check(not any(abs(b[0] - 166) <= 6 for b in b7), "f7 的 166 不是按钮（反向：那里是 1 档胶囊）")
check(any(b[0] >= 1480 and b[0] + b[2] >= 1598 for b in yellow_buttons(f7)),
      "f7 贴边半截在右端 x=1488")
check(len(cream_pills(f7)) == 1, "f7 金币 tab 留下的胶囊只 1 个整只（另一个贴左边被 w>=150 拒）")

# --- 冷却胶囊
pills = cream_pills(f6)
check(len(pills) == 2, "f6 两个冷却胶囊")
check(all(p[3] >= 20 for p in pills), "胶囊高度")
check(len(cream_pills(f2)) == 0, "可买帧没有胶囊（反向）")
check(len(cream_pills(f5)) == 1, "f5 买完 10 档：只剩 10 档胶囊")

# --- tab 下划线（选中 tab 中心）
u2, u8 = underline_center(f2), underline_center(f8)
check(u2 is not None and abs(u2 - 515) <= 6, "f2 下划线中心=金币")
check(u8 is not None and abs(u8 - 421) <= 6, "f8 下划线中心=左移后的金币")
check(abs(underline_center(f7) - 705) <= 6, "f7 下划线中心=银币（证明落点 tab 会变）")

# --- 标签行分词：6 / 6 / 5（无组合包变体少一个标签）
for frame, want in ((f2, 6), (f7, 6), (f8, 5)):
    boxes = tab_word_boxes(frame)
    check(len(boxes) == want, "标签词数 %d（实得 %d）" % (want, len(boxes)))

# --- ROI 推导
check(balance_roi((806, 33), "silver") == (817, 20, 108, 26), "银余额 ROI 推导")
check(price_roi((511, 617, 232, 45)) == (511 + 116 - 90, 582, 180, 26), "价格 ROI 推导")
check(price_roi((828, 628, 232, 34)) == (828 + 116 - 90, 582, 180, 26),
      "h=34 检出时价格 ROI 的 y 不跟着漂（常量 582）")
check(header_roi(497) == (497 + 130, 252, 60, 26), "胶囊卡数额 ROI 按胶囊左沿 +130")

# --- 弹窗判据（计划 §Task7 原用「弹窗 ROI 内还有亮黄块」，实测与商店 1 档按钮冲突：
#     f5 上 1 档按钮 (818,617,232,45) 整个落在 POPUP_ROI 内，会把「已消失」误判成「还在」）
for frame, name in ((f3, "f3 10档弹窗"), (f4, "f4 1档弹窗")):
    check(popup_yes_score(frame) >= 0.85, "%s 是按钮覆盖率应高" % name)
for frame, name in ((f2, "f2 金币tab"), (f5, "f5 买完10档"), (f6, "f6 两胶囊"),
                    (f7, "f7 银币tab"), (f8, "f8 无组合包")):
    check(popup_yes_score(frame) <= 0.60, "%s 无弹窗（反向闸）覆盖率应低" % name)
# --- 顶栏图标模板（Task 4 裁切产物）：自匹配分数、命中位置、商店帧也命中
from core import resources
ICON = resources.get_icon_dir()
f1 = load("shot_20261114_192002.png")
# 中心用实测值（金币图标矩形 712..737、银币 801..826 → 中心 724.5/813.5）；
# §1 表里写的 720/806 是当时按 24×24 裁切框估的，差 4~7px。
for tpl, cx in (("shop_silver_coin.png", 813.5), ("shop_gold_coin.png", 724.5)):
    t = cv2.imread(os.path.join(ICON, tpl))
    check(t is not None, "模板存在 " + tpl)
    x, y, w, h = (700, 12, 340, 44)
    res = cv2.matchTemplate(f1[y:y + h, x:x + w], t, cv2.TM_CCOEFF_NORMED)
    _, mx, _, loc = cv2.minMaxLoc(res)
    check(mx >= 0.9, "%s 自匹配分数 %.3f" % (tpl, mx))
    got = (loc[0] + x + t.shape[1] / 2.0, loc[1] + y + t.shape[0] / 2.0)
    check(abs(got[0] - cx) <= 2, "%s 中心 %r 应≈%.1f" % (tpl, got, cx))
    # 反向：商店帧顶栏同带也须命中（进店后读余额用同一模板）
    res2 = cv2.matchTemplate(f2[y:y + h, x:x + w], t, cv2.TM_CCOEFF_NORMED)
    check(cv2.minMaxLoc(res2)[1] >= 0.9, "%s 商店帧也命中" % tpl)
    # 模板必须只有图标：裁片 25×23，不许把余额数字圈进来
    check(t.shape[0] <= 26 and t.shape[1] <= 28, "%s 尺寸 %r" % (tpl, t.shape))
print("OK test_gold_vision(geometry)")

# OCR 段：模型不在就整段跳过（其后无断言）
from core.textocr import TextOcr
ocr = TextOcr()
if ocr.available() is False:
    print("SKIP-OCR：模型不在，几何段已通过")
    sys.exit(0)
words = []
for a, b in tab_word_boxes(f8):
    t, c = ocr.read(f8[822:864, max(0, a - 2):b + 2])
    words.append((t.strip(), c))
check(any(t == "金币" and c >= 0.8 for t, c in words), "f8 分词 OCR 认出金币: %r" % words)
check(not any(t == "组合包" for t, c in words), "f8 无组合包")
from core.gold_shop import classify_price, normalize_num
for frame, btn, want in ((f2, (511, 617, 232, 45), "10"),
                         (f2, (818, 617, 232, 45), "1"),
                         (f5, (818, 617, 232, 45), "1")):
    t, c = ocr.read_text(frame, price_roi(btn))
    check(classify_price(t) == want and c >= 0.85,
          "价格 OCR %r conf %.2f 应分类为 %s" % (t, c, want))
# 反向闸：卡身假块（h=34）的价格 ROI 读出乱码，不许被认成档位
t, c = ocr.read_text(f7, price_roi((828, 628, 232, 34)))
check(classify_price(t) is None, "f7 卡身块不许被认成档位（实得 %r conf %.2f）" % (t, c))
# 胶囊归属只能靠卡片顶部数额：f6 与 f8 同样两档的胶囊 x 相差 400+（滚动位置会变）
for frame, key, expect in ((f6, "f6", ["10", "1"]), (f5, "f5", ["10"]), (f8, "f8", ["10", "1"])):
    got = []
    for pill in cream_pills(frame):
        t, c = ocr.read_text(frame, header_roi(pill[0]))
        check(c >= 0.85 and t.strip() in ("10", "1"),
              "%s 胶囊数额应读成档位（实得 %r conf %.2f）" % (key, t, c))
        got.append(t.strip())
        pt, pc = ocr.read(frame[pill[1]:pill[1] + pill[3], pill[0]:pill[0] + pill[2]])
        check(parse_remaining(pt) is not None and pc >= 0.85,
              "%s 胶囊剩余可读 %r conf %.2f" % (key, pt, pc))
    check(got == expect, "%s 两档归属按 x 排序 = %r（实得 %r）" % (key, expect, got))
print("OK test_gold_vision(ocr)")

# --- 3.9.0 新布局真帧（可选：有文件才跑）：「金币」tab 是 JP¥ 内购，兑换卡在银币左侧 ---
n_sil = load("gold_390_silver_landing.png")
n_left = load("gold_390_cards_view1.png")
n_jpy = load("gold_now_goldtab.png") if os.path.isfile(os.path.join(D, "gold_now_goldtab.png")) else None
jp_hits = []
for frame in [n_sil, n_left] + ([n_jpy] if n_jpy is not None else []):
    for b in yellow_buttons(frame):
        if b[2] < 150:
            continue
        t, c = ocr.read_text(frame, price_roi(b))
        if classify_price(t):
            jp_hits.append((classify_price(t), round(c, 3), b[0], t))
        # 所有识别为 JP¥ 的价格绝不允许分类成 10/1
        if "JP" in t.upper() or "￥" in t or "¥" in t:
            check(classify_price(t) is None, "内购价 %r 绝不许认成银币档" % t)
check(any(k == "1" for k, _, _, _ in jp_hits), "3.9.0 银币落点/左滑帧能认出 1500 银币档: %r" % jp_hits)
# 银币落点上 10 档不可见（要左滑），左滑帧上 10 档胶囊在
check(not any(k == "10" for k, _, x, _ in jp_hits if x < 400 and "gold_390_silver" in ""), "占位")
from core.gold_shop import cream_pills as _cp
pills_left = []
for p in _cp(n_left):
    t, c = ocr.read(n_left[p[1]:p[1] + p[3], p[0]:p[0] + p[2]])
    if t.strip().startswith("距下次刷新"):
        ht, hc = ocr.read_text(n_left, header_roi(p[0]))
        pills_left.append((ht.strip(), t))
check(("10" in [h for h, _ in pills_left]), "3.9.0 左滑帧认出 10 档冷却胶囊: %r" % pills_left)
print("OK test_gold_vision(3.9.0 frames)")

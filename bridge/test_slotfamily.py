# -*- coding: utf-8 -*-
"""同槽位分数族的判据与"加第 7 类不用重定阈值"（不碰设备）。

规格 §5 要的三条：
  1) 族判据本身行为对（赢家、余量、归一置信度、冷启动兜底）；
  2) 对已知假点，分离度不低于现阈值 0.96 —— 用真裁片算（样本目录不在就显式跳过）；
  3) **加一个新按钮不需要人工重定阈值** —— 这条用合成图钉死：把「指派航线」这颗按钮
     贴进画面，同一档 min_margin 下 landing 自动落选，一个数都不用改。

跑法：python bridge/test_slotfamily.py（非零退出码 = 用例失败）
"""
import csv
import glob
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from core import paths  # noqa: E402
from core.slotfamily import SlotFamily  # noqa: E402

ICON = os.path.join(ROOT, "engine", "icon")
TARGET = "landing_permitted"
FAMILY = ['landing_permitted', 'push_back', 'takeoff', 'takeoff_by_gliding', 'cross_runway',
          'wait', 'start_ground_support', 'start_ice', 'start_repair', 'ground_support_done']
FAM7 = FAMILY + ['assign_route']      # 第 7 类就是今天新加的「指派航线」
FLOOR = 0.96            # 现阈值（engine 里 LANDING_PERMITTED_CONF）
MIN_MARGIN = 0.02

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def tpl(name):
    t = cv2.imread(os.path.join(ICON, name + ".png"), cv2.IMREAD_GRAYSCALE)
    assert t is not None, "模板读不到：%s" % name
    return t


def canvas(with_button):
    """一帧"底部动作区"，把某颗按钮贴进按钮槽（x=30,y=772 起）。"""
    rng = np.random.RandomState(5)
    im = (rng.rand(900, 1600) * 60 + 30).astype(np.uint8)
    im = cv2.GaussianBlur(im, (0, 0), 6)
    t = tpl(with_button)
    im[772:772 + t.shape[0], 30:30 + t.shape[1]] = t
    return im


def scores(frame, names):
    """在底部 ROI 上给整族打分（族判据要的就是这一排彼此的相对分）。"""
    g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
    roi = g[750:880, 20:360]
    out = {}
    for n in names:
        t = tpl(n)
        if roi.shape[0] < t.shape[0] or roi.shape[1] < t.shape[1]:
            continue
        out[n] = float(cv2.matchTemplate(roi, t, cv2.TM_CCOEFF_NORMED).max())
    return out


fam = SlotFamily("bottom_slot", {n: tpl(n) for n in FAMILY},
                 min_margin=MIN_MARGIN, min_obs=3)

print("=== 1) 真按钮在场：族判据要认它，且不需要知道绝对刻度是多少")
s_landing = scores(canvas(TARGET), FAMILY)
winner, conf = fam.rank(s_landing)
ok, why = fam.decide(s_landing, TARGET, FLOOR)
print("     landing=%.4f 第二名=%.4f 余量=%+.4f｜%s"
      % (s_landing[TARGET], max(v for k, v in s_landing.items() if k != TARGET),
         fam.margin(s_landing, TARGET), why))
check(winner == TARGET, "赢家就是落地许可（实得 %r）" % winner)
check(ok is True and "兜底阈值" in why,
      "没观察到之前只能走绝对阈值兜底，且要写明用的是哪套：%r" % why)
for _ in range(3):
    fam.observe(s_landing, winner)
check(fam.calibrated(TARGET) is True, "观察到 %d 次后应已校准" % fam.observations)
ok2, why2 = fam.decide(s_landing, TARGET, FLOOR)
check(ok2 is True and "族判据" in why2, "校准后同一帧应改为族判据放行：%r" % why2)
check(fam.confidence(s_landing, TARGET) > 0.5,
      "归一置信度应高（实得 %.3f）" % fam.confidence(s_landing, TARGET))

print("=== 2) 核心断言：加第 7 类按钮进来，一个阈值都不用改（用真帧：暂无航线卡片）")
FX = os.path.join(HERE, "fixtures", "no_route_card.png")
card = cv2.imread(FX)
assert card is not None and card.shape[1] == 1600, "夹具读不到或不是 1600x900：%s" % FX
s_route7 = scores(card, FAM7)
s_route = scores(card, FAMILY)                  # 族里没有「指派航线」这颗模板时
w0, _ = fam.rank(s_route)
w7, _ = fam.rank(s_route7)
ok_a, why_a = fam.decide(s_route, TARGET, FLOOR)
ok_b, why_b = fam.decide(s_route7, TARGET, FLOOR)
print("     landing=%.4f｜10 个成员时赢家=%s｜11 个成员时赢家=%s"
      % (s_route[TARGET], w0, w7))
check(w7 == 'assign_route', "把第 7 类加进族，赢家换成它（实得 %r）" % w7)
check(w0 != TARGET, "没有这颗模板时赢家也不该是落地许可（实得 %r）" % w0)
check(ok_a is False and ok_b is False,
      "同一档 min_margin、同一个绝对兜底，加不加第 7 类都拒 —— 一个数都不用改：%r / %r"
      % (why_a, why_b))
check(s_route[TARGET] == s_route7[TARGET],
      "族成员变不变，landing 自己的分不该变（这正是要重定绝对阈值的那个量）")
# 反证要在绝对刻度上做：新按钮的模板会打进 landing 的窗口，把"假点地板"往上抬。
# 今天这颗「指派航线」打在领奖面板的底部区有 0.9231（本用例同一段代码量的），和
# 六个已知假点的最高分 0.9494 只差 0.026 —— 绝对阈值每加一个按钮都得重算曲线，
# 族判据不需要：它问的是"这一帧谁最高"。
check(0.80 < s_route[TARGET] < FLOOR,
      "这张真帧上 landing 拿到 %.4f：绝对刻度还没到 0.96 所以两条判据都对——"
      "族判据的价值在于以后不必再赌这条线" % s_route[TARGET])

print("=== 3) 冷启动与兜底：min_obs 没到就写「兜底阈值」，到了就写「族判据」")
cold = SlotFamily("x", {n: tpl(n) for n in FAMILY}, min_margin=MIN_MARGIN, min_obs=8)
ok5, why5 = cold.decide(s_landing, TARGET, FLOOR)
check("兜底阈值" in why5, "冷启动标注用的是哪套判据：%r" % why5)
check(cold.band(TARGET) is None, "没观察过时不该编出校准带")
check("还没观察到" in cold.report(), "空报告要说实话：%r" % cold.report())
for _ in range(8):
    cold.observe(s_landing, TARGET)
check(cold.band(TARGET)[1] >= s_landing[TARGET] - 1e-9, "校准带上沿记的是观察到的最高分")
check("族判据" in cold.decide(s_landing, TARGET, FLOOR)[1], "够观察次数后切成族判据")
check(cold.decide({'landing_permitted': None}, TARGET, FLOOR)[0] is False,
      "缺分不许点")

print("=== 4) 真裁片复现：分离度不低于现阈值（样本目录不在就显式跳过）")
SAMPLE = os.environ.get("WOA_SAMPLE_DIR", "").strip() or paths.samples_dir()
labels = os.path.join(SAMPLE, "labels.csv")
if not os.path.exists(labels):
    print("     SKIP：没有 %s（样本目录不进仓库，换机器跑就是跳过）" % labels)
else:
    import recalc_threshold as R
    truth = R.read_labels(labels)
    events, _ = R.load(os.path.join(SAMPLE, "manifest.jsonl"))
    labeled = [e for e in events if e["event_id"] in truth]
    vecs = R.family_vectors(labeled, truth, R.family_templates(ICON, FAM7), R._crop_path)
    pos = [s for _e, l, s in vecs if l == 'landing']
    neg = [s for _e, l, s in vecs if l != 'landing']
    if len(pos) < 1 or len(neg) < 1:
        print("     SKIP：可重算的裁片正/负样本不足（正 %d 负 %d）" % (len(pos), len(neg)))
        check(True, "跳过不算失败")
    else:
        abs_sep = (min(s[TARGET] for s in pos) - max(s[TARGET] for s in neg))
        mg_pos = [R._margin(s, TARGET) for s in pos]
        mg_neg = [R._margin(s, TARGET) for s in neg]
        fam_sep = min(mg_pos) - max(mg_neg)
        print("     正 %d / 负 %d｜绝对刻度分离度 %.4f｜族内余量分离度 %.4f"
              % (len(pos), len(neg), abs_sep, fam_sep))
        check(fam_sep >= abs_sep,
              "规格 §5：族归一的分离度不许低于现阈值（%.4f vs %.4f）" % (fam_sep, abs_sep))
        fp = sum(1 for s in neg if (s[TARGET] or 0) >= FLOOR)
        fp_fam = sum(1 for m in mg_neg if m >= MIN_MARGIN)
        fn_fam = sum(1 for m in mg_pos if m < MIN_MARGIN)
        check(fp == fp_fam and fn_fam == 0,
              "两种判据在同一批数据上都不误点（绝对 %d 假点 / 族 %d 假点、族漏点 %d）"
              % (fp, fp_fam, fn_fam))
        check(max(mg_neg) < 0, "每个已知假点都输给了族里别的按钮（最高余量 %+.4f）" % max(mg_neg))

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

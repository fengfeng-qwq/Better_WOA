# -*- coding: utf-8 -*-
"""三帧投票找离群帧：判据、失灵条件与成本（不碰设备）。

规格 §4 要求用 3 帧（BetterGI 用 4 帧），2 票即判离群。这里要证明的不是"跑通了"，
而是**它能区分**：往三帧里塞一张撕裂帧，必须被点出来；三帧都干净时必须说没有共识
（否则主循环会把每一帧都当坏帧丢）。

跑法：python bridge/test_framevote.py（非零退出码 = 用例失败）
"""
import os
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
from core.framevote import diff_matrix, outlier_index, usable  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def clean():
    """一张"像游戏画面"的底图：低频噪声 + 底部一条动作按钮带。"""
    rng = np.random.RandomState(7)
    im = (rng.rand(900, 1600) * 60 + 30).astype(np.uint8)
    im = cv2.GaussianBlur(im, (0, 0), 6)
    im = cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)
    cv2.rectangle(im, (60, 776), (316, 821), (0, 200, 240), -1)
    return im


def torn(f, seed):
    """撕裂帧：半个屏幕还是旧的 —— 全局相似度可能仍然很高，块状差异像素才数得出来。"""
    g = f.copy()
    rng = np.random.RandomState(seed)
    g[0:450, :] = rng.randint(0, 255, (450, 1600, 3), dtype=np.uint8)
    return g


A = clean()
A2 = clean()                                    # 同一底图的另一帧（只动了几个像素）
A2[500:502, 900:902] = (255, 0, 0)
T = torn(A, 99)

print("=== 1) 塞进撕裂帧，必须被点出来（三个位置都试）")
for i, order in enumerate([(T, A, A2), (A, T, A2), (A, A2, T)]):
    idx = outlier_index(list(order))
    check(idx == i, "撕裂帧放在第 %d 位 → 应判 %d，实得 %r" % (i, i, idx))

print("=== 2) 三帧都干净时必须没有共识（不然每帧都会被丢）")
check(outlier_index([A, A2, clean()]) is None, "全是干净帧应返回 None")
dm = diff_matrix([A, A2, clean()])
check(dm is not None and max(max(r) for r in dm) < 2000,
      "干净帧之间差异像素应很小（实得 %d）" % max(max(r) for r in dm))

print("=== 3) 帧数不够 / 有 None 不投")
check(outlier_index([A, A]) is None, "只有 2 帧不投")
check(outlier_index([A, None, A2]) is None, "含 None 不投")
check(usable([A, A2, clean()]) is True, "三帧同形状应可投")

print("=== 4) 截图方案自降级会换分辨率，形状不一致不许投（尺子的锅不是画面的锅）")
check(outlier_index([A, A2, cv2.resize(A, (1280, 720))]) is None,
      "混入不同分辨率必须返回 None")

print("=== 5) 差异并列时没有共识")
dm_tie = [[0, 500, 500], [500, 0, 500], [500, 500, 0]]
check(outlier_index([], dm=dm_tie) is None, "两两差异全相等应返回 None（无共识）")
check(outlier_index([], dm=[[0, 10, 30], [10, 0, 20], [30, 20, 0]]) == 2,
      "差异有主次时应判最极端那帧（实得 %r）" % outlier_index([], dm=[[0, 10, 30], [10, 0, 20], [30, 20, 0]]))

print("=== 6) 真截图上的判别力：少数派那张要被点出来")
fix = os.path.join(HERE, "fixtures")
p1 = cv2.imread(os.path.join(fix, "reward_step1_panel.png"))
p2 = cv2.imread(os.path.join(fix, "reward_step2_confirm.png"))
assert p1 is not None and p2 is not None, "夹具读不到"
p1 = cv2.resize(p1, (1600, 900), interpolation=cv2.INTER_AREA)
p2 = cv2.resize(p2, (1600, 900), interpolation=cv2.INTER_AREA)   # 引擎也是这么归一化的
p1b = p1.copy()
p1b[10:14, 10:14] = (0, 0, 0)                   # 同一页的两帧，几乎一样
idx = outlier_index([p1, p1b, p2])
check(idx == 2, "两张领奖面板 + 一张确认页 → 应判第 2 帧离群（实得 %r）" % idx)
dm2 = diff_matrix([p1, p1b, p2])
check(dm2 is not None and dm2[0][1] < dm2[0][2],
      "同页两帧的差异应远小于跨页（同页 %d vs 跨页 %d）" % (dm2[0][1], dm2[0][2]))
check(outlier_index([p1, p1b, cv2.resize(p1, (1280, 720))]) is None,
      "真帧也不能靠分辨率蒙对")

print("=== 7) 成本红线：3 帧比较必须 < 2× 一次全屏匹配")
tpl_path = os.path.join(ROOT, "engine", "icon", "get_award_1.png")
tpl = cv2.imread(tpl_path, cv2.IMREAD_GRAYSCALE)
gray = cv2.cvtColor(A, cv2.COLOR_BGR2GRAY)
tm = []
for _ in range(15):
    t0 = time.perf_counter()
    cv2.matchTemplate(gray, tpl, cv2.TM_CCOEFF_NORMED)
    tm.append((time.perf_counter() - t0) * 1000)
tm.sort()
match_ms = tm[len(tm) // 2]
tv = []
for _ in range(15):
    t0 = time.perf_counter()
    outlier_index([A, A2, T])
    tv.append((time.perf_counter() - t0) * 1000)
tv.sort()
vote_ms = tv[len(tv) // 2]
print("     全屏匹配 p50 %.2fms（规格写 25~29ms，这台机器此刻在负载下）｜3 帧投票 p50 %.2fms"
      % (match_ms, vote_ms))
check(vote_ms < 2 * match_ms, "3 帧投票 %.2fms 必须 < 2× 全屏匹配 %.2fms" % (vote_ms, 2 * match_ms))
check(vote_ms < 25.0, "投票自身要能忽略不计（实得 %.2fms，红线 25ms）" % vote_ms)

print("=== 8) dm 复用不重复算，且传 dm 与不传结果一致")
dm_pre = diff_matrix([A, A2, T])
t0 = time.perf_counter()
r1 = outlier_index([A, A2, T], dm=dm_pre)
r2 = outlier_index([A, A2, T])
check(r1 == r2 == 2, "传 dm 与现算结果一致（%r vs %r）" % (r1, r2))
check(time.perf_counter() - t0 < 0.05, "复用 dm 应省下一次降采样")

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

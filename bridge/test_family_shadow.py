# -*- coding: utf-8 -*-
"""降落判定点的族判据影子：只报告、不改判定、区外不算（不碰设备）。

规格 §5 要决定「要不要拿族判据替掉 0.96」，而 176 张裁片只有 6 种唯一画面、4 个正样本，
离线两个刻度只差 0.0034，分不出高下 —— 所以先在真帧上量两者的一致率。这个用例钉的是
影子本身不许有副作用：不改返回值、不在区外瞎比、每 8 次才花那 ~22ms。

跑法：python bridge/test_family_shadow.py（非零退出码 = 用例失败）
"""
import inspect
import os
import subprocess
import sys
import tempfile

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
import history_fixtures  # noqa: E402  （同目录兄弟模块，脚本目录天然在 sys.path[0]）
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
from main_adb import WoaBot  # noqa: E402

ICON = os.path.join(ROOT, "engine", "icon") + os.sep
TARGET = "landing_permitted"
fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def canvas(with_button):
    """一帧 1600x900，把某颗黄底按钮贴进底部动作区（左上角 30,772）。"""
    rng = np.random.RandomState(5)
    im = (rng.rand(900, 1600) * 60 + 30).astype(np.uint8)
    im = cv2.GaussianBlur(im, (0, 0), 6)
    im = cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)
    t = cv2.imread(ICON + with_button + ".png", cv2.IMREAD_GRAYSCALE)
    im[772:772 + t.shape[0], 30:30 + t.shape[1]] = cv2.cvtColor(t, cv2.COLOR_GRAY2BGR)
    center = (30 + t.shape[1] // 2, 772 + t.shape[0] // 2)
    return im, center


def mkbot():
    b = WoaBot(log_callback=None, config_callback=None, instance_id=1)
    b.running = True
    b.paused = False
    b.icon_path = ICON
    b.adb = None
    logs = []
    b.log = lambda m: logs.append(m)
    return b, logs


print("=== 1) 真按钮在场：影子要写一行，且结论是点（与现阈值一致）")
frame, ctr = canvas(TARGET)
b, logs = mkbot()
b._last_match_score = 0.9973
b._fam_n = 7                      # 下一次就是第 8 次 → 该评估
b._family_shadow(frame, ctr, "C")
line = [l for l in logs if "族影子" in l]
check(len(line) == 1, "第 8 次评估应写一行（实得 %d 行）" % len(line))
check("现阈值=点" in line[0] and "一致" in line[0] and "landing_permitted=1.0000" in line[0],
      "内容要对：%r" % (line[0] if line else None,))
check("兜底阈值" in line[0], "冷启动第一次必须写明用的是兜底阈值而不是族判据：%r" % (line[0],))
check(b._fam_stat["agree"] == 1 and b._fam_stat["diff"] == 0,
      "计数落账（%r）" % (b._fam_stat,))

print("=== 2) 校准够次数后切成族判据，仍然一致")
for _ in range(9):
    b._fam_n = 7
    b._family_shadow(frame, ctr, "C")
last = [l for l in logs if "族影子" in l][-1]
check("族判据" in last, "观察够 8 次后应改用族判据：%r" % last)

print("=== 3) 真帧负例：暂无航线卡片上两颗判据都该说不点")
card = cv2.imread(os.path.join(HERE, "fixtures", "no_route_card.png"))
assert card is not None, "夹具读不到"
b2, logs2 = mkbot()
b2._last_match_score = 0.8865
for _ in range(9):
    b2._fam_n = 7
    b2._family_shadow(card, (185, 815), "C")
l2 = [l for l in logs2 if "族影子" in l]
check(len(l2) == 9, "9 次评估都该写行（实得 %d）" % len(l2))
check("现阈值=不点" in l2[-1] and "一致" in l2[-1],
      "这张真帧上两者都说不点：%r" % (l2[-1],))
check(b2._fam_stat["agree"] == 9 and b2._fam_stat["diff"] == 0,
      "不许出现不一致：%r" % (b2._fam_stat,))

print("=== 4) 命中点不在底部动作区 → 跳过并计数，不许瞎比")
b3, logs3 = mkbot()
b3._fam_n = 7
b3._family_shadow(frame, (900, 400), "C")
check(not [l for l in logs3 if "族影子" in l], "区外不该写行")
check(getattr(b3, "_fam_offroi", 0) == 1,
      "区外要单独计数（实得 %r）" % getattr(b3, "_fam_offroi", 0))

print("=== 5) 限速：只有第 8/16/24… 次才评估")
b4, logs4 = mkbot()
for i in range(1, 17):
    b4._fam_n = i - 1
    b4._family_shadow(frame, ctr, "C")
check(b4._fam_n == 16, "调用计数要一路加到 16（实得 %r）" % b4._fam_n)
check(len([l for l in logs4 if "族影子" in l]) == 2,
      "16 次里只该评估 2 次（实得 %d）" % len([l for l in logs4 if "族影子" in l]))

print("=== 6) 不许改判定：_landing_match 的返回值与影子无关")
src = inspect.getsource(WoaBot._landing_match)
check("_family_shadow(screen, center, tag)" in src,
      "_landing_match 必须调影子（否则真机上永远不会评估）")
check("return score, center" in src.split("_family_shadow")[1],
      "影子要在返回之前调，且不参与算 score/center")


class FakeAdb(object):
    screenshot_method = "nemu_ipc"

    def locate_image_scored(self, path, confidence=0.8, screen_image=None):
        return 0.9973, ctr

    def template_size(self, path):
        t = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
        return (t.shape[1], t.shape[0])


b5, logs5 = mkbot()
b5.adb = FakeAdb()
b5._fam_n = 7
s1, c1 = b5._landing_match(frame, "C")
b6, _l6 = mkbot()
b6.adb = FakeAdb()
b6._family_shadow = lambda *a, **kw: None      # 把影子摘掉再跑一遍
s2, c2 = b6._landing_match(frame, "C")
check((s1, c1) == (s2, c2), "摘掉影子返回值必须一模一样（%r vs %r）" % ((s1, c1), (s2, c2)))

print("=== 7) 非图像/坏输入不许崩")
b7, _l7 = mkbot()
for bad in (None, object(), np.zeros((10, 10), np.uint8)):
    try:
        b7._fam_n = 7
        b7._family_shadow(bad, ctr, "C")
        ok = True
        err = ""
    except Exception as e:
        ok = False
        err = "%s" % e
    check(ok, "传 shape=%r 不该抛（%s）" % (getattr(bad, "shape", None), err))

print("=== 8) A/B：钉在固定基线（本改动前一版）——它一条影子都不写")
tmpd = tempfile.mkdtemp(prefix="ab_fam_")
src_old = history_fixtures.read_text("family_shadow_main_adb.py").encode("utf-8")
os.makedirs(os.path.join(tmpd, "engine"))
with open(os.path.join(tmpd, "engine", "main_adb.py"), "wb") as fh:
    fh.write(src_old)
script = os.path.join(tmpd, "run_old.py")
with open(script, "w", encoding="utf-8") as fh:
    fh.write(u"""
# -*- coding: utf-8 -*-
import os, sys
sys.path.insert(0, %r)
sys.path.insert(1, %r)
import numpy as np, cv2
from main_adb import WoaBot
rng = np.random.RandomState(5)
im = cv2.cvtColor(cv2.GaussianBlur((rng.rand(900,1600)*60+30).astype(np.uint8),(0,0),6),
                  cv2.COLOR_GRAY2BGR)
logs = []
b = WoaBot(log_callback=lambda m: logs.append(m), config_callback=None, instance_id=1)
b.icon_path = %r
print("HAS_METHOD", hasattr(b, "_family_shadow"))
print("SHADOW_LINES", len([l for l in logs if u'族影子' in l]))
""" % (os.path.join(tmpd, "engine"), os.path.join(ROOT, "engine"), ICON))
out = subprocess.check_output([sys.executable, script], cwd=ROOT,
                              env=dict(os.environ, PYTHONIOENCODING="utf-8"))
txt = out.decode("utf-8", "replace")
check("HAS_METHOD False" in txt, "旧版不该有这个方法：%s" % txt.strip().replace("\n", " ")[:120])
check("SHADOW_LINES 0" in txt, "旧版一条影子都不写：%s" % txt.strip().splitlines()[-1:])

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

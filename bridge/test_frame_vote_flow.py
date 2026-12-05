# -*- coding: utf-8 -*-
"""三帧投票接进花费/地勤读取：只许在失败路上花钱（不碰设备）。

规格 §4 的两条硬要求演成断言：
  1) 成功路径一次截图都不许多加 —— 真机上补两帧要 0.2~2s，加错地方就是把主循环顶死；
  2) 失败日志要有第三种原因「帧离群被丢弃 k/3」，重试那行要说清它用的是哪一帧。
     （原来还得靠一条截断探针回答"是不是预算的事"，探针已于 2026-11-01 退役。）

时间用假时钟（和 test_ocr_budget 一个办法）：每个外层区 0.44s 才能演出「被 0.9s 闸
掐掉」；不 patch 时就是真时钟，用来演「补帧的 0.8s 预算封顶」。

跑法：python bridge/test_frame_vote_flow.py（非零退出码 = 用例失败）
"""
import os
import subprocess
import sys
import tempfile
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
import history_fixtures  # noqa: E402  （同目录兄弟模块，脚本目录天然在 sys.path[0]）
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
import main_adb as MA  # noqa: E402
import fake_clock  # noqa: E402  假时钟要打进方法所在的每个模块
from main_adb import WoaBot  # noqa: E402

fails = []
_ft = None


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


class FakeTime(object):
    def __init__(self):
        self.t = 1000.0

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += s


def drive(fn, per=0.44):
    """在假时钟下跑 fn：每个外层区烧 per 秒，0.9s 闸才会真的掐人。"""
    global _ft
    old_per[0] = per
    _ft = FakeTime()
    try:
        with fake_clock.patched(_ft):
            return fn()
    finally:
        _ft = None


old_per = [0.44]


def clean(seed=7):
    rng = np.random.RandomState(seed)
    im = (rng.rand(900, 1600) * 60 + 30).astype(np.uint8)
    im = cv2.GaussianBlur(im, (0, 0), 6)
    return cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)


def torn(f, seed=99):
    g = f.copy()
    rng = np.random.RandomState(seed)
    g[0:450, :] = rng.randint(0, 255, (450, 1600, 3), dtype=np.uint8)
    return g


BASE = clean()
GOOD_A = clean()                        # 与 BASE 同一画面
GOOD_B = BASE.copy()
GOOD_B[600:604, 700:704] = (255, 0, 0)  # 只动 4x4，降采样后几乎看不出来
TORN = torn(BASE)


class VoteAdb(object):
    screenshot_method = "nemu_ipc"

    def __init__(self, queue, per_sec=0.0):
        self.queue = list(queue)
        self.calls = 0
        self.per_sec = per_sec

    def get_screenshot(self, *a, **kw):
        self.calls += 1
        if self.per_sec:
            time.sleep(self.per_sec)
        return self.queue.pop(0) if self.queue else BASE


class FlowOcr(object):
    """recognize_number 能按「这一帧是不是坏帧」给不同答案，用来演共识帧救场。"""

    bad_as_none = True

    def __init__(self, yields=None, bad_frames=(), per=None):
        self.calls = 0
        self.yields = yields
        self.bad = set(id(f) for f in bad_frames)
        self.screens = []
        self.per = per                      # None = 用全局假时钟的每区耗时

    def recognize_number(self, region, mode='global', screen_image=None):
        self.calls += 1
        self.screens.append(screen_image)
        if _ft is not None:
            _ft.sleep(self.per if self.per is not None else old_per[0])
        if self.bad_as_none and screen_image is not None and id(screen_image) in self.bad:
            return None
        return self.yields

    def parse_staff_count(self, text):
        return (42, 67, 25) if text else None

    def parse_cost(self, text):
        return 12 if text else None


class NoTextOcr(object):
    """这一组测的是帧投票，不是 OCR —— 把 ONNX 摘掉，免得结论跟着这台机器
    装没装模型变（装了模型时它会对合成噪声帧读出各种东西）。"""

    def available(self):
        return False

    def read(self, crop):
        return "", 0.0


def mkbot(adb, ocr, logs):
    b = WoaBot(log_callback=lambda m: logs.append(m), config_callback=None, instance_id=1)
    b.running = True
    b.paused = False
    b.adb = adb
    b.ocr = ocr
    b.textocr = NoTextOcr()
    b.sleep = lambda s: None
    return b


print("=== 1) 成功读：一次截图都不许多加")
logs = []
adb = VoteAdb([GOOD_A, GOOD_B])


def _r1():
    return adb, mkbot(adb, FlowOcr(yields='12'), logs)._read_task_cost(screen_image=BASE)


c, adb1 = (lambda r: (r[1], r[0]))(drive(_r1))
check(c == 12, "读出 12（得到 %r）" % (c,))
check(adb1.calls == 0, "成功路径补帧次数必须 0（实得 %d）" % adb1.calls)
check(not [l for l in logs if '读取花费失败' in l], "成功时不许有失败日志")

print("=== 2) 失败读：坏帧要被点名，写进同一条分型日志")
logs = []
adb = VoteAdb([GOOD_A, GOOD_B])
b = mkbot(adb, FlowOcr(yields=None), logs)


def _r2():
    return b._read_task_cost(screen_image=TORN)


c2 = drive(_r2)
line = [l for l in logs if '读取花费失败' in l]
check(len(line) == 1 and c2 is None, "读不出返回 None，只一条日志（%d 条）" % len(line))
check('闸内未跑完' in line[0] and '帧离群被丢弃 0/3' in line[0],
      "分型要同时给出闸和帧的结论：%r" % (line[0] if line else None,))
resc = [l for l in logs if '换共识帧仍读不出' in l]
check(len(resc) == 1, "本帧被判离群就必须再跑一遍共识帧（这条是该不该信投票的关键行）：%r"
      % (resc,))
check(adb.calls == 2, "失败时补 2 帧（实得 %d 次截图）" % adb.calls)
check(b.ocr.screens[-1] is GOOD_A,
      "重试必须改用共识帧，不能还抱着坏帧跑（%r）" % (b.ocr.screens[-1] is TORN,))

print("=== 3) 三帧本来就一致：不许谎报离群（否则每帧都该丢）")
logs = []
adb = VoteAdb([BASE.copy(), clean(7)])
b = mkbot(adb, FlowOcr(yields=None), logs)
drive(lambda: b._read_task_cost(screen_image=BASE))
line = [l for l in logs if '读取花费失败' in l]
check(len(line) == 1 and '帧离群被丢弃 0/3' not in line[0],
      "画面一致时不许点名调用方：%r" % (line[0] if line else None,))
check(len(line) == 1 and '无离群共识' in line[0],
      "要如实写投不出共识：%r" % (line[0] if line else None,))
check(not [l for l in logs if '换共识帧' in l],
      "帧没被判离群就不许多跑一遍阶梯（那是白加的钱）：%r"
      % ([l for l in logs if '共识' in l],))

print("=== 3b) 坏的是补来的那一帧：调用方这帧仍算可用")
logs = []
adb = VoteAdb([TORN, GOOD_A])
b = mkbot(adb, FlowOcr(yields=None), logs)
drive(lambda: b._read_task_cost(screen_image=BASE))
line = [l for l in logs if '读取花费失败' in l]
check('本帧可用' in line[0] and '第 1 帧' in line[0],
      "离群的是补帧时要写本帧可用：%r" % (line[0],))
check(b.ocr.screens[-1] is BASE, "阶梯最后一帧仍是调用方那一帧（实得 %r）" % (b.ocr.screens[-1] is BASE,))

print("=== 4) 同一帧只投一次：地勤和花费都失败时不许截两轮")
logs = []
adb = VoteAdb([GOOD_A, GOOD_B])
b = mkbot(adb, FlowOcr(yields=None), logs)


def _r4():
    return b.check_global_staff(screen_image=TORN), b._read_task_cost(screen_image=TORN)


f_staff, f_cost = drive(_r4)
check(f_staff is None and f_cost is None, "两次都读不出（%r/%r）" % (f_staff, f_cost))
check(adb.calls == 2, "第二轮要命中缓存，总共只补 2 帧（实得 %d）" % adb.calls)
check(b._vote_runs == 1, "投票只跑了一次（实得 %r）" % getattr(b, '_vote_runs', None))

print("=== 5) 取帧预算封顶：一帧下去就超预算，别再截第二次（真时钟）")
logs = []
adb = VoteAdb([GOOD_A, GOOD_B], per_sec=0.9)
b = mkbot(adb, FlowOcr(yields=None), logs)
t0 = time.time()
b._read_task_cost(screen_image=TORN)
spent = time.time() - t0
line = [l for l in logs if '读取花费失败' in l]
check(adb.calls == 1, "只补 1 帧就收手（实得 %d）" % adb.calls)
check(spent < 1.5, "整次失败读耗时 %.2fs（预算 0.8s + 最多多截一帧）" % spent)
check('帧未投成 2/3' in line[0], "取不满 3 帧要写「帧未投成」，不许假装有结论：%r" % (line[0] if line else None,))

print("=== 6) 共识帧读得出就真用它：地勤读取要因此救回来")
logs = []
adb = VoteAdb([GOOD_A, GOOD_B])
ocr = FlowOcr(yields='42/67', bad_frames=[TORN])
b = mkbot(adb, ocr, logs)
v = drive(lambda: b.check_global_staff(screen_image=TORN))
check(v == 25, "换共识帧后应读出 25（实得 %r）" % (v,))
check([l for l in logs if '换共识帧后读出' in l],
      "要写下这条读法换了帧：%r" % ([l for l in logs if '共识' in l],))
check(ocr.screens[0] is TORN and ocr.screens[-1] is GOOD_A,
      "第一遍抱坏帧、第二遍用共识帧")

print("=== 7) 不是 numpy 帧（老测试的形状）不许崩、也不许截图")
logs = []
adb = VoteAdb([GOOD_A, GOOD_B])
b = mkbot(adb, FlowOcr(yields=None), logs)
sentinel = object()
v7 = drive(lambda: b.check_global_staff(screen_image=sentinel))
line7 = [l for l in logs if '地勤读取失败' in l]
check(v7 is None and len(line7) == 1 and '无帧可比' in line7[0],
      "非图像帧要写无帧可比并照常返回 None：%r" % (line7,))
check(adb.calls == 0, "没有可比帧就一次截图都不该补（实得 %d）" % adb.calls)

print("=== 7b) 真机那一幕：共识帧读得出 → 判定要真的被救回来，不再盲做")
logs = []
adb = VoteAdb([GOOD_A, GOOD_B])
ocr = FlowOcr(yields='12', bad_frames=[TORN])       # 坏帧上读不出，干净帧第 1 区就出数
b = mkbot(adb, ocr, logs)


def _r7b():
    return b._read_task_cost(screen_image=TORN)


c7b = drive(_r7b)
check(c7b == 12, "应返回 12 而不是 None（实得 %r）" % (c7b,))
check([l for l in logs if '换共识帧后读出' in l],
      "要写下这条是被共识帧救的：%r" % ([l for l in logs if '共识' in l],))
check(b._cost_rescued == 1, "计数要落账，验收要看这个数占失败的多少（实得 %r）"
      % getattr(b, '_cost_rescued', None))
check(ocr.screens[0] is TORN and ocr.screens[-1] is GOOD_A, "第一遍坏帧、第二遍共识帧")

print("=== 7c) 重试那一遍用的是放大过的预算，不是同一道 0.9s 闸")
logs = []
adb = VoteAdb([GOOD_A, GOOD_B])
b = mkbot(adb, FlowOcr(yields=None), logs)
drive(lambda: b._read_task_cost(screen_image=TORN, retry_budget=6.0),
      per=0.44)
l2 = [l for l in logs if '仍读不出' in l]
check(len(l2) == 1 and '6/6 区' in l2[0] and '全落空' in l2[0],
      "retry_budget 够大时第二遍要跑满六个区（否则和第一遍没区别）：%r" % (l2,))
n_first = 3                                    # 0.9s / 0.44s ≈ 第 3 区被掐
n_second = 6
check(b.ocr.calls == n_first + n_second,
      "两遍的调用数 %d+%d=%d（实得 %d）" % (n_first, n_second, n_first + n_second, b.ocr.calls))

print("=== 8) A/B 对照：B 之前的最后一版（固定基线）同一场景写不出第三种原因")
tmpd = tempfile.mkdtemp(prefix='ab_old_vote_')
src = history_fixtures.read_text("frame_vote_main_adb.py").encode("utf-8")
os.makedirs(os.path.join(tmpd, "engine"))
with open(os.path.join(tmpd, "engine", "main_adb.py"), "wb") as fh:
    fh.write(src)
script = os.path.join(tmpd, "run_old.py")
with open(script, "w", encoding="utf-8") as fh:
    fh.write(u"""
# -*- coding: utf-8 -*-
import os, sys
sys.path.insert(0, %r)          # 旧版 main_adb 优先
sys.path.insert(1, %r)          # adb_controller / core 这些依赖仍从仓库拿
import numpy as np, cv2
from main_adb import WoaBot
rng = np.random.RandomState(7)
im = (rng.rand(900, 1600) * 60 + 30).astype(np.uint8)
im = cv2.cvtColor(cv2.GaussianBlur(im, (0, 0), 6), cv2.COLOR_GRAY2BGR)
class A(object):
    screenshot_method = 'nemu_ipc'
    calls = 0
    def get_screenshot(self, *a, **k):
        A.calls += 1
        g = im.copy()
        g[0:450, :] = np.random.RandomState(A.calls).randint(0, 255, (450, 1600, 3), dtype=np.uint8)
        return g
logs = []
b = WoaBot(log_callback=lambda m: logs.append(m), config_callback=None, instance_id=1)
b.running = True; b.paused = False; b.adb = A(); b.sleep = lambda s: None
class O(object):
    def __init__(self): self.calls = 0
    def recognize_number(self, region, mode='global', screen_image=None):
        self.calls += 1; return None
    def parse_staff_count(self, t): return None
    def parse_cost(self, t): return None
b.ocr = O()
b._read_task_cost(screen_image=im)
line = [l for l in logs if u'读取花费失败' in l]
sys.stdout.write(repr(line) + "\\nADDCAP=" + str(A.calls) + "\\n")
""" % (os.path.join(tmpd, "engine"), os.path.join(ROOT, "engine")))
out = subprocess.check_output([sys.executable, script], cwd=ROOT,
                              env=dict(os.environ, PYTHONIOENCODING='utf-8'))
txt = out.decode('utf-8', 'replace')
check(u'帧离群被丢弃' not in txt, "旧版不该有第三种原因：%s" % txt.strip()[:140])
check(u'ADDCAP=0' in txt, "旧版失败时一帧都不补（实得 %s）" % txt.strip().splitlines()[-1:])

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

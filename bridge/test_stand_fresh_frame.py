# -*- coding: utf-8 -*-
"""停机位读取要贴住"此刻的屏幕"：花费那一路必须重新截一帧（不碰设备）。

真机判决（00:12→00:45，28 个停机位轮次）：8 次花费读取失败，**8/8 都是
「帧离群被丢弃 0/3」**，而投票补来的两帧彼此只差 0~31 个像素、取帧只花 0.05s ——
屏幕早就停了，是我们手里那帧是旧的（从截出来到读花费之间被地勤读取消耗了 1~3 秒）。
换成共识帧后在闸后第 3/6 区读出了 8（这是当年那条截断探针的结论，探针本身已于
2026-11-01 退役 —— ONNX 优先上线后它再没触发过）。

所以这里钉的是：读花费前重新截一帧（**只多一张**，不是回到"每个回退区各截一屏"），
截图失败要退回旧帧而不是崩，并且用旧版代码做反证。

跑法：python bridge/test_stand_fresh_frame.py（非零退出码 = 用例失败）
"""
import os
import subprocess
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
import history_fixtures  # noqa: E402  （同目录兄弟模块，脚本目录天然在 sys.path[0]）
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
from main_adb import WoaBot  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


class SeqAdb(object):
    """每次截图给一个全新的对象，好比较"是不是同一帧"。"""
    screenshot_method = "nemu_ipc"

    def __init__(self, fail_at=None):
        self.n = 0
        self.frames = []
        self.fail_at = fail_at

    def get_screenshot(self, *a, **kw):
        self.n += 1
        if self.fail_at is not None and self.n == self.fail_at:
            self.frames.append(None)
            return None
        f = np.zeros((4, 4, 3), np.uint8) + self.n      # 内容无所谓，只要对象唯一
        self.frames.append(f)
        return f


def drive(fail_at=None):
    """跑一轮 handle_stand_task，把两次读取拿到的帧对象收下来。"""
    logs = []
    b = WoaBot(log_callback=lambda m: logs.append(m), config_callback=None, instance_id=1)
    b.running = True
    b.paused = False
    adb = SeqAdb(fail_at=fail_at)
    b.adb = adb
    b.sleep = lambda s: None
    b._verify_and_redirect = lambda name: True
    seen = {}

    def staff(screen_image=None):
        seen['staff'] = screen_image
        return 12

    def cost(budget=0.9, screen_image=None):
        seen['cost'] = screen_image
        return None                                  # 演"读不出"，走盲做那条出口

    b.check_global_staff = staff
    b._read_task_cost = cost
    b._perform_stand_action_sequence = lambda force_verify=False: True
    b.close_window = lambda *a, **kw: None
    r = b.handle_stand_task()
    return r, seen, adb, logs


print("=== 1) 读花费前重新截了一帧，而且只多这一张")
r, seen, adb, logs = drive()
check(r is True, "这一轮走到底返回 True（实得 %r）" % (r,))
check('staff' in seen and 'cost' in seen, "两次读取都被调到（%r）" % (sorted(seen),))
check(seen['cost'] is not seen['staff'],
      "花费读的不许是地勤读那一帧（同一对象=旧帧）")
check(seen['cost'] is adb.frames[-1], "花费读的是最后一次截图拿到的帧")
check(adb.n == 2, "一圈总共 2 张截图（旧 1 张 + 花费前 1 张），不能回到"
                  "「每个回退区各截一屏」的 12 张（实得 %d）" % adb.n)

print("=== 2) 截图失败要退回旧帧，不许崩也不许把 None 交给读取")
r2, seen2, adb2, logs2 = drive(fail_at=2)
check(r2 is True, "第二张截图拿到 None 时这一轮仍要跑完（实得 %r）" % (r2,))
check(seen2['cost'] is not None, "读花费不许空手调用（None 就等于让 OCR 自己每区截屏）")
check(seen2['cost'] is seen2['staff'], "退回用的就是圈首那一帧")

print("=== 3) A/B 反证：钉在固定基线（本改动的前一版）——两次读取拿到的是同一个对象")
tmpd = tempfile.mkdtemp(prefix='ab_stand_fresh_')
src = history_fixtures.read_text("stand_fresh_main_adb.py").encode("utf-8")
os.makedirs(os.path.join(tmpd, "engine"))
with open(os.path.join(tmpd, "engine", "main_adb.py"), "wb") as fh:
    fh.write(src)
script = os.path.join(tmpd, "run_old.py")
with open(script, "w", encoding="utf-8") as fh:
    fh.write(u"""
# -*- coding: utf-8 -*-
import os, sys
sys.path.insert(0, %r)
sys.path.insert(1, %r)
import numpy as np
from main_adb import WoaBot
class A(object):
    screenshot_method = 'nemu_ipc'
    n = 0
    frames = []
    def get_screenshot(self, *a, **k):
        A.n += 1
        f = np.zeros((4, 4, 3), np.uint8) + A.n
        A.frames.append(f)
        return f
b = WoaBot(log_callback=lambda m: None, config_callback=None, instance_id=1)
b.running = True; b.paused = False; b.adb = A(); b.sleep = lambda s: None
b._verify_and_redirect = lambda name: True
seen = {}
b.check_global_staff = lambda screen_image=None: (seen.__setitem__('staff', screen_image), 12)[1]
b._read_task_cost = lambda budget=0.9, screen_image=None: (
    seen.__setitem__('cost', screen_image), None)[1]
b._perform_stand_action_sequence = lambda force_verify=False: True
b.close_window = lambda *a, **k: None
b.handle_stand_task()
same = seen['cost'] is seen['staff']
sys.stdout.write("SAME=%%s CAPS=%%s\\n" %% (same, A.n))
""" % (os.path.join(tmpd, "engine"), os.path.join(ROOT, "engine")))
out = subprocess.check_output([sys.executable, script], cwd=ROOT,
                              env=dict(os.environ, PYTHONIOENCODING='utf-8'))
txt = out.decode('utf-8', 'replace').strip().splitlines()[-1]
check("SAME=True" in txt, "旧版两次读取共用同一帧（反证这条改动确实在改行为）：%s" % txt)
check("CAPS=1" in txt, "旧版一圈只截 1 张：%s" % txt)

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

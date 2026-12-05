# -*- coding: utf-8 -*-
"""画面稳定性判定的行为与成本（不碰设备）。

跑法：python bridge/test_stability.py（非零退出码 = 用例失败）
"""
import os
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
from core.stability import FrameStability  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def base():
    rng = np.random.RandomState(7)
    im = (rng.rand(900, 1600) * 60 + 30).astype(np.uint8)
    im = cv2.GaussianBlur(im, (0, 0), 6)
    im = cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)
    cv2.rectangle(im, (60, 776), (316, 821), (0, 200, 240), -1)
    return im


F = base()
G = F.copy()
G[300:340, 800:1000] = (255, 255, 255)          # 局部变了 = 画面在动
BRIGHT = np.clip(F.astype(np.int16) + 25, 0, 255).astype(np.uint8)  # 整体变亮

print("=== 1) 稳的帧要判稳，动的帧不许判稳")
s = FrameStability()
check(s.is_stable(F) is False, "第一帧没有基准，必须 False")
check(s.is_stable(F) is False, "第二次是第 1/2 次比较，还差一次")
check(s.is_stable(F) is True, "连续达标后必须 True")
check(s.last_similarity is not None and s.last_similarity > 0.999,
      "同帧相似度应≈1（实得 %r）" % (s.last_similarity,))

m = FrameStability()
for f in (F, F, G, F, G):
    r = m.is_stable(f)
check(r is False, "帧一直在变（F/G 交替）时永远不该判稳（末次 %r，sim=%s）"
      % (r, m.last_similarity))

print("=== 2) 计数中途断掉要重新数（need=2 = 连续 2 次比较，即 3 帧）")
p = FrameStability()
p.is_stable(F); p.is_stable(F)                  # 再一次就达标
check(p.is_stable(G) is False, "插入一张不同的帧应判不稳")
check(p.is_stable(F) is False, "断掉后必须从头数，不能直接 True")
check(p.is_stable(F) is False, "这才攒到 1/2 次比较")
check(p.is_stable(F) is True, "重新连续两次比较后才 True")

print("=== 3) 整体亮度漂移不该被当成'画面在动'")
q = FrameStability()
q.is_stable(F)
check(q.is_stable(BRIGHT) is False, "第一次比较只攒 1/2")
check(q.last_similarity >= 0.98,
      "归一化相关对整体加亮应不敏感（实得 %s）" % round(q.last_similarity, 4))

print("=== 4) 阈值传 0 = 不等待（回滚开关）")
z = FrameStability(sim_threshold=0)
check(z.is_stable(F) is True, "阈值 0 时第一帧就该放行")
check(z.calls == 0, "阈值 0 时不该做降采样与相关（calls=%d）" % z.calls)

print("=== 5) 成本：一次判定要比一次全屏匹配（25~29ms）便宜得多")
r = FrameStability()
r.is_stable(F)
t0 = time.perf_counter()
N = 200
for _ in range(N):
    r.is_stable(F)
per = (time.perf_counter() - t0) / N * 1000
check(per < 10.0, "单次判定 %.2fms（红线 10ms；全屏匹配 25~29ms）" % per)

print("=== 6) None 帧不能崩")
n = FrameStability()
n.is_stable(F)
check(n.is_stable(None) is False, "拿到 None 要 False 并重置")
check(n.is_stable(F) is False, "重置后重新数")

print("=== 7) 接进 WoaBot：_wait_stable 与 _verify_and_redirect 的连线")
sys.path.insert(0, os.path.join(ROOT, "engine"))
from main_adb import WoaBot  # noqa: E402


class SeqAdb(object):
    screenshot_method = "nemu_ipc"

    def __init__(self, frames):
        self.frames = frames
        self.i = 0

    def get_screenshot(self):
        # 循环取帧：用"钳在最后一片"的话，列表跑完画面就自己变稳了，测不出东西
        f = self.frames[self.i % len(self.frames)]
        self.i += 1
        return f

    def locate_image(self, path, confidence=0.8, screen_image=None):
        return None            # 这一条只关心"取帧走的是哪条路"，不关心匹配结果

    def double_click(self, x, y, random_offset=0):
        return None


def mkbot(frames):
    b = WoaBot(log_callback=lambda m: None, config_callback=None, instance_id=1)
    b.running = True
    b.paused = False
    b.adb = SeqAdb(frames)
    b.sleep = lambda s: time.sleep(min(s, 0.01))
    return b


# 稳的帧：第 3 帧放行（need=2 = 两次比较）
b = mkbot([F, F, F, F])
fr, stable, waited = b._wait_stable(budget=1.0)
check(stable is True and b.adb.i == 3,
      "画面不动时应在第 3 帧判稳（stable=%s 取帧=%d）" % (stable, b.adb.i))
# 一直在大变的帧：不能卡住，超预算就带最后一帧回来，并如实记"未稳"。
# 注意"动"得够大：320x180 归一化相关对局部小改动天然不敏感（改 0.5% 像素仍 ≥0.98），
# 这正是它作为"画面 settle 没有"的判据该有的样子 —— 这里要演的是整帧在换。
g = (np.random.RandomState(11).rand(900, 1600) * 255).astype(np.uint8)
g = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
b2 = mkbot([F, g, F, g, F, g])
t0 = time.time()
fr2, stable2, waited2 = b2._wait_stable(budget=0.25)
check(stable2 is False, "画面一直在动时不该谎称已稳")
check(time.time() - t0 < 1.5,
      "超预算必须走人，不能无限等（实际 %.2fs）" % (time.time() - t0))
check(fr2 is not None, "超时也要把最后一帧交出去")
check(getattr(b2, '_stab_unstable', 0) == 1 and b2._stab_calls == 1,
      "统计要落账（calls=%r unstable=%r）" % (getattr(b2, '_stab_calls', None),
                                        getattr(b2, '_stab_unstable', None)))
# 连线：_verify_and_redirect 必须走 _wait_stable，而不是自己裸调 get_screenshot
b3 = mkbot([F, F, F] * 8)
seen = []
real_wait = b3._wait_stable


def spy(budget=0.6):
    seen.append(budget)
    return real_wait(budget)


b3._wait_stable = spy
b3._verify_and_redirect('pending_approach.png')
check(len(seen) >= 1, "_verify_and_redirect 没走 _wait_stable（等于白接）")
check(seen[0] == 0.6, "预算应是 0.6s（实得 %r）" % (seen[0],))

print("=== 8) 被动记账 _note_frame：零额外截图，且给 settle_sim 供数据")
import inspect  # noqa: E402
b4 = mkbot([F, F, F, F])
seen_n = []
orig = b4._note_frame


def spy4(fr):
    seen_n.append(fr)
    return orig(fr)


b4._note_frame = spy4
for _ in range(3):
    b4._note_frame(F)
check(len(seen_n) == 3, "每帧都该记一笔（实得 %d）" % len(seen_n))
check(getattr(b4, '_last_thumb', None) is not None,
      "要留下缩略图，否则 label 行的 settle_sim 永远是 None")
check(getattr(b4, '_stab_calls', 0) >= 3, "计数在涨（实得 %r）" % getattr(b4, '_stab_calls', None))
for fn in ('handle_approach_task', 'handle_takeoff_task'):
    src = inspect.getsource(getattr(WoaBot, fn))
    check('_note_frame(screen)' in src,
          "%s 的循环必须记账 —— speed_mode 开着时 _verify_and_redirect 根本不跑" % fn)

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

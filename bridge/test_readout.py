# -*- coding: utf-8 -*-
"""T6 读取原语：crop 夹边、read_text/read_code、OCR 会话的线程锁（不碰设备）。

三段：
  1) 几何 —— 帧 + ROI 的裁剪必须自己夹边。负下标在 Python 里是从尾巴上数，
     调用方各自 `frame[y-pad:y+h+pad]` 抄一遍，抄错一次就是"读到了画面另一头"，
     而且读出来还是合法文本 —— 这种错最难查，所以钉死在这一层。
  2) 三字码判据 —— 只认正好 3 个大写字母。喂字符串测，不靠合成图。
  3) 线程锁 —— available() 是"第一次用到才加载"，两个线程同时首次调用就会各建一份
     15MB 会话。用 8 线程抢一次，数加载了几遍。
  4) p95 —— 真帧上量 read_code / read_text 的耗时（红线 150ms / 400ms）。

跑法：python bridge/test_readout.py（非零退出码 = 用例失败）
"""
import glob
import os
import sys
import threading
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
from core import paths  # noqa: E402
from core.textocr import TextOcr, CODE_RE, DEFAULT_MODEL_DIR  # noqa: E402

# 真帧在仓库外（含账号信息，绝不进 git）。不在就 SKIP 这一段，但会大声打出来。
FRAMES_DIR = os.path.join(paths.tmp_dir(), "airport_probe")
# findings §1：主界面徽章三字码，(x,y,w,h)，四边余量 ≥4px
BADGE = (155, 27, 47, 26)
# findings §6：右侧列表整列 337x849 —— read_text 的最坏面积（trim 要跑连通域）
WIDE = (1243, 31, 337, 849)

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def p95(xs):
    v = sorted(xs)
    return v[min(len(v) - 1, int(round(0.95 * (len(v) - 1))))]


print("=== 1) crop()：夹边、越界、退化输入")
F = np.zeros((900, 1600, 3), np.uint8)
F[27:53, 155:202] = (255, 255, 255)          # 假装那就是字

c = TextOcr.crop(F, BADGE, pad=6)
check(c is not None and c.shape[:2] == (38, 59),
      "正常 ROI 外扩 6px 应是 h38 x w59（实得 %r）" % (None if c is None else c.shape[:2],))
check(bool((c == 255).all(axis=2).sum(axis=1).any()), "裁出来的必须就是那块白")

# 左上角贴边：pad 会算出负数，必须夹到 0 而不是从尾巴上数
edge = TextOcr.crop(F, (2, 3, 40, 20), pad=6)
check(edge is not None and edge.shape[:2] == (29, 48),
      "贴左上角要夹边成 h29 x w48（实得 %r）—— 负下标会悄悄读到画面另一头"
      % (None if edge is None else edge.shape[:2],))
corner = TextOcr.crop(F, (1590, 890, 40, 20), pad=6)
check(corner is not None and corner.shape[:2] == (16, 16),
      "贴右下角只剩 h16 x w16（实得 %r）" % (None if corner is None else corner.shape[:2],))

for bad, why in ((None, "None 帧"), (object(), "非图像"),
                 (F.copy(), "合法帧不许判成取不到")):
    got = TextOcr.crop(F if why == "合法帧不许判成取不到" else bad, BADGE)
    if why == "合法帧不许判成取不到":
        check(got is not None, "合法帧必须裁得出来（尺寸 %r）" % (got.shape[:2],))
    else:
        check(got is None, "%s 必须给 None 而不是抛（实得 %r）" % (why, type(got)))

for roi, pad, why in (((10, 10, 0, 20), 6, "宽 0"), ((10, 10, 20, -5), 6, "高负"),
                      ((2000, 2000, 40, 20), 6, "完全在画面外"),
                      ((10, 10, 2, 2), 0, "pad=0 时小于 4px")):
    check(TextOcr.crop(F, roi, pad=pad) is None, "%s 的 ROI 要判成取不到（%r pad=%d）"
          % (why, roi, pad))
check(TextOcr.crop(F, (10, 10, 2, 2), pad=6).shape[:2] == (14, 14),
      "同一个 2x2 的 ROI，pad=6 就救回来了 —— 判据是裁完的尺寸，不是 ROI 的尺寸")

print("=== 2) read_text：模型不在也要安静，不许抛")
gone = TextOcr(model_dir=paths.workspace_path("models", "__does_not_exist__"))
check(gone.read_text(F, BADGE) == ("", 0.0), "没模型时 read_text 要返回 ('',0.0)")
check(gone.read_code(F, BADGE) is None, "没模型时 read_code 要返回 None")
check(gone.read_text(F, (1590, 890, 400, 400)) == ("", 0.0), "ROI 出界也不许抛")

print("=== 3) read_code 判据：^[A-Z]{3}$，不猜不修")


class Stub(TextOcr):
    """只测判据这一段：把 read_text 换成固定回包。"""

    def __init__(self, text):
        TextOcr.__init__(self)
        self._t = text

    def read_text(self, frame, roi, pad=6, do_trim=True):
        return self._t, 0.9


for t, want in [("ZRH", "ZRH"), ("HKG", "HKG"), ("INN", "INN"),
                (" ZRH ", "ZRH"), ("ZRH\n", "ZRH"),
                ("zrh", None), ("ZR", None), ("ZRRH", None), ("ZFIF", None),
                ("2RH", None), ("ZR8", None), ("Z_H", None), ("ZH", None),
                ("", None), ("   ", None), ("ZRH 432", None), ("432", None)]:
    got = Stub(t).read_code(F, BADGE)
    check(got == want, "read_code(%r) 应得 %r（实得 %r）" % (t, want, got))
check(CODE_RE.match("ABC") and not CODE_RE.match("ABCD"), "判据本身：3 位过、4 位不过")

print("=== 4) 首次加载只许发生一次（available 是懒加载，两个线程就是两份会话）")
if TextOcr().missing() is not None:
    print("     SKIP：模型/onnxruntime 不在（%s）—— 这一段要真会话" % TextOcr().missing())
    check(True, "缺模型不算失败")
else:
    loads = []

    class Counted(TextOcr):
        def _load_keys(self):
            time.sleep(0.10)            # 把竞态窗口撑开
            loads.append(1)
            return TextOcr._load_keys(self)

    t = Counted()
    ts = [threading.Thread(target=t.available) for _ in range(8)]
    for x in ts:
        x.start()
    for x in ts:
        x.join()
    check(len(loads) == 1, "8 个线程抢首次加载，会话只许建 1 份（实得 %d 份）" % len(loads))
    check(t.available() is True and t._sess is not None, "抢完仍要判可用")

    # 并发读不许炸、也不许互相踩出不同答案
    pill = cv2.imread(os.path.join(HERE, "fixtures", "digits_pill_4968.png"))
    outs = []
    workers = [threading.Thread(target=lambda: outs.append(t.read(pill))) for _ in range(12)]
    for x in workers:
        x.start()
    for x in workers:
        x.join()
    check(len(outs) == 12 and all(o[0] == "49/68" for o in outs),
          "12 路并发读同一张夹具要 12 次同答案（实得 %r）" % (sorted(set(o[0] for o in outs)),))

print("=== 5) 真帧 p95：read_code <150ms、read_text <400ms")
if TextOcr().missing() is not None:
    print("     SKIP：没有模型")
    check(True, "缺模型不算失败")
else:
    shots = sorted(glob.glob(os.path.join(FRAMES_DIR, "*.png")))
    full = []
    for f in shots:
        im = cv2.imread(f)
        if im is not None and im.shape[:2] == (900, 1600):
            full.append((f, im))
        if len(full) >= 20:
            break
    if len(full) < 20:
        print("     SKIP：真帧只有 %d 张（要 20 张，目录 %s）" % (len(full), FRAMES_DIR))
        check(True, "帧不够不算失败")
    else:
        t = TextOcr()
        t.available()                    # 加载不计进读取耗时
        code_ms, text_ms, codes = [], [], []
        for f, im in full:
            t0 = time.perf_counter()
            r = t.read_code(im, BADGE)
            code_ms.append((time.perf_counter() - t0) * 1000)
            codes.append(r)
            t0 = time.perf_counter()
            t.read_text(im, WIDE)
            text_ms.append((time.perf_counter() - t0) * 1000)
        got = [c for c in codes if c]
        print("     帧 %d 张  读出码 %d 个 %s" % (len(full), len(got), sorted(set(got))))
        print("     read_code  min %.0f / 中位 %.0f / p95 %.0f / max %.0f ms"
              % (min(code_ms), sorted(code_ms)[len(code_ms) // 2], p95(code_ms), max(code_ms)))
        print("     read_text  min %.0f / 中位 %.0f / p95 %.0f / max %.0f ms（宽 ROI %dx%d）"
              % (min(text_ms), sorted(text_ms)[len(text_ms) // 2], p95(text_ms), max(text_ms),
                 WIDE[2], WIDE[3]))
        check(p95(code_ms) < 150.0, "read_code p95 %.0fms（红线 150ms）" % p95(code_ms))
        check(p95(text_ms) < 400.0, "read_text p95 %.0fms（红线 400ms）" % p95(text_ms))
        # 反证：这套计时必须真的跑过推理，否则上面两条红线是空判
        warm = TextOcr()
        warm.available()
        t0 = time.perf_counter()
        warm.read_text(full[0][1], BADGE)
        one = (time.perf_counter() - t0) * 1000
        check(one > 1.0, "单次识别 %.2fms —— 低于 1ms 说明根本没跑推理，红线就是假的" % one)
        # 这批帧大多是机场列表页，只有少数几张是主界面；一张码都没有就是 ROI 漂了
        check(len(got) >= 1, "20 张里一个合法三字码都没读到 —— ROI 或判据漂了")

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

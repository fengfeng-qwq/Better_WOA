# -*- coding: utf-8 -*-
"""地勤胶囊彻底切 ONNX 短路（不碰设备）。

照 `_read_task_cost` 的写法：高置信直接返回，**不再先跑一遍阶梯**。要钉住的是没短路掉
的那些情况必须和切之前一模一样：
  · 低置信 / 读不出 → 落回阶梯（0.9s 闸 + 6 回退区）+ 共识帧重读 + 影子对账
  · conf 达标但串含糊（'68/714'）或总数超 STAFF_TOTAL_SANITY（'35/1131'）→ `_parse_staff_val`
    交回 None，因此不许直采 —— 这套口径对 ONNX 同样生效，防的就是把 646/1096 当可用人数
  · available() False → 一次 ONNX 都不读，完全走老路且不报错
  · staff_decider_mode 是 off/shadow → 短路不许生效（开关语义不能因为这次改动漂掉）
  · 反向对照：切换前那一版在同一批帧上仍然先跑阶梯

诚实预期（写在这里免得被当成提速）：这里省的不是吞吐 —— 阶梯成功只要几 ms、失败才
2.63s（历史 1812 成功/10 失败），收益是少一条代码路径 + 失败时不再白花 2.6s。

跑法：python bridge/test_staff_shortcut.py（非零退出码 = 用例失败）
"""
import ast
import os
import shutil
import sys
import textwrap
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
import history_fixtures  # noqa: E402  （同目录兄弟模块，脚本目录天然在 sys.path[0]）
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
os.environ["WOA_DATA_DIR"] = ""
FAILDIR = os.path.join(HERE, "_staff_shortcut_test_%d" % os.getpid())
os.environ["WOA_OCR_FAIL_DIR"] = FAILDIR
from main_adb import WoaBot  # noqa: E402
from core.staff_decider import choose_staff  # noqa: E402

BASELINE = "staff_shortcut_main_adb.py"

fails = []
FRAME = np.zeros((900, 1600, 3), np.uint8)
FRAME[:, :] = (40, 40, 40)


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


class FakeTx(object):
    def __init__(self, text, conf, ok=True):
        self.text, self.conf, self.ok = text, conf, ok
        self.reads = 0

    def available(self):
        return self.ok

    def read_text(self, frame, roi, pad=6, do_trim=True):
        self.reads += 1
        return self.text, self.conf

    def read(self, crop):
        self.reads += 1
        return self.text, self.conf


def make_bot(text, conf, ladder_val=99, mode="on", ok=True):
    """ladder_val 是模板阶梯交回的数；ladder_calls 记它被跑了几次。"""
    logs = []
    b = WoaBot(log_callback=lambda m: logs.append(str(m)), config_callback=None, instance_id=9)
    b.staff_decider_mode = mode
    b._ladder_calls = []
    b.textocr = FakeTx(text, conf, ok)

    def fake_ladder(screen_image):
        b._ladder_calls.append(screen_image)
        return ladder_val
    b._staff_ladder = fake_ladder
    b._frame_vote = lambda f: (None, "无投票")
    return b, logs


print("=== 1) 高置信：直过，阶梯一次都不跑")
b, logs = make_bot("45/68", 0.99)
v = b.check_global_staff(screen_image=FRAME)
check(v == 23, "可用数 = 68-45 = 23（实得 %r）" % (v,))
check(b._ladder_calls == [], "阶梯一次都没跑（实得 %d 次）" % len(b._ladder_calls))
check(b.textocr.reads == 1, "ONNX 只读一次（实得 %d）" % b.textocr.reads)
check(b._staff_direct == 1, "直过计数记账（实得 %d）" % b._staff_direct)
check(any("ONNX 高置信直过第 1 次" in l for l in logs), "第一次要出声：%s" % logs)

print("=== 2) 低置信：落回阶梯，值用模板的，影子照旧对账")
b2, logs2 = make_bot("45/68", 0.60, ladder_val=30)
v2 = b2.check_global_staff(screen_image=FRAME)
check(len(b2._ladder_calls) == 1, "阶梯跑了一次（实得 %d）" % len(b2._ladder_calls))
check(v2 == 30, "低置信不直采，用模板的 30（实得 %r）" % (v2,))
check(b2._decider_n == 1, "兜底那一路仍有对账记账（实得 %d）" % b2._decider_n)

print("=== 3) conf 达标但分母后面还跟数字（'40/7143'）= 含糊串：不许直采")
b3, _ = make_bot("40/7143", 0.99, ladder_val=33)
v3 = b3.check_global_staff(screen_image=FRAME)
check(len(b3._ladder_calls) == 1 and v3 == 33,
      "含糊串交回 None 所以走阶梯（实得 %r / 阶梯 %d 次）" % (v3, len(b3._ladder_calls)))
check(b3._staff_direct == 0, "含糊串不进直过计数（实得 %d）" % b3._staff_direct)

print("=== 4) conf 达标但总数超上限（'35/1131'）：同样不许直采")
b4, _ = make_bot("35/1131", 0.99, ladder_val=40)
v4 = b4.check_global_staff(screen_image=FRAME)
check(len(b4._ladder_calls) == 1 and v4 == 40,
      "1131 过不了 STAFF_TOTAL_SANITY=%d，落回阶梯（实得 %r）"
      % (b4.STAFF_TOTAL_SANITY, v4))

print("=== 5) 高置信帧根本不需要阶梯：即使阶梯本来会空手")
b5, _ = make_bot("45/68", 0.99, ladder_val=None)
check(b5.check_global_staff(screen_image=FRAME) == 23, "高置信帧不需要阶梯")
check(b5._ladder_calls == [], "确实没跑阶梯")

print("=== 6) 模型不在：一次 ONNX 都不读，完全老路")
b6, logs6 = make_bot("45/68", 0.99, ladder_val=31, ok=False)
v6 = b6.check_global_staff(screen_image=FRAME)
check(v6 == 31 and b6.textocr.reads == 0, "没模型照旧交回模板的 31（实得 %r）" % (v6,))
check(b6._staff_direct == 0, "没模型不许记直过")
check(not [l for l in logs6 if "Traceback" in l or "❌" in l], "也不报错：%s" % logs6)

print("=== 7) 开关在 off / shadow：短路不许生效（语义不能漂）")
for mode in ("off", "shadow"):
    bm, _ = make_bot("45/68", 0.99, ladder_val=41, mode=mode)
    vm = bm.check_global_staff(screen_image=FRAME)
    check(len(bm._ladder_calls) == 1, "%s 档仍先跑阶梯（实得 %d 次）" % (mode, len(bm._ladder_calls)))
    check(bm._staff_direct == 0, "%s 档不记直过" % mode)
    check(vm == 41, "%s 档判定值仍是模板的 41（实得 %r）" % (mode, vm))

print("=== 8) 反向对照：切换前那一版在高置信帧上仍然先跑阶梯")
old_src = history_fixtures.read_text(BASELINE)
tree = ast.parse(old_src)
seg_src = None
for cls in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
    for node in cls.body:
        if isinstance(node, ast.FunctionDef) and node.name == "check_global_staff":
            seg_src = "\n".join(old_src.splitlines()[node.lineno - 1:node.end_lineno])
assert seg_src, "%s 里没有 check_global_staff" % BASELINE
assert "_staff_onnx_read" not in seg_src, "那一版里还没有短路"
ns = {"choose_staff": choose_staff, "time": time}
exec(textwrap.dedent(seg_src), ns)
bo, _ = make_bot("45/68", 0.99, ladder_val=23)
bo.check_global_staff = ns["check_global_staff"].__get__(bo, type(bo))
vo = bo.check_global_staff(screen_image=FRAME)
check(len(bo._ladder_calls) == 1, "旧版先跑阶梯（实得 %d 次）" % len(bo._ladder_calls))
check(vo == 23, "旧版最终值同样是 23（判定等价，只是路径不同；实得 %r）" % (vo,))
check(bo.textocr.reads == 1, "旧版只在影子那里读一次（实得 %d）" % bo.textocr.reads)

shutil.rmtree(FAILDIR, ignore_errors=True)
print("failed=%d" % len(fails))
sys.exit(1 if fails else 0)

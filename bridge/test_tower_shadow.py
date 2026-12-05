# -*- coding: utf-8 -*-
"""塔台倒计时切 ONNX 判定（不碰设备）：直采、回落、漏位拦截、无模型退回老路。

2026-11-01 切判定。要钉住的语义：
  · ONNX 高置信**且串里有 h/m 标记**才直采，直采时模板阶梯一次都不许多跑
    （实测真机一轮 4 槽阶梯 8.3/9.6 s，这才是切它的理由）
  · conf 达标但串是 '35s' 这种无分钟位的形状 → 必须让阶梯交叉核并用阶梯的值。
    老代码那句「取更大值」防的就是漏位（8m35s→35s 会少算 8 分钟、续延提前），
    这条是整套切换里唯一不能松的闸。
  · 低置信 → 回落模板；阶梯也空手时才用 ONNX 补位（onnx_only 那一档）
  · available() False：完全退回老路，不读、不比对账、不报错
  · 兜那一路仍然双读留现场（🔬 + force 存精确裁片与上下文图）
  · 分桶汇总每 20 槽一条；诊断行不许出现告警符与"超"字样（会喂防卡死计数）
  · 反向对照：把切换前的 `_measure_tower_times` 从 `bridge/fixtures/history` 取出来在同一批帧上跑，
    它必须仍然跑满阶梯 —— 否则这批用例证明不了任何事。

跑法：python bridge/test_tower_shadow.py（非零退出码 = 用例失败）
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
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
os.environ["WOA_DATA_DIR"] = ""
from main_adb import WoaBot  # noqa: E402
from simple_ocr import SimpleOCR  # noqa: E402

FAILDIR = os.path.join(HERE, "_tower_shadow_test_%d" % os.getpid())
os.environ["WOA_OCR_FAIL_DIR"] = FAILDIR

# 对照基线写死成"切 ONNX 之前的最后一版"（README 那笔提交）的固定 fixture，不读 HEAD：
# HEAD 会在这次提交之后变成新版，那条反向对照用例就自己废了。
BASELINE = "delay_and_tower_main_adb.py"

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def slot_of(candidate):
    y = candidate[1]
    return 0 if y < 440 else (1 if y < 545 else (2 if y < 650 else 3))


class FakeTx(object):
    """textocr 桩：read 按槽交回预设 (文本, conf)。reads 记次数。"""

    def __init__(self, by_slot, ok=True):
        self.by_slot = by_slot
        self.ok = ok
        self.reads = 0

    def available(self):
        return self.ok

    def read(self, crop):
        self.reads += 1
        slot = (self.reads - 1) % 4
        return self.by_slot.get(slot, ("", 0.0))


def make_bot(tmpl_by_slot, onnx_by_slot, measure=None, onnx_ok=True):
    """tmpl_by_slot 决定模板阶梯交回什么；ladder_calls 记阶梯被跑了几次。"""
    logs = []
    b = WoaBot(log_callback=lambda m: logs.append(str(m)),
               config_callback=None, instance_id=9)
    b._ladder_calls = [0]
    ocr = SimpleOCR(None, os.path.join(ROOT, "engine", "icon"))

    def rec(region, mode="task", screen_image=None):
        b._ladder_calls[0] += 1
        return tmpl_by_slot.get(slot_of(region))
    ocr.recognize_number = rec
    b.ocr = ocr
    b.textocr = FakeTx(onnx_by_slot, ok=onnx_ok)
    if measure is not None:
        b._measure_tower_times = lambda screen, fast=True, deadline=None: \
            measure(b, screen, fast, deadline)
    return b, logs


# 非全黑帧：_save_ocr_fail_crop 刻意拒存全黑帧（10-17 那批就是这么污染过统计），
# 测试帧要带点亮度才能走到存图分支
SCREEN = np.zeros((900, 1600, 3), np.uint8)
SCREEN[:, :] = (40, 40, 40)
SCREEN[389:405, 202:320] = (200, 200, 200)   # 槽 0 区域画点"字"，让亮度检查过得去
HIGH = {i: ("8m35s", 0.99) for i in range(4)}

print("=== 1) 高置信且带分钟位：直采，模板阶梯一次都不跑")
b, logs = make_bot({i: "8m35s" for i in range(4)}, HIGH)
times, raw = b._measure_tower_times(SCREEN, fast=True)
check(times == [515, 515, 515, 515], "判定值 = ONNX 的 515（实得 %r）" % (times,))
check(b._ladder_calls[0] == 0, "阶梯被跳过了（实得跑了 %d 次）" % b._ladder_calls[0])
check(b._tower_src["onnx_high"] == 4 and b._tower_src["n"] == 4,
      "分桶记 onnx_high=4（%r）" % (b._tower_src,))
check(all(r == {"8m35s"} for r in raw),
      "raw_by_slot 放的是实际采用的那一路（实得 %r）" % (raw,))
check(b._tower_shadow_st["n"] == 0, "直采那一路不该再比对账（实得 %r）" % (b._tower_shadow_st,))

print("=== 2) 低置信：回落模板，用模板的值")
low = {i: ("40m49s", 0.60) for i in range(4)}
b2, _ = make_bot({i: "8m35s" for i in range(4)}, low)
times2, _ = b2._measure_tower_times(SCREEN, fast=True)
check(times2 == [515, 515, 515, 515], "低置信不许直采（实得 %r）" % (times2,))
check(b2._ladder_calls[0] > 0 and b2._tower_src["ladder_fallback"] == 4,
      "回落阶梯并记账（阶梯 %d 次，%r）" % (b2._ladder_calls[0], b2._tower_src))

print("=== 3) 漏分钟位：conf 达标但串是 '35s'，必须被拦去交叉核、用阶梯的 515")
unmarked = {i: ("35s", 0.99) for i in range(4)}
b3, _ = make_bot({i: "8m35s" for i in range(4)}, unmarked)
times3, _ = b3._measure_tower_times(SCREEN, fast=True)
check(times3 == [515, 515, 515, 515],
      "无分钟位的 35 不许采用（实得 %r）" % (times3,))
check(b3._tower_src["ladder_fallback"] == 4, "这四次都该记兜底（%r）" % (b3._tower_src,))

print("=== 4) 漏位而阶梯也空手：不猜，交回 None（老语义）")
b4, _ = make_bot({i: None for i in range(4)}, unmarked)
times4, raw4 = b4._measure_tower_times(SCREEN, fast=True)
check(times4[0] is None, "无标记 + 阶梯空手 = None，不许把 35 当成真值（实得 %r）" % (times4,))
check(b4._tower_src["onnx_only"] == 0, "无标记的串不进 onnx_only（%r）" % (b4._tower_src,))

print("=== 5) 阶梯空手 + 低置信但带分钟位：onnx_only 补位")
b5, logs5 = make_bot({i: None for i in range(4)},
                     {0: ("2h05m", 0.70), 1: ("", 0.0), 2: ("", 0.0), 3: ("", 0.0)})
times5, raw5 = b5._measure_tower_times(SCREEN, fast=True)
check(times5[0] == 7500 and raw5[0] == {"2h05m"},
      "带分钟位的低置信在阶梯空手时补位（实得 %r / %r）" % (times5[0], raw5[0]))
check(b5._tower_src["onnx_only"] == 1 and b5._tower_src["none"] == 3,
      "补位与都读不出分开记（%r）" % (b5._tower_src,))

print("=== 6) 模型不在：完全退回老路（不读、不对账、不报错，阶梯照常）")
b6, logs6 = make_bot({i: "8m35s" for i in range(4)}, HIGH, onnx_ok=False)
times6, _ = b6._measure_tower_times(SCREEN, fast=True)
check(times6 == [515, 515, 515, 515], "没模型也照样读出（实得 %r）" % (times6,))
check(b6.textocr.reads == 0, "一次 ONNX 都没读（实得 %d）" % b6.textocr.reads)
check(b6._ladder_calls[0] > 0, "阶梯照跑（%d 次）" % b6._ladder_calls[0])
check(b6._tower_shadow_st["n"] == 0, "没模型不该有对账（%r）" % (b6._tower_shadow_st,))
check(not [l for l in logs6 if "Traceback" in l or "❌" in l], "也不报错：%s" % logs6)

print("=== 7) deadline 到了就别再读 ONNX")
b7, _ = make_bot({i: "8m35s" for i in range(4)}, HIGH)
times7, _ = b7._measure_tower_times(SCREEN, fast=True, deadline=time.time() - 1)
check(b7.textocr.reads == 0, "过期后一次 ONNX 都不读（实得 %d）" % b7.textocr.reads)
check(times7 == [None, None, None, None], "过期就交回 None（实得 %r）" % (times7,))

print("=== 8) 兜底那一路仍然双读留现场：不一致 🔬 + force 存图，判定用模板")
b8, logs8 = make_bot({0: "40m59s", 1: "8m35s", 2: "8m35s", 3: "8m35s"},
                     {0: ("40m49s", 0.60), 1: ("8m35s", 0.99),
                      2: ("8m35s", 0.99), 3: ("8m35s", 0.99)})
times8, _ = b8._measure_tower_times(SCREEN, fast=True)
check(times8[0] == 2459, "兜底时判定值是模板的 2459（实得 %r）" % (times8[0],))
diff_lines = [l for l in logs8 if "不一致" in l and "塔台影子" in l]
check(len(diff_lines) == 1 and "🔬" in diff_lines[0],
      "不一致要留一条 🔬 行（实得 %r）" % (diff_lines,))
saved = [f for f in os.listdir(FAILDIR) if "_tower_" in f] if os.path.isdir(FAILDIR) else []
check(len(saved) >= 2, "存精确裁片（force），实得 %r" % (saved,))
check(any("_ctx.png" in f for f in saved), "还要存上下文图（实得 %r）" % (saved,))

print("=== 9) 分桶汇总：跨过 20 槽水位打一条，且不喂防卡死")
b9, logs9 = make_bot({i: "8m35s" for i in range(4)}, {i: ("8m35s", 0.60) for i in range(4)})
b9._tower_src["n"] = 19
b9._measure_tower_times(SCREEN, fast=True)
sum_lines = [l for l in logs9 if "📊 [塔台来源分桶]" in l]
check(len(sum_lines) == 1, "第 20 槽出汇总（实得 %r）" % (sum_lines,))
check("兜底率" in (sum_lines[0] if sum_lines else ""), "汇总要写兜底率：%r" % (sum_lines[:1],))
bad = [l for l in logs9 if ("⚠" in l or "超" in l)]
check(not bad, "出现会喂防卡死的行：%r" % (bad,))

print("=== 10) 反向对照：切换前那一版在同一批帧上仍跑满阶梯")


def old_measure(fixture):
    out = history_fixtures.read_text(fixture)
    tree = ast.parse(out)
    for cls in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
        for node in cls.body:
            if isinstance(node, ast.FunctionDef) and node.name == "_measure_tower_times":
                seg = "\n".join(out.splitlines()[node.lineno - 1:node.end_lineno])
                ns = {}
                exec(textwrap.dedent(seg), ns)
                return ns["_measure_tower_times"]
    raise AssertionError("%s 里没有 _measure_tower_times" % fixture)


# 从固定 fixture 读出的旧源码，不改工作树
old = old_measure(BASELINE)
bo, _ = make_bot({i: "8m35s" for i in range(4)}, HIGH, measure=old)
to, _ = bo._measure_tower_times(SCREEN, fast=True)
check(to == [515, 515, 515, 515], "旧版判定值同样是 515（实得 %r）" % (to,))
check(bo._ladder_calls[0] > 0,
      "旧版必须跑阶梯（%d 次）—— 否则第 1 条用例没区分度" % bo._ladder_calls[0])
check(bo.textocr.reads == 4, "旧版只在影子那里读 4 次（实得 %d）" % bo.textocr.reads)
check(bo._tower_src["n"] == 0, "旧版没有分桶记账，一次都不该记（%r）" % (bo._tower_src,))

shutil.rmtree(FAILDIR, ignore_errors=True)
print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

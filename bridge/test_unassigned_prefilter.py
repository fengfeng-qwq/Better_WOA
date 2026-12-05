# -*- coding: utf-8 -*-
"""列表未分配预筛「放行」分支诊断（不碰设备）。

背景：预筛命中(score>=阈值)会打 ⏭ 跳过日志，但放行(score<阈值仍 append)整条静默，
于是"预筛一次没命中"到底是阈值偏高还是 ROI 几何错，光看日志分不出来。
本轮给放行分支补一行 🔬 [预筛放行] 诊断（含负样本模板名/分、该行任务图标/center_y）。

钉住的语义（含反向断言，旧行为=放行什么都不打，作对照）：
  · 命中任务图标 + 负样本分 < 阈值 → 该行仍进 final，且**必产出一行 🔬 放行诊断**；
  · 负样本分 >= 阈值 → 走原跳过：final 不收该行、且**不打**放行诊断（打的是 ⏭ 跳过）；
  · 诊断用 🔬、绝不含 ⚠️/『超时』（否则喂防卡死、真打设备）；
  · 节流：15s 内多次放行只记 1 行；
  · 预筛未武装(enable_skip_unassigned=False) → 不打放行诊断（它根本不该看负样本）。

跑法：python bridge/test_unassigned_prefilter.py（非零退出码 = 用例失败）
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
os.environ["WOA_DATA_DIR"] = ""
from main_adb import WoaBot  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


# 造一张只含"一个任务图标块"的列表帧：list_roi = screen[0:900, 1312:1372]，
# 在 roi 内 (row=100, col=10) 放一个 20x20 的双色块，模板取同一块 → matchTemplate 精确命中 1.0。
def make_scene():
    screen = np.zeros((900, 1600, 3), np.uint8)
    tmpl = np.zeros((20, 20, 3), np.uint8)
    tmpl[:, :10] = 200
    tmpl[:, 10:] = 50
    screen[100:120, 1312 + 10:1312 + 30] = tmpl
    return screen, tmpl


def make_bot(neg_name, neg_score, armed=True):
    logs = []
    b = WoaBot(log_callback=lambda m: logs.append(str(m)),
               config_callback=None, instance_id=9)
    b.enable_skip_unassigned = armed
    b.task_templates = {'pending_stand.png': make_scene()[1]}
    # 桩掉负样本匹配：直接返回预设的 (模板名, 分)，绕开真实 ROI 几何
    b._match_unassigned_slot = lambda screen, cy: (neg_name, neg_score)
    return b, logs


PASS = "预筛放行"

print("=== 1) 放行（负样本 0.72 < 阈值 0.78）：进 final 且必打一行 🔬 放行诊断 ===")
screen, _ = make_scene()
b, logs = make_bot("unassigned_dash.png", 0.72)
final = b._scan_tasks_ultra_fast(screen)
check(len(final) == 1, "放行时该行仍要进 final（实得 %d）" % len(final))
d = [l for l in logs if PASS in l]
check(len(d) == 1, "放行必产出一行诊断（实得 %d）" % len(d))
check(d and "🔬" in d[0] and "⚠" not in d[0] and "超时" not in d[0],
      "诊断用 🔬、不含 ⚠️/超时（实得 %r）" % (d,))
check(d and "pending_stand.png" in d[0] and "0.72" in d[0] and "unassigned_dash" in d[0],
      "诊断要含任务图标名/负样本名/分值（实得 %r）" % (d,))
check(d and "center_y=110" in d[0], "诊断要含该行 center_y 便于认 A388（实得 %r）" % (d,))

print("=== 2) 跳过（负样本 0.90 >= 阈值）：final 不收该行、且不打放行诊断 ===")
b, logs = make_bot("unassigned_dash.png", 0.90)
final = b._scan_tasks_ultra_fast(screen)
check(len(final) == 0, "命中阈值应跳过（final 实得 %d）" % len(final))
check(not [l for l in logs if PASS in l], "跳过路径不许打放行诊断（旧对照：本就静默）")
check([l for l in logs if "跳过" in l], "跳过走的是原 ⏭ 日志")

print("=== 3) 反向：预筛未武装 → 根本不看负样本，不打放行诊断、行照常进 final ===")
b, logs = make_bot("unassigned_dash.png", 0.10, armed=False)
final = b._scan_tasks_ultra_fast(screen)
check(len(final) == 1, "未武装时该行照常进 final（实得 %d）" % len(final))
check(not [l for l in logs if PASS in l], "未武装不该有放行诊断（实得 %r）" % [l for l in logs if PASS in l])

print("=== 4) 节流：15s 内连续放行只记 1 行 ===")
b, logs = make_bot("unassigned_dash.png", 0.72)
b._scan_tasks_ultra_fast(screen)
b._scan_tasks_ultra_fast(screen)
b._scan_tasks_ultra_fast(screen)
check(len([l for l in logs if PASS in l]) == 1, "三次放行只 1 行（实得 %d）" % len([l for l in logs if PASS in l]))
# 把时间戳拨回 16s 前，再来一次应能再记
b._unassigned_pass_log_ts -= 16.0
b._scan_tasks_ultra_fast(screen)
check(len([l for l in logs if PASS in l]) == 2, "过节流窗后能再记（实得 %d）" % len([l for l in logs if PASS in l]))

print("=== 5) 负样本 None（ROI 取不到，分 0.0）：仍放行并如实记 命中None 分0.00 ===")
b, logs = make_bot(None, 0.0)
final = b._scan_tasks_ultra_fast(screen)
d = [l for l in logs if PASS in l]
check(len(final) == 1 and d and "None" in d[0] and "0.00" in d[0],
      "None/0.00 也要放行并记下来（这正是几何错的信号）（实得 %r）" % (d,))

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

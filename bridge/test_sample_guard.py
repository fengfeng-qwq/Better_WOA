# -*- coding: utf-8 -*-
r"""运行期采样开关的四条验收。

关键是别把两件事混起来：启动期那条 `_runtime_started` 守卫（老行为，一个字不许变）
和新的 `WOA_SAMPLE` 采样开关（运行中也要能留证据）。所以除了新功能，
还专门有一条回归钉住老守卫。

不碰设备。样本目录一律指到临时目录（见 core/paths.py），不落在仓库工作树里。
跑法：python bridge/test_sample_guard.py
"""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
from core import paths  # noqa: E402

import numpy as np  # noqa: E402
import core.debug as dbg  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


IMG = np.zeros((55, 273, 3), np.uint8)
IMG[:, :] = (0, 200, 255)


def fresh_env():
    """一个干净的采样沙箱 + 归零的按天预算。"""
    d = tempfile.mkdtemp(prefix="woa_sample_", dir=paths.tmp_dir())
    os.environ["WOA_SAMPLE_DIR"] = d
    dbg.runtime_sample_reset()
    return d


def cleanup(d):
    os.environ.pop("WOA_SAMPLE_DIR", None)
    shutil.rmtree(d, ignore_errors=True)


print("--- 1) 默认关")
os.environ.pop("WOA_SAMPLE", None)
d = fresh_env()
r = dbg.runtime_save_sample(IMG, "landing_match", "landing_0.930")
check(r == "disabled", "没开 WOA_SAMPLE 时返回 disabled（得到 %r）" % r)
check(os.listdir(d) == [], "关着的时候连目录都不该建：%s" % (os.listdir(d),))
cleanup(d)

print("--- 2) WOA_SAMPLE=1 时运行期能存")
os.environ["WOA_SAMPLE"] = "1"
d = fresh_env()
r = dbg.runtime_save_sample(IMG, "landing_match", "landing_0.930", event_id="e42")
check(r == "saved", "返回 saved（得到 %r）" % r)
found = []
for base, _dirs, files in os.walk(d):
    for fn in files:
        found.append(os.path.join(base, fn))
check(len(found) == 1, "落盘 1 张：%s" % found)
if found:
    p = found[0]
    check(os.sep + "landing_match" + os.sep in p, "落在 <日期>/<kind>/ 下：%s" % p)
    check("__e42" in os.path.basename(p), "文件名带 event_id：%s" % os.path.basename(p))
    check(os.path.getsize(p) > 0, "非空，%d 字节" % os.path.getsize(p))
cleanup(d)

print("--- 3) 超预算：返回 budget_full 且不写文件")
d = fresh_env()
r1 = dbg.runtime_save_sample(IMG, "landing_match", "first", max_bytes_per_day=10 ** 9)
n_after_first = sum(len(f) for _b, _d2, f in os.walk(d))
r2 = dbg.runtime_save_sample(IMG, "landing_match", "second", max_bytes_per_day=1)
n_after_second = sum(len(f) for _b, _d2, f in os.walk(d))
check(r1 == "saved", "预算内第一张能存（%r）" % r1)
check(r2 == "budget_full", "超预算返回 budget_full（%r）" % r2)
check(n_after_first == n_after_second == 1,
      "超预算时一个文件都没多写：%d -> %d" % (n_after_first, n_after_second))
cleanup(d)

print("--- 4) 回归：启动期那条旧守卫行为一字未变")
d = fresh_env()
os.environ.pop("WOA_DEBUG", None)
before = sum(len(f) for _b, _dd, f in os.walk(d))
dbg.woa_debug_save_img(IMG, "roi", "should_not_exist")
after = sum(len(f) for _b, _dd, f in os.walk(d))
check(before == after, "没开 WOA_DEBUG 时旧函数仍不存图（%d -> %d）" % (before, after))

os.environ["WOA_DEBUG"] = "1"
dbg_dir = os.path.join(d, "dbg")
dbg.get_woa_debug_dir = lambda: dbg_dir          # 别把老目录指到仓库工作树里
dbg.woa_debug_save_img(IMG, "roi", "startup_phase")
n1 = sum(len(f) for _b, _dd, f in os.walk(dbg_dir)) if os.path.isdir(dbg_dir) else 0
check(n1 == 1, "启动阶段（未置 runtime_started）旧函数照旧存 1 张：%d" % n1)
dbg.woa_debug_set_runtime_started()
dbg.woa_debug_save_img(IMG, "roi", "runtime_phase")
n2 = sum(len(f) for _b, _dd, f in os.walk(dbg_dir))
check(n2 == 1, "置位之后旧函数照旧一张都不存：%d" % n2)
check(dbg.runtime_save_sample(IMG, "landing_match", "still_works") == "saved",
      "而新的采样不受 _runtime_started 影响（这正是它存在的理由）")
cleanup(d)
dbg._runtime_started = False                      # 别把状态留给后面的用例
os.environ.pop("WOA_DEBUG", None)
os.environ.pop("WOA_SAMPLE", None)

print("failed=%d" % len(fails))
sys.exit(1 if fails else 0)

#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""D1 外提对照测试：core 里的纯函数必须与 `main_adb.py` 拆前的原方法逐值相等。

旧实现原本长在 `main_adb.py` 的 `WoaBot` 里（基线钉在 `e8c4d4a` = `bb60320^`，纯函数外提与
mixin 拆分之前的最后一版），现在从 `bridge/fixtures/history` 读取固定基线、在临时类里跑，不改工作树。

基线必须**钉死内容**：不能改成读 `HEAD` —— bb60320 把十个方法搬进 `core/` 之后，HEAD 那份
`main_adb.py` 只剩门面，`WoaBot` 里一条都取不到，CI 从 11-14 起连红三轮
（run 43559700150 / 44732424710 / 44735547522，都是 `旧实现没取全：0/10`）。
钉住之后这条对照才真的是「新 vs 拆前的旧」，也才不会下次重构又把它自己搬没了。
除等价之外还带反向断言（含糊串、越界像素、绿点），免得测试只会跟着新代码一起错。
"""
import ast
import io
import os
import sys

import history_fixtures  # noqa: E402  （同目录兄弟模块，脚本目录天然在 sys.path[0]）

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))

import numpy as np  # noqa: E402
from core import vision, tower_text, tasks  # noqa: E402
from core.staff_decider import parse_staff_val  # noqa: E402

REF_W, REF_H = 1600, 900   # 与 core.constants 的参考分辨率一致

WANT = ["_color_diff", "_pixel_mean", "_is_pixel_light", "_is_pixel_dark", "_is_point_red",
        "_scale_to_device", "_scale_to_logical", "_parse_staff_val", "_tower_time_marked",
        "_task_key"]

REF_REV = "e8c4d4a6493ff97f3bbcc8004487ae9b9f598b24"   # = bb60320^，纯函数外提之前的最后一版
REF_FILE = "pure_helpers_main_adb.py"

old_src = history_fixtures.read_text(REF_FILE)
cls = next((n for n in ast.parse(old_src).body
            if isinstance(n, ast.ClassDef) and n.name == "WoaBot"), None)
if cls is None:
    print("FAIL 参照 %s 的 %s 里没有 class WoaBot —— 参照版本选错了" % (REF_REV, REF_FILE))
    sys.exit(1)
lines = old_src.split("\n")
body = []
for m in cls.body:
    if isinstance(m, ast.FunctionDef) and m.name in WANT:
        st = min([d.lineno for d in m.decorator_list] or [m.lineno])
        body.append("\n".join(lines[st - 1:m.end_lineno]))
missing = [w for w in WANT if not any(l.startswith(("def " + w, "@staticmethod")) and w in l
                                      for l in body)]
if len(body) != len(WANT):
    print("FAIL 旧实现没取全：%d/%d（参照 %s:%s，缺 %s）"
          % (len(body), len(WANT), REF_REV, REF_FILE, missing))
    sys.exit(1)

ns = {"np": np, "REF_WIDTH": REF_W, "REF_HEIGHT": REF_H}
exec(compile("class Old:\n" + "\n\n".join(body) + "\n", "<%s main_adb>" % REF_REV, "exec"), ns)


def old_bot(raw=(1280, 720)):
    o = ns["Old"]()
    o.COLOR_LIGHT = (214, 220, 226)
    o.COLOR_DARK = (38, 44, 52)
    o.TOWER_RED_BGR = (60, 60, 220)
    o.TOWER_GREEN_BGR = (90, 200, 90)
    o.TOWER_OFF_COLOR = (120, 120, 120)
    o.STAFF_TOTAL_SANITY = 700
    o._get_raw_resolution = lambda: raw
    return o


fails = []
checks = [0]


def eq(label, a, b):
    checks[0] += 1
    if a != b:
        fails.append("%s：新 %r != 旧 %r" % (label, a, b))


bot = old_bot()

# ── color_diff / within_tolerance ──
pairs = [((0, 0, 0), (255, 255, 255)), ((60, 60, 220), (60, 60, 220)),
         ((12, 200, 33), (250, 4, 91)), ((120, 120, 120), (119, 121, 120))]
for a, b in pairs:
    eq("color_diff(%r,%r)" % (a, b), vision.color_diff(a, b), bot._color_diff(a, b))
eq("within 容差边界 79/80", [vision.within_tolerance((0, 0, 0), (80, 0, 0), 80),
                             vision.within_tolerance((0, 0, 0), (79, 0, 0), 80)],
   [bot._color_diff((0, 0, 0), (80, 0, 0)) < 80, bot._color_diff((0, 0, 0), (79, 0, 0)) < 80])
eq("within 空值反向", vision.within_tolerance(None, (1, 2, 3), 80), False)

# ── pixel_mean：真图 + 越界 + 边缘 ──
scr = np.zeros((900, 1600, 3), np.uint8)
scr[:, :] = (10, 20, 30)
scr[400:410, 400:410] = (200, 100, 50)
for (x, y, r) in [(405, 405, 2), (800, 800, 2), (0, 0, 2), (1599, 899, 3), (5, 5, 0)]:
    eq("pixel_mean(%d,%d,r%d)" % (x, y, r), vision.pixel_mean(scr, x, y, r),
       bot._pixel_mean(scr, x, y, r))
eq("pixel_mean 越界反向", vision.pixel_mean(scr, -1, 5), None)
eq("pixel_mean 空数组反向", vision.pixel_mean(np.zeros((0, 0, 3), np.uint8), 0, 0), None)

# ── 亮/暗像素判据 ──
light_scr = np.zeros((100, 100, 3), np.uint8)
light_scr[:, :] = tuple(int(c) for c in bot.COLOR_LIGHT)
dark_scr = np.zeros((100, 100, 3), np.uint8)
dark_scr[:, :] = tuple(int(c) for c in bot.COLOR_DARK)
for s, tag in [(light_scr, "亮面"), (dark_scr, "暗面")]:
    eq("is_pixel_light %s" % tag, vision.within_tolerance(vision.pixel_mean(s, 50, 50),
                                                          bot.COLOR_LIGHT, 80),
       bot._is_pixel_light(s, 50, 50))
    eq("is_pixel_dark %s" % tag, vision.within_tolerance(vision.pixel_mean(s, 50, 50),
                                                         bot.COLOR_DARK, 80),
       bot._is_pixel_dark(s, 50, 50))
eq("亮面不该判成暗", bot._is_pixel_dark(light_scr, 50, 50), False)

# ── point_is_red：红/绿/灰三态 ──
for bgr in [(60, 60, 220), (90, 200, 90), (120, 120, 120), (55, 65, 215), (255, 0, 0)]:
    eq("point_is_red%r" % (bgr,),
       vision.point_is_red(bgr, bot.TOWER_RED_BGR, bot.TOWER_GREEN_BGR, bot.TOWER_OFF_COLOR),
       bot._is_point_red(*bgr))
eq("纯绿点反向", vision.point_is_red((90, 200, 90), bot.TOWER_RED_BGR,
                                     bot.TOWER_GREEN_BGR, bot.TOWER_OFF_COLOR), False)

# ── scale_to_* ──
for (rw, rh) in [(1280, 720), (1600, 900), (1920, 1080), (900, 1600)]:
    b2 = old_bot((rw, rh))
    for (x, y) in [(0, 0), (320, 387), (1599, 899), (800, 450)]:
        eq("scale_to_device(%d,%d)@%dx%d" % (x, y, rw, rh),
           vision.scale_to_device(x, y, rw, rh, REF_W, REF_H), b2._scale_to_device(x, y))
        eq("scale_to_logical(%d,%d)" % (x, y), vision.scale_to_logical(x, y),
           b2._scale_to_logical(x, y))

# ── tower_time_marked ──
for t in ["8m35s", "35s", "1h20m", "0h00m30s", "", None, "H5M", "剩余 12 秒"]:
    eq("tower_time_marked %r" % (t,), tower_text.tower_time_marked(t),
       ns["Old"]._tower_time_marked(t))
eq("漏位串反向", tower_text.tower_time_marked("35s"), False)

# ── task_key ──
for tk in [{"name": "approach", "center": (100, 200)}, {"center": (0, 0)},
           {"name": ""}, {}, {"name": "stand", "center": [7, 9]}]:
    eq("task_key %r" % (tk,), tasks.task_key(tk), bot._task_key(tk))

# ── parse_staff_val：含 2026-10 那批实测串 ──
for s in ["40/71", "52/75", "52175", "68/714", "49/103", "¥41/71", "-‘61/71", "7/70",
          "0/0", "/71", "71/", "1234/56", "40/71 4", "", None, "abc", "73/75"]:
    eq("parse_staff_val %r" % (s,), parse_staff_val(s), bot._parse_staff_val(s))
eq("含糊分母反向", parse_staff_val("68/714"), None)
eq("超上限反向（700）", parse_staff_val("40/714"), None)
eq("上限传进来就跟着走", parse_staff_val("40/714", limit=800), 674)
eq("分子大于分母反向", parse_staff_val("80/71"), None)

print("D1 纯函数对照：新 vs %s 的旧实现，共 %d 条断言" % (REF_REV, checks[0]))
if fails:
    for f in fails[:20]:
        print("  FAIL", f)
    print("失败 %d 条" % len(fails))
    sys.exit(1)
print("全部通过")

# -*- coding: utf-8 -*-
r"""右侧筛选栏的"该点却没点"：判据偏向、静默跳过、单像素展开判据。

三条真机推得出来的毛病（分差数据来自 2026-11-01 的 NGO 帧）：
1. `_detect_filter_button_state` 原来偏向 ON：on>=off 算选中，off 只高 0.06 以内也算选中。
   右栏收起/被遮挡时两张模板都只有 0.2~0.4 → 四个按钮全报 ON → mode 判定"不满足" →
   引擎照固定坐标连点 8 轮点在空处。真机正常帧的分差是 0.60~0.77，所以加两道闸
   （最高分下限、分差下限）只会拦"确实读不出"的情况。
2. 判成"无法判断"时原来直接 continue 跳过，最后 all_ok 仍为 True → 一句日志都不留。
3. 展开与否只看 (1537,37) 那一个像素，被图标笔画/徽标盖住就既不是深色也不是亮色，
   旧代码把这种帧当成"已展开"继续读按钮。改成 5x5 均值 + 三态（open/closed/unknown）。

用真模板贴合成帧来测（不碰设备、不提交真机截图）。
跑法：.venv/Scripts/python.exe bridge/test_filter_rail.py
"""
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
import engine_source as ES  # noqa: E402  源码闸的引擎代码读取器

from main_adb import WoaBot  # noqa: E402

fails = []
BG = (52, 38, 24)
WHITE = (255, 255, 255)


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


bot = WoaBot(log_callback=lambda m: logs.append(m), config_callback=None, instance_id=9)
logs = []
TPL = {b['key']: (bot.icon_path + b['tpl_on'], bot.icon_path + b['tpl_off'])
       for b in bot.FILTER_BUTTONS}
for k, (a, b) in TPL.items():
    for p in (a, b):
        assert os.path.exists(p), "模板不在：%s" % p


def paste(s, path, cx, cy):
    t = cv2.imread(path)
    th, tw = t.shape[:2]
    s[cy - th // 2:cy - th // 2 + th, cx - tw // 2:cx - tw // 2 + tw] = t


def rail(states, menu='open'):
    """造一帧右栏：states 决定四个按钮贴 on 还是 off 模板。"""
    s = np.zeros((900, 1600, 3), np.uint8)
    s[:, :] = BG
    mx, my = bot.FILTER_MENU_BTN
    color = {'open': bot.COLOR_DARK, 'closed': bot.COLOR_LIGHT}.get(menu, WHITE)
    s[my - 5:my + 6, mx - 5:mx + 6] = color
    for btn in bot.FILTER_BUTTONS:
        if states.get(btn['key']) is None:
            continue                       # 什么都不贴 = 栏子上那一格是空的
        on, off = TPL[btn['key']]
        paste(s, on if states[btn['key']] else off, *btn['click'])
    return s


class FakeAdb:
    def __init__(self, frames):
        self.frames = frames
        self.i = 0
        self.clicks = []

    def get_screenshot(self, force_method=None):
        f = self.frames[min(self.i, len(self.frames) - 1)]
        self.i += 1
        return f

    def click(self, x, y, random_offset=5):
        self.clicks.append((int(x), int(y)))

    def swipe(self, *a, **k):
        pass


def run_apply(frames, expected):
    b = _boot(frames)
    b._apply_filter_state(expected)
    return b.adb.clicks, logs


def _boot(frames):
    """造一个只带假设备的 bot：截图按 frames 逐张发，点击记在 adb.clicks。"""
    global logs
    logs = []
    b = WoaBot(log_callback=lambda m: logs.append(m), config_callback=None, instance_id=9)
    b.sleep = lambda s: None
    b.adb = FakeAdb(frames)
    return b


def _tpl_menu_state(frame):
    return bot._filter_menu_state(frame)


MODE1 = {'arrival': False, 'ground': False, 'departure': False, 'pending': True}
MODE2 = {'arrival': False, 'ground': True, 'departure': False, 'pending': True}

print("--- 1) 正常帧：状态要读得出来，分差足够")
f1 = rail(MODE1)
st = bot._detect_filter_state(f1)
check(st == MODE1, "mode1 帧读成 %s" % st)
check(bot._filter_state_matches(st, MODE1) is True, "mode1 自洽")
check(bot._filter_menu_state(f1) == 'open', "菜单点判成 open")
check(bot._filter_menu_state(rail(MODE1, 'closed')) == 'closed', "亮色判成 closed")

print("--- 2) 单像素被白笔画盖住时，5x5 均值要仍然认得出展开")
g = rail(MODE1)
mx, my = bot.FILTER_MENU_BTN
g[my, mx] = WHITE                      # 中心一个白点：旧判据读不出（既非深也非亮）
check(bot._is_pixel_dark(g, mx, my) is True, "中心被白点盖住仍判 dark")
check(bot._filter_menu_state(g) == 'open', "三态仍是 open")
h = rail(MODE1, 'unknown')
check(bot._filter_menu_state(h) == 'unknown', "整块白色 -> unknown（旧代码会当成已展开）")

print("--- 3) 空栏（收起/被盖住）：四个按钮必须一律读不出，不许报 ON")
blank = rail({k: None for k in MODE1})
bst = bot._detect_filter_state(blank)
check(all(v is None for v in bst.values()), "全 None（实得 %s）" % bst)
check(bot._filter_state_matches(bst, MODE1) is False, "读不出时不许说「已满足」")

print("--- 4) 该点就点：mode1 -> mode2 只点一次「机场内」")
clicks, lg = run_apply([rail(MODE1), rail(MODE2)], MODE2)
check(clicks == [(1534, 191)], "只点 ground 那一格（实得 %s）" % (clicks,))
check(not any("读不出" in m for m in lg), "正常路径不该有告警：%s" % lg)

print("--- 5) 读不出时：不盲点，且要留一行带分数的日志")
clicks, lg = run_apply([blank], MODE1)
check(clicks == [], "一个按钮都不许点（实得 %s）" % (clicks,))
hit = [m for m in lg if "读不出选中状态" in m]
check(len(hit) == 1, "恰好一条说明：%s" % lg)
check("on=" in (hit[0] if hit else ""), "日志带 on/off 分数：%r" % (hit[:1],))

print("--- 6) 按钮读不出、图标也读不出「展开没有」：最多点两下菜单试，然后收手报原因")
blank_unknown = rail({k: None for k in MODE1}, 'unknown')
clicks, lg = run_apply([blank_unknown], MODE1)
check(set(clicks) == {(1537, 37)}, "只点菜单点（实得 %s）" % (clicks,))
check(len(clicks) == 2, "点两下就收手（实得 %d）" % len(clicks))
check(any("读不出右侧栏是否展开" in m for m in lg), "要报出为什么不动：%s" % lg)

print("--- 7) 已经是目标状态：一次都不点、也不报错")
clicks, lg = run_apply([rail(MODE1)], MODE1)
check(clicks == [], "已满足 -> 不点（实得 %s）" % (clicks,))
check(lg == [], "也不该有日志：%s" % lg)

print("--- 8) 顺序倒过来：右上角被盖住误判成「收起」，但四个按钮读得出且已符合目标")
# 这一帧就是真机上"图标那个点被徽标/动画盖住"的样子。旧顺序每轮先看图标 →
# 判成 closed → 照着 (1537,37) 连点 8 下，那一下正好把展开着的右栏关掉。
occluded = rail(MODE1, 'closed')
check(_tpl_menu_state(occluded) == 'closed', "先确认这帧的图标确实被判成 closed（不然反向对照没意义）")
clicks, lg = run_apply([occluded], MODE1)
check(clicks == [], "按钮读得出就不许去点图标（实得 %s）" % (clicks,))
check(lg == [], "也不该有日志：%s" % lg)

print("--- 9) _ensure_filter_menu_open 同样按钮优先：读得出就直接用这帧、不点图标")
b = _boot([occluded])
got = b._ensure_filter_menu_open(occluded)
check(b.adb.clicks == [], "一下都不点（实得 %s）" % (b.adb.clicks,))
check(got is occluded, "复用调用方给的那帧（省一次截图）")

print("--- 10) 真收起了（按钮读不出 + 图标亮）：仍然要点开，别把图标逻辑废掉")
collapsed = rail({k: None for k in MODE1}, 'closed')
b = _boot([collapsed, rail(MODE1)])
got = b._ensure_filter_menu_open()
check(b.adb.clicks == [(1537, 37)], "点了图标那一下（实得 %s）" % (b.adb.clicks,))
check(got is not None and b._filter_buttons_read(got)[1] == [], "返回的帧要读得出四个按钮")

print("--- 11) 暂停后继续：界面线程只置旗标，一次设备调用都不许有")
b = _boot([rail(MODE1)])
b.running, b.paused = True, True
b._filter_recheck_pending = False
b.resume()
check(b.paused is False, "resume() 照常解除暂停")
check(b._filter_recheck_pending is True, "要挂上补查旗标")
check(b.adb.clicks == [], "界面线程不碰设备（实得 %s）" % (b.adb.clicks,))

print("--- 12) 旗标要在主循环里消费，且排在弹窗保护之后")
# 方法搬进 mixin 后，"从上一个 def 切到下一个 def"就没意义了：按方法名取原文。
seg = ES.method_source("_check_paused")
check("_filter_recheck_pending = True" in seg, "走出暂停也要挂旗标（自动恢复那两条归这里）")
loop = ES.method_source("_do_main_loop")
before, after = loop.split("_handle_server_error_popup", 1)
check("_filter_recheck_pending" not in before, "反向断言：不能排在弹窗保护之前")
check("_filter_recheck_pending" in after, "主循环里要消费旗标")
check("force_initial_filter_check=True" in after.split("_filter_recheck_pending", 1)[1],
      "消费旗标那一句要带 force 绕开 8s 节流")
check("self.log(\"🔬 [筛选] 刚从暂停回来" in after.split("_filter_recheck_pending", 1)[1],
      "补查要留一行标记，否则状态本来就对时界面看不出来它跑过（认 self.log 那句，不认注释）")
boot_call = loop.split("while self.running:", 1)[0]
check("_periodic_15s_check(force_initial_filter_check=True)" in boot_call,
      "刚启动那一趟本来就有 force 检查（这条防它被删）")

print("--- 13) 只有一格被盖住（其余读得出）：能读的照纠正，但仍然不去点图标")
covered = rail({'arrival': False, 'ground': None, 'departure': False, 'pending': True}, 'closed')
fixed = rail({'arrival': False, 'ground': None, 'departure': False, 'pending': False}, 'closed')
target = {'arrival': False, 'ground': True, 'departure': False, 'pending': False}
check(bot._filter_rail_visible(covered) is True, "读得出 3 个就该判「栏子在画面上」")
clicks, lg = run_apply([covered, fixed], target)
check(clicks == [(1537, 479)], "点的是能读出的 pending 那一格（实得 %s）" % (clicks,))
check((1537, 37) not in clicks, "图标判成 closed 也不许去点它")
hit = [m for m in lg if "读不出选中状态" in m]
check(len(hit) == 1 and "ground" in hit[0], "只报一次被盖住的那格：%s" % lg)
b = _boot([covered])
got = b._ensure_filter_menu_open(covered)
check(b.adb.clicks == [], "补查同一帧也是可见就返回，不点图标（实得 %s）" % (b.adb.clicks,))
check(got is covered, "复用调用方那帧")

print("failed=%d" % len(fails))
sys.exit(1 if fails else 0)

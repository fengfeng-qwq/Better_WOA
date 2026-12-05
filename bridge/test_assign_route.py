# -*- coding: utf-8 -*-
"""「指派航线」按钮要能被认出来，而且不许和「落地许可」互相认错。

这条兜底挂在 _verify_and_redirect 的状态批匹配里：命中 assign_route.png 就说明这架
航班没有航线（状态栏「暂无航线」，机位却可能已经有了），得玩家手动指派，脚本要
关窗走人而不是反复当任务试。

fixture 全部用仓库自带的模板合成（engine/icon/*.png 贴进空白帧）—— 真机截图带账号
ID / 金币 / 水印，绝不进 git；如果本机还留着那张手动截图，就顺手再跑一遍真帧。

跑法：python bridge/test_assign_route.py（非零退出码 = 用例失败）
"""
import io
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
from main_adb import WoaBot  # noqa: E402

ICON = os.path.join(ROOT, "engine", "icon")
# 脱敏夹具：从用户那张 1600x900 真帧原地涂块（机场名+等级 / 顶部资源条 /
# 卡片抬头里的航班号·机型·航司名 / 左下水印），几何不动。
# 涂前涂后的匹配分数一致：assign_route@底部ROI = 1.0000。
NO_ROUTE = os.path.join(HERE, "fixtures", "no_route_card.png")
# 模板在卡片左下槽位里的原点，与真机一致
SLOT_X, SLOT_Y = 56, 776

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def load(name):
    img = cv2.imread(os.path.join(ICON, name))
    if img is None:
        raise AssertionError("模板缺失: %s" % name)
    return img


def frame_with(name, at=(SLOT_X, SLOT_Y)):
    """空白 1600x900 帧，把某个模板贴到左下槽位上。"""
    f = np.zeros((900, 1600, 3), np.uint8)
    t = load(name)
    y, x = at[1], at[0]
    f[y:y + t.shape[0], x:x + t.shape[1]] = t
    return f


class RealMatchAdb(object):
    """真 cv2 匹配，假截图：只替掉设备，不替掉判定。"""

    screenshot_method = "nemu_ipc"

    def __init__(self, frame):
        self.frame = frame
        self.clicks = []

    def get_screenshot(self):
        return self.frame

    def get_screenshot_cached(self, max_age_ms=40):
        return self.frame

    def locate_image(self, path, confidence=0.8, screen_image=None):
        img = screen_image if screen_image is not None else self.frame
        tpl = cv2.imread(path)
        if tpl is None or img is None:
            return None
        if img.shape[0] < tpl.shape[0] or img.shape[1] < tpl.shape[1]:
            return None
        r = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(r)
        if mx < confidence:
            return None
        return (loc[0] + tpl.shape[1] // 2, loc[1] + tpl.shape[0] // 2,
                (loc[0], loc[1], tpl.shape[1], tpl.shape[0]))


    def click(self, x, y, random_offset=0):
        self.clicks.append((int(x), int(y)))

    def template_size(self, path):
        t = cv2.imread(path)
        return (t.shape[1], t.shape[0]) if t is not None else (0, 0)


def drive(frame):
    logs = []
    bot = WoaBot(log_callback=lambda m: logs.append(str(m)),
                 config_callback=None, instance_id=1)
    bot.running = True
    bot.paused = False
    bot.adb = RealMatchAdb(frame)
    bot.sleep = lambda s: None
    closed = []
    bot.close_window = lambda *a, **k: closed.append(1)
    r = bot._verify_and_redirect('pending_approach.png')
    return r, logs, closed


def drive_takeoff(frame, speed_mode=True):
    """走真正会点错的那条路：handle_takeoff_task 的阶段1（confidence=0.8）。

    speed_mode 默认开 —— 这是真机 config.json 里的值，也正是 _verify_and_redirect
    里那道兜底被跳过的原因，所以这条测试必须绕开 verify、直接盯点击。
    """
    logs = []
    bot = WoaBot(log_callback=lambda m: logs.append(str(m)),
                 config_callback=None, instance_id=1)
    bot.running = True
    bot.paused = False
    bot.enable_speed_mode = speed_mode
    bot.adb = RealMatchAdb(frame)
    bot.sleep = lambda s: None
    bot._check_running = lambda: None
    closed = []
    bot.close_window = lambda *a, **k: closed.append(1)
    r = bot.handle_takeoff_task()
    return r, logs, bot.adb.clicks, closed


print("=== 1) 阈值与模板本体")
conf = WoaBot(log_callback=lambda m: None, config_callback=None,
              instance_id=1).ASSIGN_ROUTE_CONF
check(conf >= 0.95, "ASSIGN_ROUTE_CONF 要高于串扰地板 0.9354（实得 %s）" % conf)
route = load('assign_route.png')
check(route.shape == (45, 260, 3), "模板尺寸 45x260（实得 %s）" % (route.shape,))

print("=== 2) 画面里有「指派航线」→ 必须跳过并关窗")
r, logs, closed = drive(frame_with('assign_route.png'))
hit = [l for l in logs if '暂无航线' in l]
check(r is False, "返回值要 False（让调度换下一架），实得 %r" % r)
check(len(hit) == 1, "要说一句跳过（实得 %r）" % (hit,))
check(len(closed) >= 1, "要关窗，别把卡片留着")

print("=== 3) 正对照：画面里是「落地许可」→ 不许误判成暂无航线")
r2, logs2, _c2 = drive(frame_with('landing_permitted.png', at=(30, 773)))
bad = [l for l in logs2 if '暂无航线' in l]
check(not bad, "落地许可不许触发这条兜底（实得 %r）" % (bad,))

print("=== 4) 反对照：空画面也不许触发")
r3, logs3, _c3 = drive(np.zeros((900, 1600, 3), np.uint8))
check(not [l for l in logs3 if '暂无航线' in l], "空白帧不许报暂无航线")

print("=== 5) 仓库里的脱敏真帧夹具（no_route_card.png）")
assert os.path.exists(NO_ROUTE), "夹具缺失：%s" % NO_ROUTE
real = cv2.imread(NO_ROUTE)
check(real.shape[:2] == (900, 1600), "夹具要是 1600x900 整帧（实得 %s）" % (real.shape,))
r5, logs5, _c5 = drive(real)
check(len([l for l in logs5 if '暂无航线' in l]) == 1,
      "真帧要认出「指派航线」（实得 %r）" % ([l for l in logs5 if '跳过' in l],))
check(r5 is False, "真帧返回 False（实得 %r）" % r5)

print("=== 6) speed_mode 开着也挡得住（真机 config.json 里它就是 true）")
r6, logs6, clicks6, closed6 = drive_takeoff(real)
hit6 = [l for l in logs6 if '暂无航线' in l]
check(len(hit6) == 1, "离场路径要说一句跳过（实得 %r）" % (hit6,))
check(not clicks6, "一次点击都不许发生（实得 %r）" % (clicks6,))
check(r6 is False and closed6, "返回 False 并关窗（实得 %r / %d 次）" % (r6, len(closed6)))

print("=== 7) 正对照：真是 push_back 时必须照点")
f7 = np.zeros((900, 1600, 3), np.uint8)
pb = load('push_back.png')
y, x = 815 - pb.shape[0] // 2, 185 - pb.shape[1] // 2
f7[y:y + pb.shape[0], x:x + pb.shape[1]] = pb
r7, logs7, clicks7, _c7 = drive_takeoff(f7)
check(len(clicks7) >= 1, "push_back 要能点（实得 %r，日志 %r）" % (clicks7, logs7[-2:]))
check(not [l for l in logs7 if '暂无航线' in l], "真按钮不许被兜底拦掉")

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

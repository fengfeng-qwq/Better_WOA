# -*- coding: utf-8 -*-
r"""回归：感叹号(待处理)筛选定位 + 3.9 进场「指定机位」死循环修复（不碰设备、不依赖 OCR 模型文件）。

真机死循环现场（2027-01-01 ZRH 17:32:47 起）：
1. 右侧栏可上下滑动，感叹号按钮（`pending`，点亮后筛「待处理」）停在非写死 y 位置，
   旧代码只在 `btn['click']` ±36px 内找模板 → 读成 None → 「读不出不盲点」永远不点亮；
2. 点开「指定机位」横条后，`main_interface.png`（左上角三横线菜单）依然 1.000 分，
   旧 B3 据此判「窗口已关闭，判定为塔台接管」并 `return True` 清冷却 → 下一轮又点同一架。

跑法：.venv/Scripts/python.exe bridge/test_approach_filter_loop.py
"""
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))

import mixins.takeoff_taxi as tt_mod  # noqa: E402
from main_adb import WoaBot  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def paste(s, path, cx, cy):
    t = cv2.imread(path)
    th, tw = t.shape[:2]
    s[cy - th // 2:cy - th // 2 + th, cx - tw // 2:cx - tw // 2 + tw] = t


_bot_tpl = WoaBot(log_callback=lambda m: None, config_callback=None, instance_id=3)


def make_rail_frame(arrival=(False, 121), ground=(False, 195), departure=(False, 265),
                    pending=(False, 482), menu_open=True):
    """合成右栏窄带：四个筛选钮可独立放到任意 y（模拟右栏滑动后位置）。"""
    s = np.full((900, 1600, 3), (52, 38, 24), np.uint8)
    cv2.circle(s, (1537, 37), 22, _bot_tpl.COLOR_DARK if menu_open else _bot_tpl.COLOR_LIGHT, -1)
    for key, item in (('arrival', arrival), ('ground', ground),
                      ('departure', departure), ('pending', pending)):
        if item is None:
            continue
        state, cy = item
        btn = next(b for b in _bot_tpl.FILTER_BUTTONS if b['key'] == key)
        paste(s, _bot_tpl.icon_path + (btn['tpl_on'] if state else btn['tpl_off']), 1536, cy)
    return s


class RailAdb:
    def __init__(self, frames):
        self.frames = list(frames)
        self.clicks = []
        self.swipes = []

    def get_screenshot(self, force_method=None):
        f = self.frames[0]
        if len(self.frames) > 1:
            self.frames.pop(0)
        return f

    def click(self, x, y, random_offset=0):
        self.clicks.append((int(x), int(y)))

    def swipe(self, x1, y1, x2, y2, duration_ms=1000):
        self.swipes.append((int(x1), int(y1), int(x2), int(y2)))


def make_bot(frames):
    logs = []
    b = WoaBot(log_callback=lambda m: logs.append(str(m)), config_callback=None, instance_id=3)
    b.log = lambda m: logs.append(str(m))
    b.sleep = lambda s: None
    b.adb = RailAdb(frames)
    return b, logs


MODE1 = {'arrival': False, 'ground': False, 'departure': False, 'pending': True}

print("=== 1) 右栏上滑后感叹号停在 y=427（非写死 479）：读状态 + 点在真实坐标 ===")
f_wrong = make_rail_frame(arrival=(True, 70), ground=(False, 140),
                          departure=(False, 209), pending=(False, 427))
# 模拟两轮点击后的状态迁移：第一轮 wrong -> 点第一个 wrong 后画面（保持逐帧喂给）
f_mid = make_rail_frame(arrival=(False, 70), ground=(False, 140),
                        departure=(False, 209), pending=(False, 427))
f_after_p = make_rail_frame(arrival=(False, 70), ground=(False, 140),
                            departure=(False, 209), pending=(True, 427))
# _apply_filter_state 每轮 get_screenshot 一次：第1轮f_wrong点wrong[0](arrival y=70)，
# 第2轮f_mid点pending(y=427)，第3轮f_after_p已满足
b, logs = make_bot([f_wrong, f_mid, f_after_p])
b._apply_filter_state(MODE1, max_rounds=6)
check((1536, 427) in b.adb.clicks, "点击落在感叹号真实位置 (1536,427)（实得 %r）" % (b.adb.clicks,))
check(any(abs(c[0] - 1536) < 5 and abs(c[1] - 70) < 5 for c in b.adb.clicks),
      "滑动后的 arrival 也点它真实位置 y≈70（实得 %r）" % (b.adb.clicks,))
# 反向对照：所有点击都不落在写死的 pending 旧坐标 (1537,479) 或 arrival 旧坐标 (1534,119)
check(not any(abs(c[1] - 479) <= 2 or abs(c[1] - 119) <= 2 for c in b.adb.clicks),
      "没有点在旧的写死坐标 (1537,479)/(1534,119)（实得 %r）" % (b.adb.clicks,))

print("=== 2) 感叹号被滑出屏幕底部：先下拉右栏回弹，再点亮，不许直接放弃 ===")
f_hidden = make_rail_frame(arrival=(False, 40), ground=(False, 60),
                           departure=(False, 129), pending=None)
b2, logs2 = make_bot([f_hidden, f_wrong, f_mid, f_after_p])
b2._apply_filter_state(MODE1, max_rounds=8)
check(len(b2.adb.swipes) == 1, "触发了一次下拉右栏恢复（实得 %r）" % (b2.adb.swipes,))
check((1536, 427) in b2.adb.clicks, "回弹后成功点亮感叹号（实得 %r）" % (b2.adb.clicks,))

print("=== 3) 感叹号已点亮且已在模式1：不点也不刷警告 ===")
f_mode1 = make_rail_frame(pending=(True, 427))
b3, logs3 = make_bot([f_mode1])
b3._apply_filter_state(MODE1)
check(b3.adb.clicks == [] and b3.adb.swipes == [], "无动作（clicks=%r swipes=%r）" % (b3.adb.clicks, b3.adb.swipes))


def run_approach_with_states(state_seq, time_obj=None, guard_ms=None):
    """驱动真 handle_approach_task，每帧对应 state_seq 里的一项。"""
    b, logs = make_bot([np.zeros((900, 1600, 3), np.uint8)])
    b.running, b.paused = True, False
    b._verify_and_redirect = lambda name, **kw: True
    b._resolve_landing_label = lambda: None
    b._note_frame = lambda scr: None
    b._arm_landing_label = lambda *a, **k: None
    b._family_shadow = lambda *a, **k: None
    b._stat_approach, b._stat_session_approach = 0, 0
    closed_windows = []
    b.close_window = lambda: closed_windows.append(1)
    b._note_approach_blocked = lambda: None

    idx = [-1]
    frame_states = {}

    class ApproachAdb:
        screenshot_method = 'nemu_ipc'

        def __init__(self):
            self.clicks = []

        def get_screenshot(self):
            idx[0] += 1
            st = state_seq[min(idx[0], len(state_seq) - 1)]
            fn = idx[0] + 1
            frame_states[fn] = st
            b._cur_fn = fn
            return np.zeros((900, 1600, 3), np.uint8)

        def locate_image(self, path, confidence=0.8, screen_image=None):
            return None

        def locate_image_scored(self, path, confidence=0.8, screen_image=None):
            landed = frame_states.get(getattr(b, '_cur_fn', 0), {}).get('landed', False)
            return (0.997 if landed else 0.42), (183, 817)

        def template_size(self, path):
            return (273, 55)

        def click(self, x, y, random_offset=0):
            self.clicks.append((int(x), int(y)))
            # 模拟真机点击后按钮区像素变化（防连点逻辑要验「按钮区换过画面」）：
            # 让下一次 get_screenshot 返回的按钮区与前一张不同。
            self._seq = getattr(self, '_seq', 0) + 1



    b.adb = ApproachAdb()
    _orig_get = b.adb.get_screenshot
    def _wrapped_get():
        out = _orig_get().copy()
        v = getattr(b.adb, '_seq', 0)
        out[795:842, 60:315:4] = (v * 37) % 250
        return out
    b.adb.get_screenshot = _wrapped_get
    b._cur_fn = 0
    b._action_btn_text = lambda scr: (frame_states[b._cur_fn].get('btn', ''), 0.995)
    b._stand_panel_open = lambda scr: frame_states[b._cur_fn].get('panel', False)
    b._detail_card_open = lambda scr: not frame_states[b._cur_fn].get('closed', False)
    picked = []
    b._pick_vacant_stand = lambda scr: (picked.append(1), True)[1]

    if guard_ms is not None:
        b.confirm_guard_ms = guard_ms
    old_time = tt_mod.time
    if time_obj is not None:
        tt_mod.time = time_obj
    try:
        r = b.handle_approach_task()
    finally:
        tt_mod.time = old_time
    return r, b.adb.clicks, picked, closed_windows, logs, b._stat_approach


print("=== 4) 3.9 指定机位全流程：指定机位→横条→点空闲卡→确认→落地许可 ===")
seq = [
    {'btn': '指定机位', 'panel': False},
    {'btn': '指定机位', 'panel': True},
    {'btn': '确认', 'panel': True},
    {'btn': '落地许可', 'panel': False, 'landed': True},
]
r, clicks, picked, closed_w, logs, stat = run_approach_with_states(seq)
btn_clicks = [c for c in clicks if abs(c[0] - 183) <= 12 and abs(c[1] - 817) <= 12]
check(len(btn_clicks) == 3 and r is True and stat == 1,
      "动作按钮共点 3 次（指定机位、确认、降落）且成功，实得 %d 次 r=%s stat=%s" % (len(btn_clicks), r, stat))
check(len(picked) == 1, "在横条里点了 1 次空闲机位（实得 %d）" % len(picked))
check(not any('判定为塔台接管' in m or '窗口已关闭' in m for m in logs),
      "全程不再用三横线误报窗口关闭（%r）" % (logs,))

print("=== 5) 横条开着但始终变不出落地许可：超时返回 False（不假报成功进死循环） ===")
class TickTime:
    def __init__(self):
        self.t = 1000.0

    def time(self):
        self.t += 0.4
        return self.t

    def sleep(self, s):
        self.t += s


seq_stuck = [{'btn': '指定机位', 'panel': True} for _ in range(60)]
r_s, clicks_s, picked_s, cw_s, logs_s, stat_s = run_approach_with_states(seq_stuck, TickTime())
check(r_s is False and any('进场超时' in m for m in logs_s) and stat_s == 0 and len(cw_s) >= 1,
      "卡死场景必须超时返回 False 并关窗（r=%s, closed=%d, stat=%s）" % (r_s, len(cw_s), stat_s))

print("=== 6) 暗金「指定机位」常态像素不被亮度门槛拦住（OCR 命中就点） ===")
# seq[0] 的 btn_text 是「指定机位」，即使 screen 全黑（模拟暗金按钮）也必须点 (183,817)
seq_only_open = [{'btn': '指定机位', 'panel': False}, {'btn': '落地许可', 'panel': False, 'landed': True}]
r_o, clicks_o, _, _, _, _ = run_approach_with_states(seq_only_open)
check(r_o is True and any(abs(c[0] - 183) <= 12 and abs(c[1] - 817) <= 12 for c in clicks_o),
      "OCR 读到指定机位即点击打开横条（实得 clicks=%r）" % (clicks_o,))

print("=== 7) 分好机位后按钮为「等待跑道净空」：立即收尾返回 True，不死等超时、不点降落 ===")
seq_queue = [
    {'btn': '确认', 'panel': False},
    {'btn': '等待跑道净空', 'panel': False},   # 点完确认机位排入跑道队列
]
r_q, clicks_q, _, cw_q, logs_q, stat_q = run_approach_with_states(seq_queue)
check(r_q is True and stat_q == 0 and any('排队降落' in m for m in logs_q) and len(cw_q) == 1,
      "等待跑道净空应立刻关窗转下一任务（r=%s stat=%s cw=%d 日志=%r）" % (r_q, stat_q, len(cw_q), logs_q))
check(not any('点击降落' in m for m in logs_q), "排队态不许谎报点击降落")


print("=== 8) 确认按钮连点受 confirm_guard_ms 约束：按钮文字没来得及切时不会立刻连点 ===")
# 按钮文字始终是「确认」、且每次 sleep 只推进 0.02s：间隔设 300ms 时，
# 在 0.3s 内只能点一次确认；间隔设 50ms 时则会点得更多次（对比证明参数生效）。
class SlowBtnClock:
    def __init__(self):
        self.t = 1000.0
        self.step = 0.02
    def time(self):
        return self.t
    def sleep(self, s):
        self.t += max(s, self.step)

seq_confirm_loop = [{'btn': '确认', 'panel': True}] * 400
# 直接数 (183,817) 附近落在循环内的点击次数：用固定时间窗口而非 deadline 截断
class FixedWindowClock:
    def __init__(self):
        self.t = 1000.0
    def time(self):
        return self.t
    def sleep(self, s):
        self.t += s

# 用独立 wrapper：把 handle_approach_task 包成最多点 N 次就退出的窗口
def count_confirm_clicks_in_window(guard_ms):
    b, _ = make_bot([np.zeros((900, 1600, 3), np.uint8)])
    b.running, b.paused = True, False
    b.confirm_guard_ms = guard_ms
    b._verify_and_redirect = lambda name, **kw: True
    b._resolve_landing_label = lambda: None
    b._note_frame = lambda scr: None
    b._action_btn_text = lambda scr: ('确认', 0.995)
    b._stand_panel_open = lambda scr: True
    b._detail_card_open = lambda scr: True
    b._family_shadow = lambda *a, **k: None
    clk = FixedWindowClock()
    class FakeClkTime:
        @staticmethod
        def time(): return clk.time()
        @staticmethod
        def sleep(s): clk.sleep(s)
    class A:
        screenshot_method = 'nemu_ipc'
        def __init__(self): self.n = 0
        def get_screenshot(self):
            out = np.zeros((900, 1600, 3), np.uint8)
            # 模拟按钮画面轻微变化（光标闪动）让 sig 变
            clk.t += 0.02; out[816:824, 118:122] = int(clk.t * 1000) % 255
            return out
        def locate_image_scored(self, *a, **k): return (0.4, (183, 817))
        def locate_image(self, *a, **k): return None
        def template_size(self, *a): return (273, 55)
        def click(self, x, y, random_offset=0):
            self.n += 1
            self.times = getattr(self, 'times', []) + [clk.t]
            # 模拟窗口：累计动作超过 1.0s 就抛 StopSignal 结束测试（不算超时路径）
            if clk.t > 1002.5:
                from simple_ocr import StopSignal
                raise StopSignal()
    b.adb = A()
    b.sleep = lambda s: clk.sleep(s)
    old_t = tt_mod.time
    tt_mod.time = FakeClkTime
    try:
        b.handle_approach_task()
    except Exception:
        pass
    finally:
        tt_mod.time = old_t
    return getattr(b.adb, 'times', [])

t50 = count_confirm_clicks_in_window(50)
t300 = count_confirm_clicks_in_window(300)
gaps50 = [b - a for a, b in zip(t50, t50[1:])]
gaps300 = [b - a for a, b in zip(t300, t300[1:])]
min50 = min(gaps50) if gaps50 else 99
min300 = min(gaps300) if gaps300 else 99
check(min50 < 0.1 and min300 >= 0.28, "相邻两次确认点击间隔随参数变化：50ms 档最小间隔=%.3fs，300ms 档最小间隔=%.3fs" % (min50, min300))

print("failed=%d" % len(fails))
sys.exit(1 if fails else 0)

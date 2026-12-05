# -*- coding: utf-8 -*-
"""领奖两步要串起来：点掉「领取奖励」后立刻找那张确认页。

两张夹具是 1280x720 真帧（引擎按 1600x900 归一化后匹配），**已原地涂块脱敏**：
机场名+等级+温度、顶部资源条（金币/绿钞/券）、卡片抬头（航班号·机型·航司名）、
实际收益、左下水印「WoA 3.7.0 | 账号名」、弹窗里的货币与经验值数字。
涂的是纯色块、几何不动，涂前涂后被测分数一致：
  图1 左下面板那张「领取奖励」  get_award_1  底部区 0.9727 / 中央区 0.2929
  图2 确认页「领取奖励并…」    get_award_4  中央区 0.9345 / 底部区 0.3157
原先阶段0 只扫中央区，而阶段1 又以"奖励键已在上方扫过"为由跳过奖励键 ——
于是图1 那张谁都不点，只能等 anti_stuck 的紧急全屏搜索兜底。

这里用真图 + 真 cv2 匹配驱动 handle_takeoff_task，FakeAdb 在点掉第一张后把画面
切成第二张（模拟游戏翻页），断言同一次调用里第二张就被点掉了。
跑法：python bridge/test_reward_flow.py（非零退出码 = 用例失败）
"""
import os
import sys
import time

import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
from main_adb import WoaBot  # noqa: E402

SHOTS = {
    1: os.path.join(HERE, "fixtures", "reward_step1_panel.png"),
    2: os.path.join(HERE, "fixtures", "reward_step2_confirm.png"),
}
ICON = os.path.join(ROOT, "engine", "icon")
_tpl_cache = {}


def _tpl(path):
    t = _tpl_cache.get(path)
    if t is None:
        t = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
        assert t is not None, "模板读不到：%s" % path
        _tpl_cache[path] = t
    return t


def _frame(which):
    img = cv2.imread(SHOTS[which])
    assert img is not None, "截图读不到：%s" % SHOTS[which]
    # 引擎把任意截图归一化到逻辑分辨率 1600x900 后再匹配，这里照做
    return cv2.resize(img, (1600, 900), interpolation=cv2.INTER_AREA)


class FakeAdb(object):
    """真 cv2 匹配 + 一次翻页：点掉第一张就把画面换成第二张。"""
    screenshot_method = "adb"

    def __init__(self):
        self.frame = _frame(1)
        self.clicks = []
        self.click_times = []

    def get_screenshot(self):
        return self.frame

    def get_screenshot_cached(self, max_age_ms=40):
        return self.frame

    def locate_image(self, template_path, confidence=0.8, screen_image=None):
        screen = screen_image if screen_image is not None else self.frame
        gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
        tpl = _tpl(template_path)
        if gray.shape[0] < tpl.shape[0] or gray.shape[1] < tpl.shape[1]:
            return None
        res = cv2.matchTemplate(gray, tpl, cv2.TM_CCOEFF_NORMED)
        _, mx, _, ml = cv2.minMaxLoc(res)
        if mx < confidence:
            return None
        h, w = tpl.shape[:2]
        return (ml[0] + w // 2, ml[1] + h // 2, (ml[0], ml[1], w, h))

    def click(self, x, y, random_offset=0):
        self.clicks.append((int(x), int(y)))
        self.click_times.append(time.time())
        # 第一张在左下面板（y>750）；点它 = 进入确认页
        if y > 750 and self.frame is not None and self.frame.shape[1] == 1600:
            if len(self.clicks) == 1:
                self.frame = _frame(2)


def make_bot():
    b = WoaBot(log_callback=lambda m: None, config_callback=None, instance_id=1)
    b.running = True
    b.paused = False
    b.adb = FakeAdb()
    b.sleep = lambda s: None          # 不等真延时，只关心点没点到
    b._verify_and_redirect = lambda name: True
    b.close_window = lambda *a, **kw: None
    return b


def in_region(x, y, roi):
    rx, ry, rw, rh = roi
    return rx <= x <= rx + rw and ry <= y <= ry + rh


def case_two_pages_chained():
    """正例：图1 点一次 → 同一次调用里图2 也被点掉。"""
    b = make_bot()
    adb = b.adb
    r = b.handle_takeoff_task()
    assert len(adb.clicks) >= 2, "只点了 %d 下，第二张没被关联上：%s" % (len(adb.clicks), adb.clicks)
    step1_ok = in_region(*adb.clicks[0], b.REGION_BOTTOM_ROI)
    step2_ok = in_region(*adb.clicks[1], b.REGION_REWARD_RECOVERY)
    gap = adb.click_times[1] - adb.click_times[0]
    return (r is True and step1_ok and step2_ok and gap < 3.0,
            {"返回": r, "第一下(底部区)": adb.clicks[0], "第二下(中央确认页)": adb.clicks[1],
             "两下间隔秒": round(gap, 2), "第一下在底部ROI": step1_ok,
             "第二下在中央区ROI": step2_ok})


def case_old_single_roi_misses_it():
    """A/B 反例：把阶段0 退回"只扫中央区"，图1 那张就彻底没人点。

    做法是不改源码、只把第二个 ROI 换成和中央区同一个矩形 —— 于是"两处都扫"
    退化成"一处扫两遍"，正是修之前的行为。
    """
    b = make_bot()
    adb = b.adb
    b.REGION_BOTTOM_ROI = b.REGION_REWARD_RECOVERY
    t0 = time.time()
    r = b.handle_takeoff_task()
    return (len(adb.clicks) == 0 and r is False,
            {"返回": r, "点击次数": len(adb.clicks), "耗时秒": round(time.time() - t0, 1),
             "说明": "扫描超时后 close_window 走人，领奖按钮一次都没被点"})


def case_confirm_page_still_handled_directly():
    """直接停在图2（确认页）时，也必须能点掉它（不依赖先见过图1）。"""
    b = make_bot()
    adb = b.adb
    adb.frame = _frame(2)
    r = b.handle_takeoff_task()
    hit = bool(adb.clicks) and in_region(*adb.clicks[0], b.REGION_REWARD_RECOVERY)
    return (hit and r is not None,
            {"返回": r, "第一下": adb.clicks[0] if adb.clicks else None,
             "落在中央区ROI": hit})


def main():
    checks = [("图1→图2 两步串起来（第二下<3s）", case_two_pages_chained),
              ("退回只扫中央区时图1 无人点（A/B）", case_old_single_roi_misses_it),
              ("直接停在确认页也能点掉", case_confirm_page_still_handled_directly)]
    bad = 0
    for name, fn in checks:
        try:
            ok, info = fn()
        except AssertionError as e:
            ok, info = False, {"异常": str(e)}
        print("%-34s %s  %s" % (name, "PASS" if ok else "FAIL", info))
        bad += 0 if ok else 1
    print("failed=%d" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

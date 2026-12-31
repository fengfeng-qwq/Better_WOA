# -*- coding: utf-8 -*-
"""WoaBot 的 tower_state（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

import time


class BotTowerStateMixin:
    def _tower_check_points(self):
        """当前界面布局下的塔台四点检测坐标（WoA 3.9.0 起 dock 左移 38px）。"""
        if getattr(self, 'TOWER_LAYOUT', 'new') == 'legacy':
            return self.TOWER_CHECK_POINTS_LEGACY
        return self.TOWER_CHECK_POINTS

    def _is_tower_off(self, screen):
        """四个检测点全部为灰色才表示塔台关闭"""
        tb, tg, tr = self.TOWER_OFF_COLOR
        for (x, y) in self._tower_check_points():
            try:
                b, g, r = screen[y, x]
                if self._color_diff((b, g, r), (tb, tg, tr)) > 70:
                    return False
            except Exception:
                return False
        return True

    def _is_tower_all_open_by_pixels(self, screen):
        """像素兜底：判断塔台四个控制器是否全部开启（非灰色即开启）。"""
        if screen is None:
            return False
        tb, tg, tr = self.TOWER_OFF_COLOR
        for (x, y) in self._tower_check_points():
            try:
                b, g, r = screen[y, x]
                if self._color_diff((b, g, r), (tb, tg, tr)) <= 70:
                    return False
            except Exception:
                return False
        return True

    def _is_tower_slot_active_by_pixels(self, screen, slot_index):
        """像素检测单个塔台控制器是否激活（slot_index: 0-3 对应控制器1-4）。
        非灰色即为激活。"""
        if screen is None:
            return False
        tb, tg, tr = self.TOWER_OFF_COLOR
        x, y = self._tower_check_points()[slot_index]
        try:
            b, g, r = screen[y, x]
            return self._color_diff((b, g, r), (tb, tg, tr)) > 70
        except Exception:
            return False

    def _is_tower_icon_visible(self, screen=None):
        """检测塔台图标是否可见（ROI 内匹配 tower.png）。给帧就不另截。

        新版界面（WoA 3.9.0）塔台图标在 dock 第一格（TOWER_ICON_ROI），旧版在它右移
        38px 处（TOWER_ICON_ROI_LEGACY）。先试新版，不中再试旧版；命中哪个就把
        TOWER_LAYOUT 记住，后续 _is_tower_off / _open_tower_menu 都用同一套坐标。"""
        if screen is None:
            pos = self.safe_locate('tower.png', confidence=0.8, region=self.TOWER_ICON_ROI)
            if pos is not None:
                self.TOWER_LAYOUT = 'new'
                return True
            legacy = getattr(self, 'TOWER_ICON_ROI_LEGACY', None)
            if legacy is not None and self.safe_locate('tower.png', confidence=0.8, region=legacy):
                self.TOWER_LAYOUT = 'legacy'
                return True
            return False
        pos = self._locate_on_screen('tower.png', screen, confidence=0.8,
                                     region=self.TOWER_ICON_ROI)
        if pos is not None:
            self.TOWER_LAYOUT = 'new'
            return True
        legacy = getattr(self, 'TOWER_ICON_ROI_LEGACY', None)
        if legacy is not None and self._locate_on_screen('tower.png', screen, confidence=0.8,
                                                         region=legacy) is not None:
            self.TOWER_LAYOUT = 'legacy'
            return True
        return False

    def _match_tower_1(self, screen):
        """在左侧标题 ROI 内匹配 tower_1.png，用于判断塔台菜单是否已打开。
        阈值与主循环的 _quick_detect_state 保持一致，避免两处判定互相打架。"""
        if screen is None:
            return False
        import cv2
        roi = screen[271:327, 32:90]
        tpl_path = self.icon_path + 'tower_1.png'
        tpl = self.adb._template_cache.get(tpl_path)
        if tpl is None:
            tpl = self.adb._read_image_safe(tpl_path)
            if tpl is not None:
                self.adb._cache_template(tpl_path, tpl)
        if tpl is None or roi.size == 0:
            return False
        result = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, _ = cv2.minMaxLoc(result)
        return max_val >= 0.78

    def _tower_menu_shown(self, timeout, poll=0.15, budget_start=None, budget_sec=None):
        """在 timeout 内反复重新截图，等待塔台菜单出现。

        菜单是带动画的界面切换，点击后只截一帧很容易落在动画中途而误判为没打开。"""
        end = time.time() + timeout
        while True:
            if self._match_tower_1(self.adb.get_screenshot()):
                return True
            now = time.time()
            if now >= end:
                return False
            if budget_start is not None and budget_sec is not None \
                    and now - budget_start >= budget_sec - 0.2:
                return False
            self.sleep(poll)

    def _open_tower_menu(self, fast=False, budget_start=None, budget_sec=None):
        """点击塔台图标打开塔台菜单，并校验 tower_1.png 是否出现，返回 True/False。

        先确认菜单没有打开：塔台图标是开关式的，菜单已开时再点一次会把它关掉，
        这正是上一轮误判失败 → 关窗 → 下一轮点击的自锁来源。

        点击坐标随界面版本走：新版 (537,820)、旧版 (577,822)，由 TOWER_LAYOUT
        （_is_tower_icon_visible 探测）决定。"""
        max_attempts = 1 if fast else 2
        verify_wait = 0.7 if fast else 1.2
        retry_wait = 0.12 if fast else 0.5
        if getattr(self, 'TOWER_LAYOUT', 'new') == 'legacy':
            click_pos = self.TOWER_BTN_POS_LEGACY
        else:
            click_pos = self.TOWER_BTN_POS
        for attempt in range(max_attempts):
            if budget_start is not None and budget_sec is not None \
                    and (time.time() - budget_start) >= budget_sec - 0.2:
                break
            if self._tower_menu_shown(0.0, budget_start=budget_start, budget_sec=budget_sec):
                return True
            self.adb.click(click_pos[0], click_pos[1])
            if self._tower_menu_shown(verify_wait, budget_start=budget_start,
                                      budget_sec=budget_sec):
                return True
            if attempt < max_attempts - 1:
                self.log(f"🗼 [塔台] 菜单未打开，{attempt+1}/{max_attempts} 次重试...")
                self.sleep(retry_wait)
        self.log(f"🗼 [塔台] ⚠️ 菜单打开失败，{max_attempts} 次尝试均未检测到 tower_1.png")
        return False

    def _close_tower_menu(self, fast=False):
        """关闭塔台菜单"""
        timeout = 0.45 if fast else 1.4
        click_wait = 0.08 if fast else 0.25
        self.log("🗼 [塔台] 关闭塔台菜单...")
        if not self.wait_and_click('back.png', timeout=timeout, click_wait=click_wait, random_offset=2):
            self.log("🗼 [塔台] 未找到返回按钮，使用 close_window 关闭")
            self.close_window()

    def _handle_tower_found_closed(self, menu_open):
        """发现塔台处于关闭状态后的分流。

        开了自动续延 → 塔台关闭不是终态：立刻走一次续延流程，由它点「全部激活」把塔台开起来。
        不起飞模式除外——该模式刻意只开 4 号控制器，全开会改变用户设定的行为。
        没开自动续延 → 标记关闭并长退避，避免主循环每圈重入初始化。
        """
        self._tower_detection_state = "off"
        if menu_open:
            self._close_tower_menu()
        if self.enable_no_takeoff_mode:
            self.log("⚠️ [塔台] 不起飞模式已开启，不自动全开塔台（该模式建议只开 4 号控制器），请手动设置")
            self._tower_disabled = True
            self._tower_delay_deadline = time.time() + self.TOWER_OFF_RETRY_SEC
            return
        if self.enable_auto_delay:
            self._tower_disabled = False
            self._tower_delay_deadline = time.time()   # 下一循环立即尝试全部激活
            self.log("🗼 [塔台] 自动续延已开启，马上尝试「全部激活」打开塔台")
            return
        self._tower_disabled = True
        self._tower_delay_deadline = time.time() + self.TOWER_OFF_RETRY_SEC
        note = "" if self._tower_check_should_run() else "（生命周期模块已关闭，期间不会自动复查）"
        self.log("🗼 [塔台] 自动续延未开启，%.0f 分钟后再确认塔台状态%s"
                 % (self.TOWER_OFF_RETRY_SEC / 60.0, note))

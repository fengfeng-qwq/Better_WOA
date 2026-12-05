# -*- coding: utf-8 -*-
"""WoaBot 的 tower_schedule（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

import time


class BotTowerScheduleMixin:
    def _init_tower_countdown(self):
        """启动时读取塔台倒计时，判断哪些控制器活跃，设置定时器。
        先通过 tower.png 可见性 + 像素灰度判断塔台是否关闭，避免不必要的菜单操作。"""
        self._tower_detection_state = "unknown"
        self.log("🗼 [塔台] 启动初始化：检测塔台图标...")
        # 第一步：检测 ROI 内是否有 tower.png
        icon_visible = self._is_tower_icon_visible()
        if not icon_visible:
            # 图标不可见，可能被窗口遮挡，先关窗再检测
            self.log("🗼 [塔台] 塔台图标不可见，尝试关闭窗口后重新检测...")
            self.close_window()
            self.sleep(0.5)
            icon_visible = self._is_tower_icon_visible()
        if not icon_visible:
            # 关窗后仍不可见，无法确认塔台状态：留一个正的退避时间，否则主循环会每圈重入这里
            self._tower_delay_deadline = time.time() + self.TOWER_ICON_RETRY_SEC
            self.log("🗼 [塔台] 关窗后塔台图标仍不可见，无法确认塔台状态，%.0fs 后重试"
                     % self.TOWER_ICON_RETRY_SEC)
            return
        # 第二步：图标可见，用像素检测判断塔台是否全灰（关闭）
        screen = self.adb.get_screenshot()
        if screen is not None and self._is_tower_off(screen):
            self._tower_active_slots = [False, False, False, False]
            self.log("🗼 [塔台] 塔台图标全灰，判定塔台已关闭")
            self._handle_tower_found_closed(menu_open=False)
            return
        if not self._is_main_interface_ready(retries=2, interval=0.15):
            self._tower_delay_deadline = time.time() + 12.0
            self.log("🗼 [塔台] 当前非主界面，初始化延后 12s 再检测")
            return
        # 第三步：塔台非灰色，打开菜单读取时间
        self.log("🗼 [塔台] 塔台图标可见且非灰色，打开菜单读取控制器状态...")
        if not self._open_tower_menu():
            # 必须留下退避时间，否则 deadline 仍为 0，主循环会每圈重入初始化
            self._tower_delay_deadline = time.time() + self.TOWER_ICON_RETRY_SEC
            self.log("🗼 [塔台] ⚠️ 菜单打开失败，跳过初始化，%.0fs 后重试"
                     % self.TOWER_ICON_RETRY_SEC)
            self._close_tower_menu()
            return
        read_start = time.time()
        # 必须用 fast：非 fast 每行要 12 次 OCR（约 6s），四行读满要 24s，
        # 任何小于它的预算都会让后面的行被"饿死"成 None（曾误报只识别到 1/2 号）
        times = self._read_tower_times(open_menu=False, fast=True,
                                       budget_start=read_start,
                                       budget_sec=self.TOWER_READ_MAX_SEC)
        # 判断活跃状态
        active = [t is not None and t > 0 for t in times]
        active_count = sum(active)
        self.log(f"🗼 [塔台] OCR 结果: {times}，活跃数: {active_count}/4")
        if active_count == 0:
            if time.time() - read_start >= self.TOWER_READ_MAX_SEC:
                # 是被预算截断的，不能据此判定塔台关闭
                self._tower_delay_deadline = time.time() + self.TOWER_ICON_RETRY_SEC
                self.log("🗼 [塔台] 初始化读取超时，%.0fs 后重试" % self.TOWER_ICON_RETRY_SEC)
                self._close_tower_menu()
                return
            self._tower_active_slots = [False, False, False, False]
            self.log("🗼 [塔台] 四个控制器均未开启，塔台已关闭")
            self._handle_tower_found_closed(menu_open=True)
            # 旧逻辑会把 OCR 全空也送进关闭分流；界面只把四行明确为零当关闭。
            if any(t is None for t in times):
                self._tower_detection_state = "unknown"
            return
        self._tower_active_slots = active
        self._tower_disabled = False
        self._tower_detection_state = "on"
        self._tower_was_active = True
        slots_str = ",".join([str(i+1) for i, a in enumerate(active) if a])
        valid_times = [t for t, a in zip(times, active) if a]
        min_time = min(valid_times)
        max_time = max(valid_times)
        if self.enable_auto_delay:
            # 任意活跃控制器 < 3min → 立即「全部激活」
            urgent_slots = [i+1 for i in range(4) if active[i] and times[i] is not None and times[i] < 180]
            if urgent_slots:
                self.log(f"🗼 [塔台] ⚠️ 控制器 {urgent_slots} 剩余不足3分钟，立即全部激活！")
                self._perform_tower_delay(menu_already_open=True)
                return
            # 首次触发按实测剩余排程，但不超过一个间隔（保持"至少每间隔看一眼"的节奏）
            interval_sec = self._delay_interval_minutes() * 60
            trigger_in = max(0, min(self._tower_wait_from_remaining(min_time), interval_sec))
            self._tower_delay_deadline = time.time() + trigger_in
            mins, secs = divmod(int(min_time), 60)
            self.log(f"🗼 [塔台] 自动续延已启用，活跃: [{slots_str}]")
            self.log(f"🗼 [塔台] 最短剩余 {mins}m{secs}s，将在 {int(trigger_in)}s 后触发续延检查")
        else:
            # 自动延时未开启：在最长时间到期后+10s 再打开菜单确认状态
            trigger_in = max_time + 10
            self._tower_delay_deadline = time.time() + trigger_in
            mins, secs = divmod(int(max_time), 60)
            self.log(f"🗼 [塔台] 自动延时未开启，活跃控制器: [{slots_str}]")
            self.log(f"🗼 [塔台] 最长剩余 {mins}m{secs}s，将在 {int(trigger_in)}s 后重新确认塔台状态")
        self._close_tower_menu()

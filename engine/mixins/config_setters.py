# -*- coding: utf-8 -*-
"""WoaBot 的 config_setters（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

from core import SIDEBAR_CATEGORIES
from core.schedule import RotationPlan
import time


class BotConfigSettersMixin:
    def _is_module_enabled(self, module_name):
        if not self.module_flags.get(module_name, True):
            return False
        branch_modules = self.branch_definitions.get(self.active_branch, self.branch_definitions['full'])
        return module_name in branch_modules

    def set_module_enabled(self, module_name, enabled, log_change=True):
        if module_name not in self.module_flags:
            return
        enabled = bool(enabled)
        if self.module_flags[module_name] == enabled:
            return
        self.module_flags[module_name] = enabled
        if log_change:
            self.log(f">>> [模块] {module_name}: {'启用' if enabled else '禁用'}")

    def set_module_flags(self, flags, log_change=True):
        if not isinstance(flags, dict):
            return
        for name, enabled in flags.items():
            self.set_module_enabled(str(name), bool(enabled), log_change=log_change)

    def set_active_branch(self, branch_name, log_change=True):
        branch = (branch_name or 'full').strip().lower()
        if branch not in self.branch_definitions:
            branch = 'full'
        if self.active_branch == branch:
            return
        self.active_branch = branch
        if log_change:
            self.log(f">>> [分支] 当前执行分支: {self.active_branch}")

    def set_leave_auto_pause(self, enabled):
        enabled = bool(enabled)
        if self.enable_leave_auto_pause == enabled:
            return
        self.enable_leave_auto_pause = enabled
        self.log(f">>> [配置] 离开游戏自动暂停: {'已开启' if enabled else '已关闭'}")
        if not enabled and self._leave_pause_active:
            self._leave_pause_active = False
            if self.paused:
                self.resume()
                if self.config_callback:
                    self.config_callback("paused", False)

    def set_skip_unassigned(self, enabled):
        enabled = bool(enabled)
        if self.enable_skip_unassigned == enabled:
            return
        self.enable_skip_unassigned = enabled
        self.log(f">>> [配置] 跳过未分配航班: {'已开启' if enabled else '已关闭'}")

    def set_route_pause(self, enabled):
        enabled = bool(enabled)
        if self.enable_route_pause == enabled:
            return
        self.enable_route_pause = enabled
        self.log(f">>> [配置] 航线管理界面自动暂停: {'已开启' if enabled else '已关闭'}")
        if not enabled and self._route_pause_active:
            self._route_pause_active = False
            self._route_back_clicks = 0
            # 若离开游戏暂停仍在接管，恢复权归它，避免脱离游戏后盲目点击
            if self.paused and not self._leave_pause_active:
                self.resume()

    def set_route_back_minutes(self, minutes):
        try:
            minutes = int(minutes)
        except (TypeError, ValueError):
            minutes = 5
        self.route_back_minutes = max(0, min(120, minutes))

    def set_error_restart(self, enabled, threshold=10, window_min=5):
        enabled = bool(enabled)
        try:
            threshold = int(threshold)
        except (TypeError, ValueError):
            threshold = 10
        threshold = max(2, min(30, threshold))
        try:
            window_min = int(window_min)
        except (TypeError, ValueError):
            window_min = 5
        window_min = max(1, min(60, window_min))
        if (self.enable_error_restart == enabled and self.error_restart_threshold == threshold
                and self.error_restart_window_min == window_min):
            return
        self.enable_error_restart = enabled
        self.error_restart_threshold = threshold
        self.error_restart_window_min = window_min
        if not enabled:
            self._server_error_count = 0
            self._server_error_window_start = 0.0
        self.log(f">>> [配置] 错误频繁自动重启游戏: {'已开启' if enabled else '已关闭'}"
                 f"（{window_min} 分钟内 {threshold} 次）")

    def set_random_task_mode(self, enabled, log_change=True):
        if self.enable_random_task == enabled:
            return
        self.enable_random_task = enabled
        if log_change:
            self.log(f">>> [配置] 随机任务选择: {'已开启' if enabled else '已关闭'}")

    def set_no_takeoff_mode(self, enabled):
        if self.enable_no_takeoff_mode == enabled:
            return
        self.enable_no_takeoff_mode = enabled
        self.log(f">>> [配置] 不起飞模式: {'已开启' if enabled else '已关闭'}")
        if enabled:
            self._no_takeoff_cycle_side = 'landing'
            self._no_takeoff_cycle_next_switch_time = time.time() + self._no_takeoff_switch_interval
            self._schedule_no_takeoff_auto_logout()
        else:
            self._no_takeoff_auto_logout_next_time = 0.0
            self._request_switch_mode1 = True

    def set_no_takeoff_switch_interval(self, seconds):
        try:
            interval = float(seconds)
        except (TypeError, ValueError):
            interval = 15.0
        interval = max(3.0, min(300.0, interval))
        if self._no_takeoff_switch_interval == interval:
            return
        self._no_takeoff_switch_interval = interval
        self.log(f">>> [配置] 不起飞模式切换间隔: {interval:g} 秒")
        if self.enable_no_takeoff_mode:
            self._no_takeoff_cycle_next_switch_time = time.time() + self._no_takeoff_switch_interval

    def set_no_takeoff_auto_logout_interval(self, minutes):
        try:
            interval = float(minutes)
        except (TypeError, ValueError):
            interval = 30.0
        interval = max(1.0, min(120.0, interval))
        if self._no_takeoff_auto_logout_interval == interval:
            return
        self._no_takeoff_auto_logout_interval = interval
        self.log(f">>> [配置] 不起飞模式自动小退间隔: {interval:g} 分钟")
        if self.enable_no_takeoff_mode:
            self._schedule_no_takeoff_auto_logout()

    def set_standalone_logout_enabled(self, enabled):
        if self.enable_standalone_logout == enabled:
            return
        self.enable_standalone_logout = enabled
        self.log(f">>> [配置] 独立小退: {'已开启' if enabled else '已关闭'}")
        if enabled:
            self._schedule_standalone_logout()
        else:
            self._standalone_logout_next_time = 0.0

    def set_standalone_logout_interval(self, minutes):
        try:
            interval = float(minutes)
        except (TypeError, ValueError):
            interval = 30.0
        interval = max(1.0, min(120.0, interval))
        if self._standalone_logout_interval == interval:
            return
        self._standalone_logout_interval = interval
        self.log(f">>> [配置] 独立小退间隔: {interval:g} 分钟")
        if self.enable_standalone_logout:
            self._schedule_standalone_logout()

    def set_airport_rotation(self, enabled, segments=None, log_change=True):
        """换掉整份轮转计划（不是改现有的）。

        刻意整体替换而不是就地改：主循环每一圈都在读这个对象，就地改会让"改到一半被
        读到"变成一种真实存在的状态。换引用是原子的，主循环要么拿到旧计划要么拿到
        新的，两种都自洽。

        内容和当前计划一致时直接返回 —— 计时不许被"别的键触发的一次重放"重置，否则
        用户在设置页动一下滑条，机场就可能提前半小时被切走。
        """
        plan = RotationPlan(segments, bool(enabled))
        old = self.airport_rotation_plan
        if plan.enabled == old.enabled and plan.segments == old.segments:
            return
        self.airport_rotation_plan = plan
        if not log_change:
            return
        codes = "→".join(s["airport"] for s in plan.segments)
        if plan.active:
            self.log(">>> [配置] 机场轮转: 已开启，%s→%s（共 %d 段）"
                     % (codes, plan.segments[0]["airport"], len(plan.segments)))
        elif plan.enabled:
            self.log(">>> [配置] 机场轮转: 表里只剩 %d 段，凑不成循环，不动作"
                     % len(plan.segments))
        else:
            self.log(">>> [配置] 机场轮转: 已关闭")

    def set_cancel_stand_filter_when_tower_off(self, enabled):
        if self.enable_cancel_stand_filter == enabled:
            return
        self.enable_cancel_stand_filter = enabled
        self.log(f">>> [配置] 塔台关闭时取消停机位筛选: {'已开启' if enabled else '已关闭'}")

    def set_filter_stand_only_when_tower_open(self, enabled):
        if self.enable_filter_stand_only_when_tower_open == enabled:
            return
        self.enable_filter_stand_only_when_tower_open = enabled
        if not enabled and not self.enable_no_takeoff_mode:
            self._request_switch_mode1 = True
        self.log(f">>> [配置] 塔台全开时仅停机位待处理: {'已开启' if enabled else '已关闭'}")

    def set_2d_mode(self, enabled):
        if self.enable_2d_mode == enabled:
            return
        self.enable_2d_mode = enabled
        self.log(f">>> [配置] 2D界面模式: {'已开启' if enabled else '已关闭（3D模式）'}")

    def set_thinking_time_mode(self, mode_index, log_change=True):
        mode_index = int(mode_index)
        if self.thinking_mode == mode_index:
            return
        self.thinking_mode = mode_index
        if self.thinking_mode == 1:
            self.thinking_range = (0.04, 0.1)
            desc = "短 (0.04s-0.1s)"
        elif self.thinking_mode == 2:
            self.thinking_range = (0.3, 1.0)
            desc = "中 (0.3s-1.0s)"
        elif self.thinking_mode == 3:
            self.thinking_range = (0.8, 2.0)
            desc = "长 (0.8s-2.0s)"
        else:
            self.thinking_range = (0, 0)
            desc = "关闭"
        prev = self._last_thinking_desc
        if prev == desc:
            if self.adb:
                self.adb.set_thinking_strategy(*self.thinking_range)
            return
        self._last_thinking_desc = desc
        if self.adb:
            self.adb.set_thinking_strategy(*self.thinking_range)
        if log_change:
            self.log(f">>> [配置] 思考时间: {desc}")

    def set_confirm_guard_ms(self, ms):
        """左下按钮（确认/指定机位）两次点击之间的最小防连点间隔（毫秒，50–1000）。"""
        self.confirm_guard_ms = max(50, min(1000, int(ms)))

    def set_bonus_staff_feature(self, enabled):
        if self.enable_bonus_staff == enabled: return
        self.enable_bonus_staff = enabled
        self.log(f">>> [配置] 自动领取地勤: {'已开启' if enabled else '已关闭'}")

    def set_vehicle_buy_feature(self, enabled):
        if self.enable_vehicle_buy == enabled: return
        self.enable_vehicle_buy = enabled
        self.log(f">>> [配置] 自动购买车辆: {'已开启' if enabled else '已关闭'}")

    def set_speed_mode(self, enabled):
        if self.enable_speed_mode == enabled: return
        self.enable_speed_mode = enabled
        self.log(f">>> [配置] 跳过二次校验: {'已开启' if enabled else '已关闭'}")

    def set_skip_staff_verify(self, enabled):
        if self.enable_skip_staff == enabled: return
        self.enable_skip_staff = enabled
        self.log(f">>> [配置] 跳过地勤验证: {'已开启' if enabled else '已关闭'}")

    def set_auto_delay_enabled(self, enabled):
        """塔台自动续延开关：开=按间隔自动续延，关=只监控塔台状态（仍影响筛选策略）。"""
        enabled = bool(enabled)
        if self.enable_auto_delay == enabled:
            return
        self.enable_auto_delay = enabled
        self.log(f">>> [配置] 塔台自动续延: {'已开启' if enabled else '已关闭'}")
        if enabled:
            self._tower_disabled = False
            self._delay_fail_streak = 0
            self._tower_delay_deadline = 0.0      # 触发一次重新初始化
        else:
            # 关续延 = 只监控塔台状态，不是停止监控：留一个正的过期时刻，
            # 下一圈才会走 tower_countdown 的「状态监控」分支，而不是被 0.0 卡死。
            self._tower_delay_deadline = time.time()

    def set_auto_delay_units(self, units):
        """续延间隔档位（1 格 = 10 分钟）：每这么多分钟进塔台延长这么多分钟。"""
        try:
            units = int(units)
        except (TypeError, ValueError):
            units = 0
        units = min(max(0, units), self.DELAY_UNITS_MAX)
        if self.auto_delay_units == units:
            return
        self.auto_delay_units = units
        interval = self._delay_interval_minutes()
        self.log(f">>> [配置] 塔台自动续延: 每 {interval} 分钟延长 {interval} 分钟"
                 + ("（档位未设置，按默认 30 分钟）" if units <= 0 else ""))
        if self.enable_auto_delay and not self._tower_disabled:
            self._tower_delay_deadline = time.time() + interval * 60
            self.log(f"🗼 [塔台] 下一次续延排在 {interval} 分钟后")

    def set_delay_bribe(self, enabled):
        if self.enable_delay_bribe == enabled: return
        self.enable_delay_bribe = enabled
        self.log(f">>> [配置] 延误飞机贿赂: {'已开启' if enabled else '已关闭'}")

    # ─── 右侧类别栏处理 ──────────────────────────────────
    def set_category_processing(self, enabled, selection=None):
        """启用/禁用右侧类别栏处理，selection 为 {key: bool} 字典"""
        was_processing = self.enable_category_processing or self._current_category_index >= 0
        self.enable_category_processing = bool(enabled)
        if selection is not None and isinstance(selection, dict):
            for c in SIDEBAR_CATEGORIES:
                key = c["key"]
                self.category_selection[key] = bool(selection.get(key, False))
        if self.enable_category_processing:
            enabled_keys = [c["label"] for c in SIDEBAR_CATEGORIES if self.category_selection.get(c["key"], False)]
            if enabled_keys:
                self.log(f">>> [配置] 类别栏处理已开启: {', '.join(enabled_keys)}")
                self._current_category_index = -1
                self._next_category_switch_time = time.time() + 0.5
            else:
                self.log(f">>> [配置] 类别栏处理已开启，但未选择任何类别，等待配置")
                if was_processing:
                    self._pending_switch_to_all = True
        else:
            self.log(f">>> [配置] 类别栏处理已关闭")
            if was_processing:
                self._pending_switch_to_all = True

    def set_anti_stuck_config(self, enabled, threshold=None, log_change=True):
        enabled = bool(enabled)
        changed = (self.enable_anti_stuck != enabled)
        self.enable_anti_stuck = enabled

        if threshold is not None:
            try:
                val = int(threshold)
            except (TypeError, ValueError):
                val = self._anti_stuck_warn_threshold
            val = max(3, min(20, val))
            if self._anti_stuck_warn_threshold != val:
                self._anti_stuck_warn_threshold = val
                changed = True
            stop_val = max(self._anti_stuck_warn_threshold, val)
            if self._anti_stuck_stop_threshold != stop_val:
                self._anti_stuck_stop_threshold = stop_val
                changed = True
            hard_val = max(self._anti_stuck_stop_threshold + 2, val * 2)
            if self._anti_stuck_hard_stop_threshold != hard_val:
                self._anti_stuck_hard_stop_threshold = hard_val
                changed = True

        if not self.enable_anti_stuck:
            self._anti_stuck_trigger_count = 0
            self._anti_stuck_stop_requested = False
            self.consecutive_timeout_count = 0

        if log_change and changed:
            state = "已开启" if self.enable_anti_stuck else "已关闭"
            self.log(
                f">>> [配置] 防卡死: {state}，阈值={self._anti_stuck_warn_threshold}，自动停机阈值={self._anti_stuck_hard_stop_threshold}"
            )

    def set_slide_duration_range(self, min_d, max_d, log_change=True):
        min_d = int(min_d)
        max_d = int(max_d)
        if self.slide_min_duration == min_d and self.slide_max_duration == max_d:
            return
        self.slide_min_duration = min_d
        self.slide_max_duration = max_d
        if log_change:
            self.log(f">>> [配置] 滑块随机耗时: {self.slide_min_duration}ms - {self.slide_max_duration}ms")

    def set_device(self, device_serial):
        self.target_device = device_serial

    def set_control_method(self, method):
        m = (method or "adb").lower()
        valid = ("adb", "uiautomator2")
        if m not in valid:
            m = "adb"
        if self.control_method != m:
            self.control_method = m

    def set_screenshot_method(self, method):
        m = (method or "adb").lower()
        if m not in ("adb", "nemu_ipc", "uiautomator2", "droidcast_raw"):
            m = "adb"
        if self.screenshot_method != m:
            self.screenshot_method = m

    def set_mumu_path(self, path):
        self.mumu_path = (path or "").strip()
        if self.adb:
            self.adb.set_mumu_path(self.mumu_path)

    def set_click_jitter(self, click_jitter, swipe_jitter):
        """设置点击/滑动的随机偏移量（模拟人手操作）。"""
        try:
            click_jitter = max(1, min(30, int(click_jitter)))
        except (TypeError, ValueError):
            click_jitter = 6
        try:
            swipe_jitter = max(1, min(40, int(swipe_jitter)))
        except (TypeError, ValueError):
            swipe_jitter = 8
        if self.adb:
            self.adb.default_click_jitter = click_jitter
            self.adb.default_swipe_jitter = swipe_jitter
            self.log(f">>> [配置] 随机偏移: 点击±{click_jitter}px, 滑动±{swipe_jitter}px")

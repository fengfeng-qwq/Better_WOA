import cv2
import numpy as np
import time
import random
import threading
import sys
import os
import gc
import hashlib
import traceback
from adb_controller import AdbController, woa_debug_set_runtime_started, save_image_safe, read_image_safe
from simple_ocr import StopSignal, SimpleOCR

# 核心共享模块 - 消除重复定义
from core import (FEATURE_GUARD_TOKEN, get_resource_path,
                   SIDEBAR_CATEGORIES, SIDEBAR_SEARCH_ROI,
                   REF_WIDTH, REF_HEIGHT, paths)
from core.stability import FrameStability, thumbnail as _thumb, similarity as _sim
from core.framevote import diff_matrix as _fdiff, outlier_index as _foutlier, usable as _fusabler
from core.textocr import TextOcr, context_crop
from core.staff_decider import choose_staff, CONF_THRESHOLD
from core.slotfamily import SlotFamily
from core.airport_id import (AIRPORT_CHECK_SEC, REGION_AIRPORT_CODE, read_airport,
                             read_list_codes, find_list_row, read_left_card,
                             LIST_TAP_X, SCROLL_FORWARD, SCROLL_BACK,
                             AIRPORT_BACK_TPL, AIRPORT_TITLE_START_ROI)
from core.schedule import RotationPlan

# 向后兼容别名
WOA_FEATURE_GUARD_TOKEN = FEATURE_GUARD_TOKEN


class WoaBot:
    def _check_running(self):
        if not self.running:
            raise StopSignal()

    def _check_paused(self):
        """暂停时阻塞等待，直到恢复运行或停止。"""
        if not self.paused:
            return
        # 暂停时重置界面检测计时，避免恢复后立即触发防卡死
        self.last_seen_main_interface_time = time.time()
        self.last_periodic_check_time = 0.0
        while self.paused and self.running:
            # 「离开游戏自动暂停」触发时，在等待循环里继续探测前台，回到游戏自动恢复
            if self._leave_pause_active and self.enable_leave_auto_pause:
                self._check_game_foreground()
            # 「航线管理界面自动暂停」：等待玩家回到主界面后恢复。
            # 开启前台检测时先确认仍在游戏内，防止切出游戏后因残帧误恢复
            if self._route_pause_active and self.enable_route_pause:
                if self.enable_leave_auto_pause:
                    self._check_game_foreground()
                if self._route_pause_active and not self._leave_pause_active:
                    self._check_route_resume()
                    # 恢复成功则不再考虑自动返回
                    if self._route_pause_active:
                        self._check_route_auto_back()
            time.sleep(0.15)
        if not self.running:
            raise StopSignal()
        # 走出暂停 = 这段时间屏幕归玩家，右栏收没收起、该用哪个模式都不能拿旧状态说话。
        # 只置旗标不在这儿动手：本函数是主循环的第一句，那会儿还没过弹窗保护。
        self._filter_recheck_pending = True

    def _get_foreground_package(self):
        """执行 adb dumpsys window 并解析 mCurrentFocus 的前台包名。

        返回值：
        - None  → adb 命令失败（设备可能离线）
        - ""    → 无法解析包名（窗口切换过渡帧等）
        - 其他  → 前台包名
        """
        result = self.adb.run_cmd(["shell", "dumpsys", "window"], timeout=6)
        if result is None or getattr(result, "returncode", 1) != 0:
            return None
        try:
            out = result.stdout.decode("utf-8", "ignore")
        except Exception:
            return None
        pkgs = []
        for line in out.splitlines():
            idx = line.find("mCurrentFocus")
            if idx < 0:
                continue
            start = line.find("{", idx)
            end = line.find("}", start) if start >= 0 else -1
            if start < 0 or end < 0:
                continue
            # 形如 "1a2b3c4 u0 com.haugland.woa/.MainActivity"，取 pkg/ 前缀
            for part in line[start + 1:end].split():
                slash = part.find("/")
                if slash > 0:
                    pkgs.append(part[:slash])
                    break
        if self.GAME_PACKAGE in pkgs:
            return self.GAME_PACKAGE
        return pkgs[0] if pkgs else ""

    def _check_game_foreground(self):
        """每 2 秒检测一次前台包名；连续 3 次不在游戏则自动暂停，回到游戏自动恢复。"""
        if not self.adb:
            return
        now = time.time()
        if now < self._fg_check_next_time:
            return
        self._fg_check_next_time = now + 2.0
        pkg = self._get_foreground_package()
        if pkg is None or pkg == "":
            # 命令失败或过渡帧：不做强判定，计数缓慢衰减避免误停
            self._fg_miss_count = max(0, self._fg_miss_count - 1)
            return
        if pkg == self.GAME_PACKAGE:
            self._fg_miss_count = 0
            if self._leave_pause_active:
                self._leave_pause_active = False
                if self.paused:
                    self.log("▶️ [前台检测] 已回到游戏，自动恢复运行")
                    self.resume()
                    if self.config_callback:
                        self.config_callback("paused", False)
        else:
            self._fg_miss_count += 1
            if self._fg_miss_count >= 3 and not self.paused:
                self._leave_pause_active = True
                self.log(f"⏸️ [前台检测] 前台应用为 {pkg}，不是游戏，已自动暂停（回到游戏后自动恢复）")
                self.pause()
                if self.config_callback:
                    self.config_callback("paused", True)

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

    def _check_route_interface(self):
        """主循环内每 1.5s 检测一次：玩家打开航线管理界面则暂停自动化。

        连续 2 次命中才触发（防过渡动画误判）；返回 True 表示本次已触发暂停，
        主循环应立即 continue 结束当次迭代，避免在航线页上再多执行一次操作。
        仅置位 paused，不调用 pause()/config_callback，GUI 暂停按钮保持不变。"""
        if not self.adb or self.paused:
            return False
        now = time.time()
        if now < self._route_check_next_time:
            return False
        self._route_check_next_time = now + 1.5
        screen = self.adb.get_screenshot_cached(max_age_ms=100)
        if screen is None:
            return False
        if self._route_tabs_matched(screen):
            self._route_enter_hits += 1
        else:
            self._route_enter_hits = 0
            return False
        if self._route_enter_hits < 2:
            return False
        self._route_enter_hits = 0
        self._route_pause_active = True
        self._route_last_input_time = time.time()
        self._route_back_clicks = 0
        self.paused = True
        self.log("🤚 [航线检测] 检测到航线管理界面，已暂停自动化，等待玩家操作（回到主界面自动恢复）")
        return True

    def _route_tabs_matched(self, screen):
        """底栏「航线市场/运营中」整条模板任一状态命中即视为航线管理页。"""
        for tpl_name in ("route_tabs_market_active.png", "route_tabs_ops_active.png"):
            s = self._match_template_score(screen, tpl_name, self.ROUTE_TABS_ROI)
            if s is not None and s >= self.ROUTE_TABS_THRESHOLD:
                return True
        return False

    def _check_route_resume(self):
        """暂停等待循环内每 2s 检测一次：玩家回到主界面（底部按钮栏连续 2 次命中）则恢复运行。

        仅清除自身触发的暂停；手动暂停与离开游戏暂停不受本方法影响。"""
        if not self.adb:
            return
        now = time.time()
        if now < self._route_resume_next_time:
            return
        self._route_resume_next_time = now + 2.0
        screen = self.adb.get_screenshot_cached(max_age_ms=100)
        if screen is None:
            return
        for tpl_name in ("main_dock_tower.png", "main_dock_crane.png"):
            s = self._match_template_score(screen, tpl_name, self.ROUTE_DOCK_ROI)
            if s is not None and s >= self.ROUTE_DOCK_THRESHOLD:
                self._route_resume_hits += 1
                break
        else:
            self._route_resume_hits = 0
            return
        if self._route_resume_hits < 2:
            return
        self._route_resume_hits = 0
        self._route_pause_active = False
        self._route_back_clicks = 0
        self.paused = False
        # 与 resume() 相同的计时复位，防止恢复后立即触发防卡死
        self.last_seen_main_interface_time = time.time()
        self.last_periodic_check_time = 0.0
        self.last_window_close_time = time.time()
        self.log("▶️ [航线检测] 已回到主界面，自动恢复运行")

    def _probe_touch_activity(self):
        """采样 3 秒设备输入事件，判断玩家是否正在触摸屏幕。

        返回 True=有触摸, False=无触摸, None=探测失败（不参与空闲判定）。
        returncode 124 为设备端 timeout 正常截断。"""
        if not self.adb:
            return None
        try:
            r = self.adb.run_cmd(["shell", "timeout", "3", "getevent", "-ql"], timeout=8)
        except Exception:
            return None
        if r is None:
            return None
        if getattr(r, "returncode", 1) not in (0, 124):
            return None
        out = r.stdout.decode("utf-8", "ignore") if getattr(r, "stdout", None) else ""
        return any(line.strip() for line in out.splitlines())

    def _check_route_auto_back(self):
        """暂停等待循环内：航线页无操作超时则点左上角返回键送玩家回主界面。

        空闲判定基于 getevent 触摸采样（任何触摸都会刷新空闲计时），
        最多点 3 次返回键；期间主界面锚点命中则由 _check_route_resume 正常恢复。"""
        if not self.adb or self.route_back_minutes <= 0:
            return
        now = time.time()
        if now >= self._route_next_input_probe:
            self._route_next_input_probe = now + 5.0
            activity = self._probe_touch_activity()
            if activity:
                self._route_last_input_time = now
            elif activity is None:
                return
        if now - self._route_last_input_time < self.route_back_minutes * 60:
            return
        if now - self._route_own_click_time < 6.0:
            return  # 刚点过返回键，这段窗口内采样到的输入可能是自己的
        if self._route_back_clicks >= 3:
            return  # 已放弃：保持暂停，等玩家自行回到主界面
        self._route_back_clicks += 1
        self._route_own_click_time = time.time()
        self.log(f"🛫 [航线检测] 航线管理界面无操作超过 {self.route_back_minutes} 分钟，自动返回主界面（第 {self._route_back_clicks}/3 次）")
        try:
            self.adb.click(self.ROUTE_BACK_X, self.ROUTE_BACK_Y, random_offset=3)
        except Exception as e:
            self.log(f"🛫 [航线检测] 返回键点击失败: {e}")

    def __init__(self, log_callback=None, config_callback=None, instance_id=1):
        self.instance_id = instance_id
        self.last_staff_log_time = 0
        self.config_callback = config_callback
        self.adb = None
        self.target_device = None
        self.running = False
        self.paused = False
        self._worker_thread = None
        self.log_callback = log_callback
        self.icon_path = get_resource_path('icon') + os.sep
        self.last_staff_shortage_time = 0
        self.CLOSE_X = 1153
        self.CLOSE_Y = 181
        self.ocr = None
        self.stand_skip_index = 0
        self.in_staff_shortage_mode = False
        self._next_staff_recovery_probe_time = 0.0
        self._staff_recovery_probe_interval = 4.0
        self.enable_bonus_staff = False
        self.last_bonus_staff_time = 0
        self.BONUS_COOLDOWN = 2 * 60 * 60
        self.REGION_GLOBAL_STAFF = (565, 87, 80, 30)
        self.REGION_TASK_COST = (270, 670, 330 - 270, 695 - 670)
        self.REGION_GREEN_DOT = (405, 517, 201, 109)
        self.next_bonus_retry_time = 0
        self.doing_task_forbidden_until = 0
        self.next_list_refresh_time = 0
        self.enable_vehicle_buy = False
        # 车辆购买：弹窗整体可能左右移动（行李车与无障碍升降机实测 x 差 65px），
        # 按钮只能按颜色找。以下都是逻辑坐标 (1600x900) 的 (x, y, w, h) 搜索带。
        # 弹窗里「购买/确认」按钮的搜索带。原来右边界只到 875，而「航食供应」的弹窗
        # 偏右：按钮实际占 x 852..959（2026-11-01 真机帧量的），被切剩 23px 宽，
        # 过不了"宽 60..140"的形状约束 → 判定成"弹窗没开"，于是永远买不成。
        # 横向放宽到 1195、纵向给到 560..700（卡片高度也会随车型变）。
        self.VEHICLE_POPUP_BTN_WIN = (375, 560, 820, 140)
        self.VEHICLE_SUPPORT_ROW_WIN = (412, 775, 1038, 112)
        self.enable_speed_mode = False
        self.enable_skip_staff = False
        self.enable_delay_bribe = False
        self.enable_random_task = False
        # 离开游戏自动暂停：通过 adb dumpsys window 检测前台包名
        self.GAME_PACKAGE = "com.haugland.woa"
        self.enable_leave_auto_pause = False
        self._leave_pause_active = False
        self._fg_check_next_time = 0.0
        self._fg_miss_count = 0
        # 航线管理界面自动暂停：识别玩家打开的航线管理页，暂停等待接手（仅日志，不改 GUI 按钮状态）
        self.enable_route_pause = False
        self._route_pause_active = False
        self._route_check_next_time = 0.0
        self._route_enter_hits = 0
        self._route_resume_next_time = 0.0
        self._route_resume_hits = 0
        # 跳过未分配航班：右侧列表里未分配航线的飞机需玩家手动处理，识别到就不当作任务点击
        self.enable_skip_unassigned = True
        self._unassigned_skip_log_ts = 0.0
        self._unassigned_pass_log_ts = 0.0   # 放行诊断的独立节流，别和跳过那条共用
        # 航线页无操作自动返回：getevent 触摸采样判定空闲，超时点返回键送回主界面
        self.route_back_minutes = 5
        self._route_last_input_time = 0.0
        self._route_next_input_probe = 0.0
        self._route_back_clicks = 0
        self._route_own_click_time = 0.0
        # 坐标基于逻辑分辨率 1600x900（引擎会对任意截图归一化后再匹配）
        self.ROUTE_TABS_ROI = (612, 794, 350, 94)
        self.ROUTE_TABS_THRESHOLD = 0.85
        self.ROUTE_DOCK_ROI = (525, 769, 525, 112)
        self.ROUTE_DOCK_THRESHOLD = 0.85
        self.ROUTE_BACK_X = 59
        self.ROUTE_BACK_Y = 55
        # 服务器错误频繁自动重启：窗口时间内错误弹窗达到阈值则重启游戏（默认关闭）
        self.enable_error_restart = False
        self.error_restart_threshold = 10
        self.error_restart_window_min = 5
        self._server_error_count = 0
        self._server_error_window_start = 0.0
        # 重启流程锚点 ROI（逻辑分辨率 1600x900）：标题页开始 / 机场选择页开始
        self.GAME_START_ROI = (640, 770, 320, 120)
        self.AIRPORT_START_ROI = (20, 760, 420, 130)
        self.control_method = "adb"
        self.screenshot_method = "nemu_ipc"
        self.mumu_path = ""
        self.module_flags = {
            'lifecycle': True,
            'scanner': True,
            'idle_recovery': True,
            'task_doing': True,
            'task_approach': True,
            'task_taxiing': True,
            'task_takeoff': True,
            'task_stand': True,
            'task_ice': True,
            'task_repair': True,
        }
        self.branch_definitions = {
            'full': list(self.module_flags.keys()),
            'safe': ['lifecycle', 'scanner', 'idle_recovery', 'task_doing', 'task_approach', 'task_taxiing',
                     'task_takeoff', 'task_stand'],
            'ground_only': ['lifecycle', 'scanner', 'idle_recovery', 'task_doing', 'task_stand',
                            'task_ice', 'task_repair'],
            'air_only': ['lifecycle', 'scanner', 'idle_recovery', 'task_approach', 'task_taxiing', 'task_takeoff'],
        }
        self.active_branch = 'full'

        self.slide_min_duration = 250
        self.slide_max_duration = 500
        self.REGION_MAIN_ANCHOR = (30, 30, 55, 45)
        self.REGION_REWARD_RECOVERY = (308, 428, 1007, 311)
        self.REWARD_FLOW_BUTTONS = ['get_award_1.png', 'get_award_2.png', 'get_award_3.png', 'get_award_4.png',
                                    'push_back.png', 'taxi_to_runway.png', 'start_general.png']
        self.last_seen_main_interface_time = time.time()
        self.STUCK_TIMEOUT = 28.0
        self._interface_check_interval = 0.35
        self._next_interface_check_time = 0.0
        self.enable_auto_delay = False
        self._delay_fail_streak = 0
        self.DELAY_FAIL_LIMIT = 5   # 连续失败这么多轮就自动关开关，避免无限重试烧银币
        self.TOWER_CHECK_POINTS = [(656, 809), (634, 831), (634, 809), (656, 830)]
        # BGR: 红(需延时) 绿(无需延时) 灰(塔台关闭)
        self.TOWER_RED_BGR = (110, 112, 251)
        self.TOWER_GREEN_BGR = (153, 219, 94)
        self.TOWER_OFF_COLOR = (128, 111, 94)
        # 塔台菜单中四个控制器的倒计时 OCR 区域 (x, y, w, h)，右上角顶点分别为 (320,387) (320,491) (320,595) (320,699)
        self.TOWER_TIME_REGIONS = [
            (320 - 110, 387, 110, 18),
            (320 - 110, 491, 110, 18),
            (320 - 110, 595, 110, 18),
            (320 - 110, 699, 110, 18),
        ]
        # 塔台倒计时定时器：到期时间戳（0 表示未设置）
        self._tower_delay_deadline = 0.0
        # 四个延时按钮坐标（对应控制器1-4）
        self.TOWER_DELAY_BUTTONS = [(362, 376), (362, 479), (362, 583), (362, 688)]
        # 全部延时按钮
        self.TOWER_DELAY_ALL_BTN = (362, 785)
        # 记录哪些控制器是活跃的（启动时确定）
        self._tower_active_slots = [False, False, False, False]
        # 塔台是否已确认关闭（全部未开启）
        self._tower_disabled = False
        # 自动续延间隔档位：每 N×10 分钟进塔台把持续时间拖到 N×10 分钟
        self.auto_delay_units = 0
        self.DELAY_UNIT_MINUTES = 10
        self.DELAY_UNITS_MAX = 12            # 12 档 = 120 分钟，受游戏滑条物理上限约束
        self.DELAY_INTERVAL_DEFAULT_UNITS = 3  # 未设置时按 30 分钟
        self.DELAY_CALIBRATE_MARGIN_SEC = 120  # 校准余量：操作本身耗时 + OCR 误差
        self.DELAY_SKIP_RETRY_SEC = 60         # 本轮跳过后的重查间隔
        # 最低水位：塔台剩余降到这里就进塔台续延。排程按「实测剩余 − 最低水位」算，
        # 所以它同时就是"最坏情况下塔台里还剩多少"——取 5 分钟，够跑完一轮带重试的
        # 续延（实测单轮 28s、最坏约 60s），又不至于停脚本时压着一大截没用上的时长。
        self.DELAY_TRIGGER_FLOOR_SEC = 300
        # 最近一次实测到的塔台剩余及其时刻，供没有前读的路径推算基线
        self._tower_last_remaining = None
        self._tower_last_remaining_ts = 0.0
        # 续延后的实测放子线程跑（一帧识别 8~10 秒，没必要让主循环干等）；
        # 超时未归就沿用估算排程
        self._tower_async = None
        self.TOWER_ASYNC_TIMEOUT_SEC = 60.0
        # 延时弹窗持续时间滑条几何参数（逻辑分辨率 1600x900，实机实测）
        self.DELAY_SLIDER_TRACK_X = (493, 1000)
        self.DELAY_SLIDER_Y = 719
        self.DELAY_SLIDER_KNOB_ROI = (460, 685, 580, 70)
        self.DELAY_DURATION_OCR_REGION = (455, 638, 280, 44)
        # 塔台图标 ROI 区域 (x, y, w, h)
        self.TOWER_ICON_ROI = (549, 794, 53, 55)
        # 塔台是否曾经开启过（用于"塔台关闭筛选全部"功能）
        self._tower_was_active = False
        # 塔台关闭后强制模式1（仅在塔台从开启变为关闭时触发）
        self._tower_off_force_mode1 = False
        # 塔台 OCR 连续读取为 None 的次数（用于区分"塔台关闭"和"OCR失败"）
        self._tower_none_read_count = 0
        # 塔台读菜单 OCR 的硬预算。它是"别把主循环卡死"的兜底，不是提速目标：
        # 实测 fast 模式读满 4 行约 10s，预算小于这个值会把后面的行饿死成 None，
        # 让校准/活跃判断只用上第一行数据，甚至误判塔台已关闭。
        self.TOWER_READ_MAX_SEC = 20.0
        # 菜单打开失败时的退避：8s 起指数放大，封顶走塔台关闭的退避量
        self._tower_open_fail_streak = 0
        # 到期后看不到塔台图标的连续次数（前几次快速重试，之后转为长退避）
        self._tower_icon_miss = 0
        # 看不到塔台图标 / 塔台关闭且未开自动续延时，多久后再确认一次
        self.TOWER_ICON_RETRY_SEC = 30.0
        self.TOWER_OFF_RETRY_SEC = 300.0
        self.FILTER_MENU_BTN = (1537, 37)
        # 菜单按钮仍用像素检测（展开=深色，折叠=浅色）
        self.COLOR_LIGHT = (203, 191, 179)
        self.COLOR_DARK = (101, 85, 70)
        # ─── 筛选按钮（识图模式）───
        # 每个按钮: key, 中文标签, 点击坐标, 未选中模板, 选中模板
        self.FILTER_BUTTONS = [
            {'key': 'arrival',   'label': '进港',   'click': (1534, 119), 'tpl_off': 'filter_arrival_off.png',   'tpl_on': 'filter_arrival_on.png'},
            {'key': 'ground',    'label': '机场内', 'click': (1534, 191), 'tpl_off': 'filter_ground_off.png',    'tpl_on': 'filter_ground_on.png'},
            {'key': 'departure', 'label': '离港',   'click': (1537, 265), 'tpl_off': 'filter_departure_off.png', 'tpl_on': 'filter_departure_on.png'},
            {'key': 'pending',   'label': '待处理', 'click': (1537, 479), 'tpl_off': 'filter_pending_off.png',   'tpl_on': 'filter_pending_on.png'},
        ]
        # 模式定义: 各按钮期望状态 (True=选中/ON, False=未选中/OFF)
        # 判"选中/未选中"的两道闸：真机正常帧 on/off 分差实测 0.60~0.77，
        # 而右栏收起或被遮挡时两张都只有 0.2~0.4 —— 低于下限或分差不够都算读不出。
        self.FILTER_MIN_SCORE = 0.55
        self.FILTER_MIN_GAP = 0.06
        # 暂停后继续（或手动要求）时补查一次右栏：旗标由置位方写，真正的截图点击
        # 留在工作线程的下一圈开头做 —— resume() 是从界面线程调的。
        self._filter_recheck_pending = False
        self.FILTER_MODE_STATES = {
            'mode1': {'arrival': False, 'ground': False, 'departure': False, 'pending': True},
            'mode2': {'arrival': False, 'ground': True,  'departure': False, 'pending': True},
        }
        self.enable_no_takeoff_mode = False
        self.enable_standalone_logout = False
        self.enable_cancel_stand_filter = False
        self.enable_filter_stand_only_when_tower_open = False
        self.enable_2d_mode = True
        # 2D/3D 切换按钮（游戏右上角附近）
        self.VIEW_2D_BTN = (1162, 44)
        self.VIEW_3D_BTN = (1204, 44)
        # 右侧类别栏处理开关
        self.enable_category_processing = False
        self.category_selection = {c["key"]: False for c in SIDEBAR_CATEGORIES}
        self.category_cycle_interval = 15.0
        self._current_category_index = -1
        self._next_category_switch_time = 0.0
        self._pending_switch_to_all = False
        # 塔台全部开启像素稳定性确认
        self.TOWER_STABLE_CONFIRM_COUNT = 4      # 连续确认次数
        self._tower_all_open_stable_count = 0    # 当前连续全开计数
        self._last_tower_all_open_state = False  # 上一次确认的全开状态

        self._no_takeoff_cycle_side = 'landing'
        self._no_takeoff_cycle_next_switch_time = 0.0
        self._no_takeoff_switch_interval = 15.0
        self._request_switch_mode1 = False
        self._no_takeoff_auto_logout_interval = 30.0
        self._no_takeoff_auto_logout_next_time = 0.0
        self._standalone_logout_interval = 30.0
        self._standalone_logout_next_time = 0.0
        # 不起飞策略稳定性保护
        self._no_takeoff_last_strategy = 'stand_only'
        self._no_takeoff_strategy_stable_count = 0
        self._no_takeoff_strategy_stable_needed = 3
        self._stat_approach = 0
        self._stat_depart = 0
        self._stat_stand_count = 0
        self._stat_stand_staff = 0
        self._stat_session_approach = 0
        self._stat_session_depart = 0
        self._stat_session_stand_count = 0
        self._stat_session_stand_staff = 0
        self._stat_date = None
        # 线程出口收尾用：统计只落盘一次、自动停止只通知一次
        self._stats_flushed = False
        self._stop_requested = False
        self._stop_notified = False
        self._stat_last_required_cost = None
        self.REGION_STATUS_TITLE = (20, 320, 190, 250)
        self.LIST_ROI_X = 1312
        self.LIST_ROI_W = 60
        self.LIST_ROI_H = 900
        # 未分配航班负样本槽位（卡片右栏）：实测 20 行样本中，未分配卡命中 ≥0.915、已分配卡 ≤0.615
        self.UNASSIGNED_SLOT_X = (1440, 1512)
        self.UNASSIGNED_CARD_TOP_DY = 27   # 任务图标匹配中心 y → 卡片顶部 y
        self.UNASSIGNED_SLOT_DY = {        # 槽位相对卡片顶部的 y 区间
            'unassigned_dash.png':  (-2, 30),   # 右上：未分配为红色 "--"，已分配为三字码
            'unassigned_badge.png': (24, 62),   # 右下：未分配为固定徽标，已分配为各国国旗
        }
        self.UNASSIGNED_MATCH_CONF = 0.78
        # 「落地许可」的匹配阈值。这条线是算出来的，不是挑的：运行期灰区采样攒出
        # 176 张可标注裁片（6 种唯一画面），逐张认下来 ——
        #   真「落地许可」 0.9973（跨会话最低见过 0.980）
        #   串扰假点       推出许可 0.9494、指派地勤人员 0.9055、等待跑道净空 0.9024、
        #                  确认 0.8952、领取奖励 0.8909
        # 扫阈值的结果：0.93 处 precision 只有 57%，3 个假点全来自「推出许可」；
        # 0.95 起假点归零而召回不掉。取 0.96 = 归零下沿再加一档：离最高假点 0.9494
        # 有 0.011，离最低真值 0.980 有 0.02。复算：tools/recalc_threshold.py --labels
        # 更早用 0.7 时两簇全过，14 小时里 1112 次"点击降落"有 594 次点在别的按钮上。
        self.LANDING_PERMITTED_CONF = 0.96
        # 「指派航线」按钮 = 这架航班没有航线，得玩家手动指派（状态栏写「暂无航线」，
        # 机位却可能已经有了）。它是「落地许可」那批同槽位黄底按钮里的又一个，所以
        # 阈值必须单独定，不能跟 status 那一批共用 0.7。实测（2026-10-16，真机 +
        # 176 张已标注裁片）：
        #   本体        来源帧 1.0000 / 实时帧 1.0000
        #   串扰地板    推出许可 0.9354、真落地许可 0.9334、领取奖励 0.9344、
        #               确认 0.9264、等待跑道净空 0.9263、指派地勤人员 0.8395
        # 取 0.96：和 LANDING_PERMITTED_CONF 同一档，地板 0.9354 与本体 1.0 都留有余量。
        self.ASSIGN_ROUTE_CONF = 0.96
        # 画面稳定性门（借鉴 BetterGI 的 TemplateMatchStabilityDetector，只抄语义）：
        # 320x180 灰度归一化相关 ≥0.98 连续 2 次比较才算稳。单次判定实测 5.05ms，
        # 只有全屏匹配（25~29ms）的 1/5，所以接在每次开卡校验前不心疼。
        # 回滚：把 FRAME_STABLE_SIM 传 0 → _wait_stable 第一帧就放行。
        self.FRAME_STABLE_SIM = 0.98
        self.FRAME_STABLE_NEED = 2
        # 三帧投票（规格 §4）：只在**读失败的路上**补两帧，看手上这帧是不是坏的那张。
        # 上限 0.8s 是取帧的总预算，取不满就写「帧未投成 n/3」；比较本身实测 6.95ms
        # （同刻全屏匹配 44.86ms），成本可以忽略，真正贵的是截图，所以成功路径一次都不加。
        self.FRAME_VOTE_BUDGET = 0.8
        self.FRAME_VOTE_SIZE = (320, 180)
        # 阶段 C 的影子判据（规格 §5）：每 8 次降落判定量一次"族判据会不会否决这次点击"。
        # min_margin 取 0.02 是 176 张裁片上两簇（真值最低 +0.0435 / 假点最高 -0.0095）的中档。
        self.FAMILY_MIN_MARGIN = 0.02
        self.FAMILY_MIN_OBS = 8
        # 阶段 D 的对照读数（规格 §6）：ONNX 只跟着读、不参与判定；模型不在就整个静默。
        self.textocr = TextOcr()
        # 地勤总数的合理性上限：能超过它的读数只可能是杂点并进分母（'68/714' 那类）。
        # 200 → 700（2026-10-25 15:12）：真机出现总人数 422 的机场（'199/422' 被 200
        # 拦成"读数可疑"，进场连环超时），按用户口径留到 700 为更大机场备着。
        self.STAFF_TOTAL_SANITY = 700
        self._shadow = {"n": 0, "agree": 0, "diff": 0, "tmpl_only": 0,
                        "onnx_only": 0, "onnx_none": 0, "both_none": 0, "ms": 0.0}
        # 塔台倒计时的来源分桶（2026-11-01 切 ONNX 优先后替代配对对账）：
        # onnx_high=高置信且带分钟位直采；ladder_fallback=模板阶梯的值；
        # onnx_only=阶梯空手、只能拿低置信/无标记的 ONNX 补位；none=都读不出。
        # 兜底率 = (ladder_fallback + onnx_only + none) / n，是切换后唯一的健康度指标。
        self._tower_src = {"n": 0, "onnx_high": 0, "ladder_fallback": 0,
                           "onnx_only": 0, "none": 0, "read": 0, "ms": 0.0, "printed": 0}
        # 兜底路径上仍然双读对账：不一致与单边读出要留现场（存精确裁片 + 上下文图）。
        self._tower_shadow_st = {"n": 0, "agree": 0, "diff": 0,
                                 "tmpl_only": 0, "onnx_only": 0, "both_none": 0,
                                 "ms": 0.0}
        # 花费的 ONNX 优先开关（与地勤判定器同款三档）。全量日志的花费双跑：
        # 不一致 0、模板独有 0、onnx 独有 0、两边读不出 258（胶囊不在屏）
        # —— 2026-10-25 对账，这是"高置信 ONNX 直过可以跳过模板阶梯"的全部依据。
        self.cost_decider_mode = (os.environ.get("WOA_COST_DECIDER") or "off").strip().lower()
        if self.cost_decider_mode not in ("off", "shadow", "on"):
            self.cost_decider_mode = "off"
        self._cost_direct = 0
        # 判定器：off=完全不碰现网；shadow=只记“本来会选谁”；on=用地勤判定结果。
        # 2026-10-24 的 150 张失败偏置金标上，高置信 ONNX 149/150、模板 9/150；
        # 低置信回退模板后 150/150。先只跑 shadow，确认没有改坏再开 on。
        self.staff_decider_mode = (os.environ.get("WOA_STAFF_DECIDER") or "off").strip().lower()
        if self.staff_decider_mode not in ("off", "shadow", "on"):
            self.staff_decider_mode = "off"
        self._decider_n = 0
        self._decider_changed = 0
        self._staff_direct = 0
        # T7 机场身份。airport_current 只是"上一次认出来的码"这份去重缓存，
        # 真源是 airports.json（由桥持有）；airport_callback 也是桥接上的。
        # 没桥（裸跑/单测）时 callback 为 None —— 只认不切，一行日志都不多写。
        self.airport_current = None
        self._next_airport_check = 0.0
        self.airport_callback = None
        self.AIRPORT_CHECK_SEC = AIRPORT_CHECK_SEC
        self.REGION_AIRPORT_CODE = REGION_AIRPORT_CODE
        # T8 机场轮转。计划对象只由 set_airport_rotation 整体替换、主循环只读不写，
        # 所以 RPC 线程改配置和主循环问 due() 之间不用锁：换引用是原子的，两边都不
        # 往同一个实例里塞字段。
        self.airport_rotation_plan = RotationPlan()
        # 列表一屏 8 行、总共 18 条、一次 swipe 推 4.29 格（findings §3/§8）：
        # 从顶滚到底 4~5 屏就够，8 屏是留给"中途读糊了要再看一轮"的余量。
        self.AIRPORT_LIST_MAX_PAGES = 8
        # 「开始」那颗黄按钮挂在会自己收起的左卡片上（findings §8：量到就必须在同一个
        # 动作里点掉），所以每轮都是"重新点卡片唤回 → 量 → 点"，最多三次。
        self.AIRPORT_START_TRIES = 3
        # 采样：两条"只说一次"的告警位（画面去重与预算都在 core/sampler.py 里管）
        self._sample_budget_warned = False
        self._sample_error_warned = False
        self._current_task = None
        self._last_sample_event = None
        self._last_match_score = 0.0
        self._pending_landing_label = None
        self.REGION_BOTTOM_ROI = (20, 750, 340, 130)
        self.REGION_VACANT_ROI = (480, 799, 800, 220)  # 以 (489,770) 为中心

        # 防卡死相关
        self.enable_anti_stuck = True
        self.consecutive_timeout_count = 0
        self.last_recovery_time = 0  # 冷却时间
        self.last_window_close_time = time.time()
        self._anti_stuck_warn_threshold = 6
        self._anti_stuck_trigger_count = 0
        self._anti_stuck_stop_threshold = 6
        self._anti_stuck_hard_stop_threshold = 12
        self._anti_stuck_stop_requested = False

        self.last_checked_avail_staff = -1
        self.last_known_available_staff = -1
        self.last_read_success = False
        self.thinking_mode = 0
        self.thinking_range = (0, 0)
        self._task_fail_cooldown = {}
        self._task_fail_cooldown_sec = 3.0  # 失败任务冷却时间（秒），短暂冷却避免立即重试
        self._no_operable_count = 0
        self._no_operable_threshold = 3
        self._last_error_popup_check_ts = 0.0
        self._error_popup_check_interval = 1.2

        # 运行时状态（统一初始化，避免 hasattr/getattr 检查）
        self.consecutive_errors = 0
        self._scan_screenshot_fails = 0
        self._no_candidate_closed = False
        self._last_thinking_desc = None
        self.last_staff_check_time = 0
        self.last_periodic_check_time = 0.0
        self._run_start_time = None  # _do_main_loop 中实际赋值

        self.ICON_ROIS = {
            'cross_runway.png': self.REGION_BOTTOM_ROI,
            'get_award_1.png': self.REGION_BOTTOM_ROI,
            'get_award_2.png': self.REGION_REWARD_RECOVERY,
            'get_award_3.png': self.REGION_REWARD_RECOVERY,
            'get_award_4.png': self.REGION_REWARD_RECOVERY,
            'landing_permitted.png': self.REGION_BOTTOM_ROI,
            'landing_prohibited.png': self.REGION_BOTTOM_ROI,
            'push_back.png': self.REGION_BOTTOM_ROI,
            'stand_confirm.png': self.REGION_BOTTOM_ROI,
            'start_ground_support.png': self.REGION_BOTTOM_ROI,
            'start_ice.png': self.REGION_BOTTOM_ROI,
            'takeoff.png': self.REGION_BOTTOM_ROI,
            'takeoff_by_gliding.png': self.REGION_BOTTOM_ROI,
            'taxi_to_runway.png': self.REGION_BOTTOM_ROI,
            'start_general.png': self.REGION_BOTTOM_ROI,
            'wait.png': self.REGION_BOTTOM_ROI,
            'go_repair.png': self.REGION_BOTTOM_ROI,
            'start_repair.png': self.REGION_BOTTOM_ROI,
            'ground_support_done.png': self.REGION_BOTTOM_ROI,
            'stand_vacant_off.png': self.REGION_VACANT_ROI,
            'stand_vacant_on.png': self.REGION_VACANT_ROI,
            'green_dot.png': self.REGION_GREEN_DOT
        }

        self.task_templates = {}
        task_files = [
            'pending_ice.png', 'pending_repair.png', 'pending_doing.png',
            'pending_approach.png', 'pending_taxiing.png', 'pending_takeoff.png',
            'pending_stand.png'
        ]
        for tf in task_files:
            p = self.icon_path + tf
            if os.path.exists(p):
                self.task_templates[tf] = read_image_safe(p)

        # 未分配航班负样本模板（命中即判定该卡片需玩家手动处理，不作为任务点击）
        self.unassigned_templates = {}
        for tf in ('unassigned_dash.png', 'unassigned_badge.png'):
            p = self.icon_path + tf
            if os.path.exists(p):
                self.unassigned_templates[tf] = read_image_safe(p)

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

    def _ensure_view_mode(self, screen=None):
        """确保游戏视角为期望的2D/3D模式。使用模板匹配检测当前按钮状态并切换。

        返回是否真的点了切换：调用方据此判断手里那帧还能不能用。"""
        if screen is None:
            screen = self.adb.get_screenshot() if self.adb else None
        if screen is None:
            return False
        # 用 on/off 模板检测 2D 按钮状态
        import cv2, os
        def _match_btn(tpl_name, x, y, margin=28):
            tpl, tw, th = self._validate_template_roi(tpl_name, (0, 0, margin*2, margin*2), log_label=f"视角按钮{tpl_name}")
            if tpl is None:
                return 0.0
            sx = max(0, x - margin)
            sy = max(0, y - margin)
            sw = min(margin * 2, screen.shape[1] - sx)
            sh = min(margin * 2, screen.shape[0] - sy)
            if sw < tw or sh < th:
                return 0.0
            roi = screen[sy:sy+sh, sx:sx+sw]
            try:
                res = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)
                return float(cv2.minMaxLoc(res)[1])
            except Exception:
                return 0.0

        # 2D 按钮模板: 2D_on=深色=当前在2D模式, 2D_off=亮色=不在2D模式
        vx, vy = self.VIEW_2D_BTN
        score_2d_on = _match_btn('2D_on.png', vx, vy)
        score_2d_off = _match_btn('2D_off.png', vx, vy)
        is_2d = score_2d_on > score_2d_off and score_2d_on > 0.55

        if self.enable_2d_mode and not is_2d:
            self.log("🖥️ [视角] 当前为3D模式，切换至2D...")
            self._click_filter_point(vx, vy)
            return True
        if not self.enable_2d_mode and is_2d:
            self.log("🖥️ [视角] 当前为2D模式，切换至3D...")
            # 点击3D按钮
            v3x, v3y = self.VIEW_3D_BTN
            self._click_filter_point(v3x, v3y)
            return True
        return False

    def _color_diff(self, a, b):
        return sum(abs(int(a[i]) - int(b[i])) for i in range(3))

    def _pixel_mean(self, screen, x, y, r=2):
        """取 (x,y) 周边 (2r+1)² 的均值 BGR。单像素会被图标笔画、红色徽标、
        抗锯齿边缘带偏 —— 判"深色=展开 / 亮色=收起"时这一下就够把状态读反。"""
        try:
            h, w = screen.shape[:2]
            if not (0 <= x < w and 0 <= y < h):
                return None
            patch = screen[max(0, y - r):min(h, y + r + 1),
                           max(0, x - r):min(w, x + r + 1)].reshape(-1, 3)
            if patch.size == 0:
                return None
            return tuple(int(v) for v in patch.mean(axis=0))
        except Exception:
            return None

    def _is_pixel_light(self, screen, x, y):
        try:
            avg = self._pixel_mean(screen, x, y)
            if avg is None:
                return False
            return self._color_diff(avg, self.COLOR_LIGHT) < 80
        except Exception:
            return False

    def _is_pixel_dark(self, screen, x, y):
        try:
            avg = self._pixel_mean(screen, x, y)
            if avg is None:
                return False
            return self._color_diff(avg, self.COLOR_DARK) < 80
        except Exception:
            return False

    def _filter_menu_state(self, screen):
        """右侧筛选栏的展开状态：'open' / 'closed' / 'unknown'。

        以前只问"是不是深色"，两者都不是（被徽标盖住、动画中间态、栏子弹出到一半）
        就被当成"已展开"继续读按钮，于是对着收起的栏子盲点。"""
        mx, my = self.FILTER_MENU_BTN
        if self._is_pixel_dark(screen, mx, my):
            return 'open'
        if self._is_pixel_light(screen, mx, my):
            return 'closed'
        return 'unknown'

    def _is_tower_off(self, screen):
        """四个检测点全部为灰色才表示塔台关闭"""
        tb, tg, tr = self.TOWER_OFF_COLOR
        for (x, y) in self.TOWER_CHECK_POINTS:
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
        for (x, y) in self.TOWER_CHECK_POINTS:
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
        x, y = self.TOWER_CHECK_POINTS[slot_index]
        try:
            b, g, r = screen[y, x]
            return self._color_diff((b, g, r), (tb, tg, tr)) > 70
        except Exception:
            return False

    def _estimate_no_takeoff_strategy(self, screen):
        """基于像素检测（非 OCR）判断不起飞策略，避免 OCR 波动导致误判。
        返回: 'stand_only' 或 'landing_stand_cycle'
        
        策略规则：
        - 塔台全开(1-4号) → stand_only（只处理停机位待处理）
        - 仅4号塔台开启 → landing_stand_cycle（待降落↔停机坪轮切）
        - 塔台全部未开启 → landing_stand_cycle（降落↔停机坪轮切）
        - 其他部分开启 → stand_only"""
        if screen is None:
            # 无法截图时返回当前策略保持不变
            return self._no_takeoff_last_strategy
        if self._is_tower_all_open_by_pixels(screen):
            return 'stand_only'
        # 检测各控制器激活状态
        t4_active = self._is_tower_slot_active_by_pixels(screen, 3)
        t1_active = self._is_tower_slot_active_by_pixels(screen, 0)
        t2_active = self._is_tower_slot_active_by_pixels(screen, 1)
        t3_active = self._is_tower_slot_active_by_pixels(screen, 2)
        # 仅4号控制器激活 → 待降落/停机坪轮切
        if t4_active and not t1_active and not t2_active and not t3_active:
            return 'landing_stand_cycle'
        # 塔台全部未开启 → 降落/停机坪轮切（无塔台接管，需自行处理降落+停机位）
        if not t1_active and not t2_active and not t3_active and not t4_active:
            return 'landing_stand_cycle'
        return 'stand_only'

    def _is_tower_icon_visible(self, screen=None):
        """检测塔台图标是否可见（ROI 内匹配 tower.png）。给帧就不另截。"""
        if screen is None:
            return self.safe_locate('tower.png', confidence=0.8, region=self.TOWER_ICON_ROI) is not None
        return self._locate_on_screen('tower.png', screen, confidence=0.8,
                                      region=self.TOWER_ICON_ROI) is not None

    def _is_point_red(self, b, g, r):
        """检测点是否为红色（需延时）：R 主导，与绿/灰区分"""
        rb, rg, rr = self.TOWER_RED_BGR
        diff_red = self._color_diff((b, g, r), (rb, rg, rr))
        diff_green = self._color_diff((b, g, r), self.TOWER_GREEN_BGR)
        diff_gray = self._color_diff((b, g, r), self.TOWER_OFF_COLOR)
        return diff_red < 90 and diff_red <= diff_green and diff_red <= diff_gray

    # ─── 筛选按钮识图引擎 ────────────────────────────────

    def _filter_btn(self, key):
        for btn in self.FILTER_BUTTONS:
            if btn['key'] == key:
                return btn
        return None

    def _validate_template_roi(self, template_name, roi, log_label=""):
        """校验模板尺寸是否适配 ROI，返回 (tpl, tpl_w, tpl_h) 或 (None, 0, 0)。
        模板超过 ROI 时记录警告日志，便于排查匹配失败。
        使用 read_image_safe（np.fromfile+imdecode）替代 cv2.imread，支持中文路径。"""
        tpl_path = self.icon_path + template_name
        if not os.path.exists(tpl_path):
            if log_label:
                self.log(f"🔍 [模板] {log_label}: 文件不存在 {template_name}")
            return None, 0, 0
        tpl = read_image_safe(tpl_path)
        if tpl is None:
            if log_label:
                self.log(f"🔍 [模板] {log_label}: 无法读取 {template_name}")
            return None, 0, 0
        th, tw = tpl.shape[:2]
        x, y, rw, rh = roi
        rw = int(rw); rh = int(rh)
        if rw < tw or rh < th:
            if log_label:
                self.log(f"🔍 [模板] {log_label}: ROI({rw}×{rh}) < 模板({tw}×{th})，将无法匹配！")
            return None, tw, th
        return tpl, tw, th

    def _match_template_score(self, screen, template_name, roi):
        import cv2
        tpl, tw, th = self._validate_template_roi(template_name, roi, log_label=template_name)
        if tpl is None:
            return None
        x, y, w, h = roi
        x = max(0, int(x)); y = max(0, int(y))
        if y + h > screen.shape[0] or x + w > screen.shape[1]:
            return None
        search = screen[y:y + h, x:x + w]
        if search.shape[0] < tpl.shape[0] or search.shape[1] < tpl.shape[1]:
            self.log(f"🔍 [模板] {template_name}: 截图ROI({search.shape[1]}×{search.shape[0]}) < 模板({tw}×{th})，边界裁剪导致无法匹配")
            return None
        try:
            res = cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, _ = cv2.minMaxLoc(res)
            return float(max_val)
        except Exception:
            return None

    def _detect_filter_button_state(self, screen, btn):
        """用 on/off 模板比对一个按钮的选中状态，返回 True=选中, False=未选中, None=无法判断"""
        cx, cy = btn['click']
        margin = 36  # 扩大搜索范围提高匹配鲁棒性
        roi = (cx - margin, cy - margin, margin * 2, margin * 2)
        score_on = self._match_template_score(screen, btn['tpl_on'], roi)
        score_off = self._match_template_score(screen, btn['tpl_off'], roi)
        if score_on is not None or score_off is not None:
            # 原来这里是"on>=off 就算选中；off 只比 on 高一点点也算选中"——偏向 ON。
            # 实测右栏收起或被遮挡时两张模板都只有 0.2~0.4，旧判据会把四个按钮全报成
            # ON，于是 mode1/mode2 都"不满足"，引擎就照固定坐标盲点 8 轮且不打一行日志。
            # 真机正常帧的分差是 0.60~0.77，这两道闸只拦得住"确实读不出"的情况。
            on = 0.0 if score_on is None else score_on
            off = 0.0 if score_off is None else score_off
            if max(on, off) < self.FILTER_MIN_SCORE:
                return None       # 两张都不像：栏子收着/被盖住，不许猜成"已选中"
            if abs(on - off) <= self.FILTER_MIN_GAP:
                return None       # 分差太小：分不清，交给调用方决定（不盲点）
            return on > off
        # ── 模板缺失/匹配失败 → 像素回退 ──
        # 深色圆底=选中(on), 亮色圆底=未选中(off)
        # 取 5×5 邻域均值提高抗锯齿能力
        h, w = screen.shape[:2]
        if cx >= w or cy >= h:
            return None
        samples = []
        for ox in (-2, -1, 0, 1, 2):
            for oy in (-2, -1, 0, 1, 2):
                nx, ny = cx + ox, cy + oy
                if 0 <= nx < w and 0 <= ny < h:
                    px = screen[ny, nx]
                    if len(px) >= 3:
                        b, g, r = int(px[0]), int(px[1]), int(px[2])
                    else:
                        b = g = r = int(px[0])
                    samples.append((b, g, r))
        if not samples:
            return None
        avg_b = sum(s[0] for s in samples) / len(samples)
        avg_g = sum(s[1] for s in samples) / len(samples)
        avg_r = sum(s[2] for s in samples) / len(samples)
        # 与亮色/深色参考值比较
        # COLOR_LIGHT=(203,191,179) BGR → 亮灰圆底 → 未选中(off)
        # COLOR_DARK=(101,85,70) BGR   → 深灰圆底 → 选中(on)
        diff_light = abs(avg_b - self.COLOR_LIGHT[0]) + abs(avg_g - self.COLOR_LIGHT[1]) + abs(avg_r - self.COLOR_LIGHT[2])
        diff_dark  = abs(avg_b - self.COLOR_DARK[0])  + abs(avg_g - self.COLOR_DARK[1])  + abs(avg_r - self.COLOR_DARK[2])
        # 放宽颜色容差以提高低画质下的识别率
        if diff_dark < diff_light and diff_dark < 100:
            return True   # 接近深色 → 已选中(on)
        if diff_light < diff_dark and diff_light < 100:
            return False  # 接近亮色 → 未选中(off)
        return None       # 无法判断，不操作

    def _detect_filter_state(self, screen):
        """返回所有按钮的当前状态 dict: {key: True/False/None}"""
        state = {}
        for btn in self.FILTER_BUTTONS:
            state[btn['key']] = self._detect_filter_button_state(screen, btn)
        return state

    def _filter_state_matches(self, state, expected):
        """检查实际状态是否匹配期望状态"""
        for key, want_selected in expected.items():
            current = state.get(key)
            if current is None:
                return False
            if current != want_selected:
                return False
        return True

    def _filter_buttons_read(self, screen):
        """读四个筛选按钮，返回 (状态 dict, 读不出的键名列表)。"""
        state = self._detect_filter_state(screen)
        return state, [btn['key'] for btn in self.FILTER_BUTTONS
                       if state.get(btn['key']) is None]

    def _filter_rail_visible(self, screen):
        """右栏在不在画面上：四个里只要读得出一个，就不可能处于收起状态。

        顺序倒过来说话的依据：右栏收起时那四个按钮压根不在画面上、必然全读不出，所以
        「读不读得出」本身就是栏子展开没有的可靠证据，比右上角那一个像素强。那个像素
        会被徽标和展开动画盖住，误判成"收起"时点下去的那一下正好把已展开的栏关掉。"""
        return len(self._filter_buttons_read(screen)[1]) < len(self.FILTER_BUTTONS)

    def _ensure_filter_menu_open(self, screen=None):
        """确保筛选栏可用，返回可用的那一帧。

        先读四个按钮：读得出就说明栏子是展开的，右上角那个图标看都不看；四个都读不出
        才去判图标收没收起。第一轮优先用调用方给的那帧，省掉一次截图。"""
        frame = screen
        for _ in range(6):
            if frame is None:
                frame = self.adb.get_screenshot()
            screen = frame
            if screen is None:
                return None
            if self._filter_rail_visible(screen):
                return screen
            mx, my = self.FILTER_MENU_BTN
            if self._filter_menu_state(screen) == 'open':
                # 图标说展开了却一个按钮都读不出：栏子被盖住了，再点图标只会把它关掉
                return screen
            self._click_filter_point(mx, my)
            self.sleep(0.18)
            frame = None          # 点过之后画面变了，下一轮必须重截
        return self.adb.get_screenshot()

    def _filter_scores_line(self, screen):
        """把四个按钮的 on/off 分数拼成一行，给失败日志用（读不出的原因要看得出来）。"""
        parts = []
        for btn in self.FILTER_BUTTONS:
            cx, cy = btn['click']
            on = self._match_template_score(screen, btn['tpl_on'], (cx - 36, cy - 36, 72, 72))
            off = self._match_template_score(screen, btn['tpl_off'], (cx - 36, cy - 36, 72, 72))
            parts.append("%s on=%s/off=%s" % (
                btn['key'], "—" if on is None else "%.2f" % on,
                "—" if off is None else "%.2f" % off))
        return " ".join(parts)

    def _apply_filter_state(self, expected_state, max_rounds=8):
        """循环把筛选栏修正到目标状态：先读四个按钮，四个都读不出才去管右上角图标。

        以前反过来：每轮先看图标判展开没有。可那个像素会被徽标/动画中间态盖住，误判
        成"收起"时点下去的那一下，正好把已经展开的栏关掉 —— 越修越坏。按钮读得出的
        时候栏子必然展开，这时图标判断纯属多余。

        再往前还有两处会"看起来没反应"：判据偏向 ON（见 _detect_filter_button_state），
        右栏收起时四个按钮全被读成选中，于是照着固定坐标连点 8 轮点在空处；以及判成
        "无法判断"时直接 continue 跳过，最后一句日志都不留。"""
        mx, my = self.FILTER_MENU_BTN
        unknown_menu_clicks = 0
        for _ in range(max_rounds):
            screen = self.adb.get_screenshot()
            if screen is None:
                return
            state, unread = self._filter_buttons_read(screen)
            if len(unread) < len(self.FILTER_BUTTONS):
                # 至少读得出一个 = 栏子必然展开，图标不用看；读不出的那几格这轮跳过
                wrong = [btn for btn in self.FILTER_BUTTONS
                         if expected_state.get(btn['key']) is not None
                         and state[btn['key']] is not None
                         and state[btn['key']] != expected_state[btn['key']]]
                if not wrong:
                    if unread:
                        self.log("🔬 [筛选] %s 读不出选中状态（右栏被遮挡或模板不认），不盲点：%s"
                                 % ("、".join(unread), self._filter_scores_line(screen)))
                    return
                self._click_filter_point(*wrong[0]['click'])
                self.sleep(0.12)
                continue
            # 四个都读不出：这时候才需要右上角图标来分辨栏子是收起还是被盖住
            if self._filter_menu_state(screen) == 'open':
                self.log("🔬 [筛选] 四个按钮都读不出选中状态（图标是展开的，右栏多半被盖住），"
                         "不盲点：%s" % self._filter_scores_line(screen))
                return
            # 连"展开没有"都读不出：点一下试试，两次还不行就报出来收手 ——
            # 再往下就是对着收起的栏子按固定坐标盲点。
            unknown_menu_clicks += 1
            if unknown_menu_clicks > 2:
                self.log("🔬 [筛选] 读不出右侧栏是否展开（菜单点 (%d,%d) 既不像展开也不像收起），"
                         "本轮不动筛选" % (mx, my))
                return
            self._click_filter_point(mx, my)
            self.sleep(0.18)

    def _matches_filter_mode3(self, screen):
        """不起飞模式：菜单深色、待处理选中、离港不选，进港/机场内有且仅有一个选中"""
        mx, my = self.FILTER_MENU_BTN
        if not self._is_pixel_dark(screen, mx, my):
            return False
        state = self._detect_filter_state(screen)
        if state.get('pending') != True:
            return False
        if state.get('departure') != False:
            return False
        a = state.get('arrival')
        b = state.get('ground')
        if a is None or b is None:
            return False
        return (a and not b) or (not a and b)

    def _get_mode3_side(self, screen):
        """返回不起飞模式的当前侧：'landing' 或 'stand'，无法判断返回 None"""
        state = self._detect_filter_state(screen)
        a = state.get('arrival')
        b = state.get('ground')
        if a and not b:
            return 'landing'
        if b and not a:
            return 'stand'
        return None

    # ── 不起飞模式策略（带稳定性保护） ──

    def _get_no_takeoff_strategy(self):
        """获取不起飞策略（带稳定性保护，防止像素/OCR瞬时波动导致误判）。
        稳定条件：新策略需连续出现 _stable_needed 次才确认切换，
        且 landing_stand_cycle → stand_only 的退出需要更严格的确认次数。"""
        screen = self.adb.get_screenshot() if self.adb else None
        new_strategy = self._estimate_no_takeoff_strategy(screen)

        if new_strategy == self._no_takeoff_last_strategy:
            self._no_takeoff_strategy_stable_count += 1
        else:
            # 从 landing_stand_cycle 退出需要更多确认（防止 OCR/像素波动）
            if self._no_takeoff_last_strategy == 'landing_stand_cycle':
                self._no_takeoff_strategy_stable_count += 1
                # 需要 8 次连续不一致才退出（约 2 秒）
                if self._no_takeoff_strategy_stable_count >= 8:
                    self._no_takeoff_last_strategy = new_strategy
                    self._no_takeoff_strategy_stable_count = 0
                    self.log(f"📋 [不起飞] 策略变更: landing_stand_cycle → {new_strategy}")
            else:
                # 新策略与当前不同（如 stand_only → landing_stand_cycle），累加计数
                # 注意：必须用 += 而非 =，因为 last_strategy 尚未改变，每次都会进入此分支
                self._no_takeoff_strategy_stable_count += 1

        # 进入 landing_stand_cycle 需要常规稳定性确认（连续3次）
        if (new_strategy != self._no_takeoff_last_strategy and
            self._no_takeoff_last_strategy != 'landing_stand_cycle' and
            self._no_takeoff_strategy_stable_count >= self._no_takeoff_strategy_stable_needed):
            self._no_takeoff_last_strategy = new_strategy
            self._no_takeoff_strategy_stable_count = 0
            self.log(f"📋 [不起飞] 策略变更: → {new_strategy}")
            # 刚进入 landing_stand_cycle 时立即安排第一次轮切，避免等满一个完整周期
            if new_strategy == 'landing_stand_cycle':
                self._no_takeoff_cycle_next_switch_time = time.time() + self._no_takeoff_switch_interval
                self.log(f"📋 [不起飞] 进入轮切模式，{self._no_takeoff_switch_interval:g}s 后首次切换")

        return self._no_takeoff_last_strategy

    def _toggle_no_takeoff_cycle_side(self, reason="定时切换"):
        """在 landing/stand 之间切换不起飞模式的轮切方向。"""
        old = self._no_takeoff_cycle_side
        self._no_takeoff_cycle_side = 'stand' if old == 'landing' else 'landing'
        self._no_takeoff_cycle_next_switch_time = time.time() + self._no_takeoff_switch_interval
        self.log(f"📋 [不起飞] {reason}，{old} → {self._no_takeoff_cycle_side}")

    def _do_no_takeoff_small_logout(self):
        """不起飞模式小退：换机场 → 重进游戏 → 恢复处理。
        流程：点击主界面 → 换机场 → 等待 → 点击开始 → 等待主界面 → 重检测塔台/筛选。"""
        self._check_running()
        loc = self.safe_locate('main_interface.png', region=self.REGION_MAIN_ANCHOR, confidence=0.8)
        if not loc:
            self.log("📋 [小退] 未找到主界面按钮，跳过")
            return
        self.adb.click(loc[0], loc[1], random_offset=8)
        self.sleep(0.6)
        # 「切换/更改机场」两种文案都认，见 AIRPORT_MENU_BUTTONS
        if self._click_airport_menu() is None:
            self.log("📋 [小退] 菜单里没找到「切换/更改机场」，跳过")
            return
        self.sleep(4.0)
        # 等待 first_start_2 按钮（最多30s）
        t0 = time.time()
        while time.time() - t0 < 30.0:
            self._check_running()
            if self.find_and_click('first_start_2.png', wait=0.3):
                break
            self.sleep(0.3)
        self.sleep(10.0)
        # 等待主界面出现（最多90s）
        wait_main = time.time()
        while time.time() - wait_main < 90.0:
            self._check_running()
            if self.safe_locate('main_interface.png', region=self.REGION_MAIN_ANCHOR, confidence=0.8):
                self.log("📋 [小退] 已返回主界面")
                self.sleep(0.5)
                try:
                    self._init_tower_countdown()
                except StopSignal:
                    raise
                except Exception as e:
                    self.log(f"🗼 [塔台] ⚠️ 小退后重检测失败: {e}")
                self._periodic_15s_check(force_initial_filter_check=True)
                return
            self.sleep(0.6)
        self.log("📋 [小退] 90s 内未检测到主界面，由后续流程处理")

    def _schedule_no_takeoff_auto_logout(self):
        self._no_takeoff_auto_logout_next_time = time.time() + self._no_takeoff_auto_logout_interval * 60.0

    def _schedule_standalone_logout(self):
        self._standalone_logout_next_time = time.time() + self._standalone_logout_interval * 60.0

    def _force_switch_filter_mode1(self):
        """强制切换至模式1（仅待处理）- 识图版"""
        if not self.safe_locate('main_interface.png', region=self.REGION_MAIN_ANCHOR, confidence=0.8):
            return
        screen = self._ensure_filter_menu_open()
        if screen is None:
            return
        state = self._detect_filter_state(screen)
        mode1 = self.FILTER_MODE_STATES['mode1']
        if self._filter_state_matches(state, mode1):
            return
        self.log("📋 [筛选] 强制切换至模式1(仅待处理)...")
        self._apply_filter_state(mode1)

    def _click_filter_point(self, x, y):
        self.adb.click(x, y, random_offset=10)

    # ─── 分辨率自适应工具 ────────────────────────────────
    def _get_raw_resolution(self):
        """获取设备实际分辨率 (宽, 高)，无数据时回退到 1600×900。"""
        if self.adb is None:
            return REF_WIDTH, REF_HEIGHT
        rw = int(getattr(self.adb, '_raw_screen_w', 0) or REF_WIDTH)
        rh = int(getattr(self.adb, '_raw_screen_h', 0) or REF_HEIGHT)
        return rw, rh

    def _scale_to_device(self, ref_x, ref_y):
        """将 1600×900 参考坐标映射到设备物理坐标（绕过 logical→device 二次缩放）。"""
        rw, rh = self._get_raw_resolution()
        return int(ref_x * rw / REF_WIDTH), int(ref_y * rh / REF_HEIGHT)

    def _scale_to_logical(self, ref_x, ref_y):
        """保持归一化空间坐标不变（截图已归一化为 1600×900）。"""
        return ref_x, ref_y

    # ─── 右侧类别栏切换（先点后验：保证至少点击一次，再像素验证重试）──────

    def _click_category(self, cat, debug_label, want_selected=None):
        """点击右侧类别栏按钮。
        
        核心思路（修复"显示已切换但实际未点击"的问题）：
        - 不预判按钮状态（像素可能误判），始终至少点击一次
        - 点击后截图验证，不在目标状态则重试（最多 5 次）
        - want_selected: True=选中, False=取消, None=仅点击不验证
        """
        # ── 1. 定位按钮（归一化 1600×900 空间）──
        click_x, click_y = None, None
        # 优先使用 icon_on（深灰选中态，模板匹配对比度更高），回退兼容旧 icon 字段
        icon_name = cat.get("icon_on", "") or cat.get("icon", "")
        if icon_name:
            icon_path = self.icon_path + icon_name
            if os.path.exists(icon_path):
                screen = self.adb.get_screenshot()
                if screen is not None:
                    sx, sy, sw, sh = SIDEBAR_SEARCH_ROI
                    if screen.shape[0] >= sy + sh and screen.shape[1] >= sx + sw:
                        roi = screen[sy:sy+sh, sx:sx+sw]
                        result = self.adb.locate_image(icon_path, confidence=0.65, screen_image=roi)
                        if result:
                            click_x, click_y = result[0] + sx, result[1] + sy

        if click_x is None:
            fb = cat.get("fallback_pos")
            if fb:
                click_x, click_y = fb[0], fb[1]

        if click_x is None:
            self.log(f"📂 [类别] ⚠️ {debug_label}：无法定位按钮")
            return False

        dev_click_x, dev_click_y = self._scale_to_device(click_x, click_y)
        rw, rh = self._get_raw_resolution()

        # ── 2. 仅点击模式 ──
        if want_selected is None:
            self.adb._adb_click_fallback(dev_click_x, dev_click_y)
            self.sleep(0.2)
            return True

        # ── 3. 先点后验模式（点击前后像素差值对比，不依赖特定颜色）──
        verify_pos = cat.get("verify_pos")
        if verify_pos and len(verify_pos) == 2:
            vx, vy = verify_pos[0], verify_pos[1]
        else:
            vx, vy = click_x, click_y

        for attempt in range(3):
            # ====== 取点击前像素 ======
            screen_before = self.adb.get_screenshot()
            if screen_before is None:
                break
            try:
                b1, g1, r1 = screen_before[vy, vx]
            except (IndexError, Exception):
                break

            # ====== 点击 ======
            self.adb._adb_click_fallback(dev_click_x, dev_click_y)
            self.sleep(0.2)

            # ====== 取点击后像素 ======
            screen_after = self.adb.get_screenshot()
            if screen_after is None:
                continue
            try:
                b2, g2, r2 = screen_after[vy, vx]
            except (IndexError, Exception):
                continue

            # ====== 计算像素变化量 ======
            delta = abs(int(b1) - int(b2)) + abs(int(g1) - int(g2)) + abs(int(r1) - int(r2))

            if delta > 40:
                self.log(f"📂 [类别] ✓ {debug_label}：第{attempt+1}次点击生效 "
                         f"Δ={delta} device=({dev_click_x},{dev_click_y})")
                return True

            self.log(f"📂 [类别] 🔘 {debug_label}：第{attempt+1}次点击像素无变化 "
                     f"Δ={delta} device=({dev_click_x},{dev_click_y}) res={rw}×{rh}")

        # 3 次重试后仍无变化 — 可能 verify_pos 位置不佳，但点击已发送，信任设备
        self.log(f"📂 [类别] ✓ {debug_label}：已点击（像素验证不稳定但操作已执行）")
        return True

    def _switch_to_category(self, category_index):
        """互斥切换右侧类别栏按钮。
        - category_index = -1 → 点击当前选中类别以取消选择（恢复显示全部飞机）
        - category_index >= 0 → 选中对应类别（游戏内类别为互斥切换，无需手动取消旧类别）
        """
        # ── 全部模式：点击当前选中类别以取消 ──
        if category_index < 0 or category_index >= len(SIDEBAR_CATEGORIES):
            old_idx = self._current_category_index
            if old_idx >= 0 and old_idx < len(SIDEBAR_CATEGORIES):
                old_cat = SIDEBAR_CATEGORIES[old_idx]
                # 点击已选中的类别按钮 → 取消选中 → 游戏恢复显示全部飞机
                self._click_category(old_cat, f"取消 {old_cat['label']}", want_selected=False)
            self._current_category_index = -1
            self.log("📂 [类别] 🔘 取消当前类别，恢复「全部待处理」")
            return

        # ── 选中目标类别 ──
        cat = SIDEBAR_CATEGORIES[category_index]
        self._click_category(cat, f"选中 {cat['label']}", want_selected=True)
        self.sleep(0.1)
        self._current_category_index = category_index

    def _cycle_to_next_category(self):
        """轮换到下一个已启用的类别。返回 (category_index, label)，-1 表示无可用类别。"""
        enabled = [i for i, c in enumerate(SIDEBAR_CATEGORIES) if self.category_selection.get(c["key"], False)]
        if not enabled:
            self._current_category_index = -1
            return -1, "无"

        # 仅 1 个类别 → 确保选中即可，无需轮换
        if len(enabled) == 1:
            only_idx = enabled[0]
            if self._current_category_index != only_idx:
                self._switch_to_category(only_idx)
            label = SIDEBAR_CATEGORIES[only_idx]["label"]
            return only_idx, label

        # 找到当前索引在 enabled 列表中的位置，取下一个
        try:
            cur_pos = enabled.index(self._current_category_index) if self._current_category_index in enabled else -1
        except ValueError:
            cur_pos = -1
        next_pos = (cur_pos + 1) % len(enabled)
        next_index = enabled[next_pos]
        self._switch_to_category(next_index)
        label = SIDEBAR_CATEGORIES[next_index]["label"]
        return next_index, label

    def _main_anchor_on(self, screen=None):
        """主界面锚点是否可见。给了帧就在这帧上判，不另截图。"""
        if screen is None:
            return self.safe_locate('main_interface.png', region=self.REGION_MAIN_ANCHOR,
                                    confidence=0.8)
        return self._locate_on_screen('main_interface.png', screen, confidence=0.8,
                                      region=self.REGION_MAIN_ANCHOR)

    def _airport_identity_check(self, frame):
        """每 30s 认一次主界面徽章三字码，和当前档不同就交给桥切档。

        三条"不做"比"做"更要紧：

        * **认不出来不切** —— 切错档等于把另一个机场的覆盖键打到正在跑的架次上，
          而读错一次只要等下一拍。判据是形状（3 个大写字母），不是置信度。
        * **暂停中不切** —— 用户按暂停就是要一切停在原样，这时改配置是最坏时机。
        * **没有桥不切** —— `airport_callback` 为 None（裸跑/单测）时只更新缓存，
          一个文件都不碰。

        落盘与逐键 apply 全在桥里（它才拿得住 config 的路径），这里只负责"发现了什么"
        和"把结果说给人听"。日志行不带 ⚠️/超时 —— 那两个串会喂防卡死计数。
        """
        now = time.time()
        if now < self._next_airport_check:
            return
        self._next_airport_check = now + self.AIRPORT_CHECK_SEC
        if self.paused or not self.running:
            return
        # 没装模型/没 onnxruntime 的机器要完全静默 —— 不然每 30s 就是一行
        # "读到 '' conf 0.00"，把那台机器的日志刷成噪声，而它其实什么都没坏。
        if self.textocr.available() is False:
            return
        if frame is None:
            if self.adb is None:
                return
            # 锚点那一步可能自己截了帧又丢了；这里补一张，30s 一次不心疼
            frame = self.adb.get_screenshot()
            if frame is None:
                return
        code, conf, raw = read_airport(self.textocr, frame, self.REGION_AIRPORT_CODE)
        if not code:
            self.log("🔬 [机场] 三字码没认出来（读到 %r conf %.2f），保持 %s 档"
                     % (raw, conf, self.airport_current or "无档"))
            return
        prev = self.airport_current
        if code == prev:
            return
        self.airport_current = code
        if self.airport_callback is None:
            return
        try:
            r = self.airport_callback(code, prev) or {}
        except Exception as e:
            self.log("🔬 [机场] 切档没做成（%s: %s），下次再试"
                     % (type(e).__name__, e))
            return
        if r.get("error"):
            self.log("🔬 [机场] 切到 %s 失败：%s" % (code, r["error"]))
            return
        applied = r.get("applied") or []
        self.log("🛫 [机场档] 已切到 %s（%s→%s）覆盖 %d 键"
                 % (code, r.get("prev_note") or prev or "无档",
                    r.get("note") or code, len(applied)))
        for k in (r.get("needs_restart") or []):
            self.log("🛫 [机场档] %s 只在启动时读，重启脚本后才生效" % k)
        for k in (r.get("refused") or []):
            self.log("🔬 [机场档] %s 不在可覆盖键白名单里，这一档里它被跳过" % k)
        for k, e in sorted((r.get("errors") or {}).items()):
            self.log("🔬 [机场档] %s 没打上去：%s" % (k, e))

    def _probe_template_score(self, image_name):
        """截一帧新图，报某个模板的最高分与中心（不管过没过阈值）。

        存在的理由：切换失败原先只留一句"没点到"，是模板不认还是菜单没开，
        两者处置完全不同，光看文字分不出来。"""
        screen = self.adb.get_screenshot()
        if screen is None:
            return None, None
        path = self.icon_path + image_name
        roi = self.ICON_ROIS.get(image_name)
        if roi:
            x, y, w, h = roi
            if y + h <= screen.shape[0] and x + w <= screen.shape[1]:
                screen = screen[y:y + h, x:x + w]
        score, center = self.adb.locate_image_scored(path, confidence=0.0, screen_image=screen)
        if score is None or center is None:
            return None, None
        return float(score), center

    def _airport_open_select_page(self):
        """主界面 → 汉堡菜单 → 「更改机场」→ 选择页。成不成都如实报，失败要带分数。"""
        loc = self.safe_locate('main_interface.png', region=self.REGION_MAIN_ANCHOR,
                               confidence=0.8)
        if not loc:
            score, _c = self._probe_template_score('main_interface.png')
            self.log("🔬 [轮转] 现在不在主界面，这次不切（入口模板最高分 %s）"
                     % ("读不出" if score is None else "%.2f" % score))
            return False
        self.adb.click(loc[0], loc[1], random_offset=8)
        self.sleep(0.6)
        if self._click_airport_menu() is not None:
            self.sleep(4.0)              # findings §2：4s 后即为选择页
            return True
        parts = []
        for name in self.AIRPORT_MENU_BUTTONS:
            score, center = self._probe_template_score(name)
            parts.append("%s=%s%s" % (name, "读不出" if score is None else "%.2f" % score,
                                      "" if center is None else "@(%d,%d)" % center))
        self.log("🔬 [轮转] 菜单里没点到「切换/更改机场」，这次不切（入口点 (%d,%d)；"
                 "阈值 0.75；%s）" % (loc[0], loc[1], "，".join(parts)))
        return False

    def _rotation_paused_out(self, where):
        """切换路上碰上暂停就收手并按"这一没做成"报出去。

        用户按暂停要的是"一切停在原样"，硬把剩下的点击做完等于替他决定；停止则不归
        这里管 —— `_check_running` 会把 StopSignal 一路抛上去。
        """
        if not self.paused:
            return False
        self.log("🔬 [轮转] 暂停中，%s 就此打住" % where)
        return True

    def _airport_list_to_top(self):
        """把列表推回顶部。返回有没有确认到顶（没确认也照样往下找）。

        为什么非要先回顶：滚动位置**跨页保留**（findings §3）—— 上一次滑到哪，
        这一次就从哪开始。只往下滚的话，目标在第 0 条（INN）而视口停在尾巴上就永远
        找不到它。真机第一次跑就是这么空的：2026-10-18 视口在底、读到的是
        `BKK MSY GRU HKG ZRH CNN`，而 INN 在顶上。
        """
        last = None
        for _ in range(self.AIRPORT_LIST_MAX_PAGES):
            self._check_running()
            if self._rotation_paused_out("回列表顶部"):
                return False
            codes = read_list_codes(self.textocr, self.adb.get_screenshot())
            sig = tuple(c for c, _t, _b, _f in codes)
            if last is not None and sig and sig == last:
                return True          # 一模一样 = 已经推不动了 = 在顶上
            last = sig
            self.adb.swipe(*SCROLL_BACK)
            self.sleep(0.8)
        self.log("🔬 [轮转] 列表顶部没确认上（滚了 %d 次），照样往下找一遍"
                 % self.AIRPORT_LIST_MAX_PAGES)
        return False

    def _airport_list_seek(self, target):
        """先回顶、再逐屏往下找 target 那一行，返回卡心 y；滚遍各屏都没有就 None。"""
        self._airport_list_to_top()
        seen = []
        for _page in range(self.AIRPORT_LIST_MAX_PAGES):
            self._check_running()
            if self._rotation_paused_out("找列表"):
                return None
            screen = self.adb.get_screenshot()
            codes = read_list_codes(self.textocr, screen)
            sig = tuple(c for c, _t, _b, _f in codes)
            y = find_list_row(codes, target)
            if y is not None:
                return y
            if sig:
                if sig in seen:
                    return None      # 这一屏和之前某屏一字不差 = 列表没再动（到底了）
                seen.append(sig)
            self.adb.swipe(*SCROLL_FORWARD)
            self.sleep(0.8)
        return None

    def _airport_go_home(self):
        """切换半路收场时用：回到主界面，且**不换机场**。

        留在选择页上不是"什么都没发生" —— 防卡死 28s 就会自己点 back，而选择页的
        back 落到的是 WoA 标题页（findings §2），主界面得再点一次标题页「开始」才进得来。
        所以回家这条路要自己走完：back → 标题页 → 「开始」 → 等主界面。
        """
        if not self.wait_and_click(AIRPORT_BACK_TPL, timeout=1.5, click_wait=0.6,
                                   random_offset=2):
            self.log("🔬 [轮转] 收场时没找到返回箭头，交回主循环")
            return False
        if self.paused or not self.running:
            self.log("🔬 [轮转] 收场路上被按停，停在标题页等主循环接管")
            return False
        pos = self._wait_for_template('game_start.png', AIRPORT_TITLE_START_ROI, 30.0)
        if pos is None:
            self.log("🔬 [轮转] 点完返回没到标题页，交回主循环")
            return False
        self.adb.click(pos[0], pos[1], random_offset=6)
        if self._wait_for_template('main_interface.png', self.REGION_MAIN_ANCHOR,
                                   90.0) is None:
            self.log("🔬 [轮转] 从标题页进场 90s 内没到主界面，交回主循环")
            return False
        self.log("🔬 [轮转] 已退回主界面（这一趟没换机场）")
        return True

    def _airport_selected(self, target):
        """点完卡片后读左栏大字，确认真的选中了 target —— 点「开始」之前的那道闸。

        不确认就点下去的代价是一次 6~30s 的进场加载加一次错的机场（findings §5.4 方差
        这么大，重来一遍就是两三分钟）；读一次左栏只要几十毫秒。
        """
        if self._rotation_paused_out("确认选中"):
            return False
        code, conf = read_left_card(self.textocr, self.adb.get_screenshot())
        if code == target:
            return True
        self.log("🔬 [轮转] 左栏读到 %r（conf %.2f），不是 %s，不点「开始」"
                 % (code, conf, target))
        return False

    def _airport_click_start(self, card_y):
        """点选择页的黄色「开始」。左卡片会自己收起，所以量到就得在同一步里点掉。"""
        for _ in range(self.AIRPORT_START_TRIES):
            self._check_running()
            if self._rotation_paused_out("点「开始」"):
                return False
            pos = self._locate_on_screen('first_start_2.png', self.adb.get_screenshot(),
                                         confidence=0.8, region=self.AIRPORT_START_ROI)
            if pos:
                self.adb.click(pos[0], pos[1], random_offset=4)
                return True
            # 黄块没了 = 左卡片收起来了；重新点列表里那一行把它唤回来再量。
            # findings §8 那两次"提交失败"就是跨命令复用了上一次量到的坐标。
            self.adb.click(LIST_TAP_X, card_y, random_offset=4)
            self.sleep(0.6)
        self.log("🔬 [轮转] 三次都没能点到「开始」，这次不切")
        return False

    # 游戏在某个版本把这条菜单从「更改机场」改成了「切换机场」。只认老文案时实测最高分
    # 0.606（只对上「机场」两个字），过不了 0.75 阈值，于是轮转与小退都点不动这条菜单
    # —— 2026-11-01 真机实测。两种都留：新文案在前，老客户端仍然认得出来。
    AIRPORT_MENU_BUTTONS = ("change_airport_v2.png", "change_airport.png")

    def _click_airport_menu(self, tries=5, gap=0.25):
        """在展开的菜单里找「切换/更改机场」并点它，返回命中的模板名；没命中返回 None。

        菜单是动画展开的（findings §2：等 1.5s 就去点固定坐标 (1039,312) 会打到下面那颗
        「游戏设置」，整块还在往下滑），所以做有界重试，靠模板匹配自己判断"到位才命中"。"""
        for _ in range(tries):
            self._check_running()
            frame = self.adb.get_screenshot_cached(max_age_ms=40)
            for name in self.AIRPORT_MENU_BUTTONS:
                if self.find_and_click(name, confidence=0.75, wait=0, screen=frame):
                    return name
            self.sleep(gap)
        return None

    def _switch_airport_once(self, target):
        """走一遍完整切换：进选择页 → 找到并点中 target → 进场 → 用徽章确认。"""
        if self.textocr.available() is False:
            self.log("🔬 [轮转] 这台机器没装 OCR，认不出也确认不了，轮转不动作")
            return False
        if not self._airport_open_select_page():
            return False
        card_y = self._airport_list_seek(target)
        if card_y is None:
            self.log("🔬 [轮转] 列表里没找到 %s（最多滚 %d 屏）"
                     % (target, self.AIRPORT_LIST_MAX_PAGES))
            self._airport_go_home()
            return False
        self.adb.click(LIST_TAP_X, card_y, random_offset=4)
        self.sleep(0.8)
        if not self._airport_selected(target):
            self._airport_go_home()
            return False
        if not self._airport_click_start(card_y):
            self._airport_go_home()
            return False
        if self._wait_for_template('main_interface.png', self.REGION_MAIN_ANCHOR,
                                   90.0) is None:
            # _wait_for_template 两种 None：真等满了 90s，和中途被暂停打断。
            # 先分掉后者，否则日志会说"没回主界面"而其实是用户按了暂停。
            # 也不写「超时」两个字 —— 那会喂防卡死计数并真去点 back/cancel。
            if self._rotation_paused_out("等回主界面"):
                return False
            self.log("🔬 [轮转] 点了「开始」但 90s 内没回主界面，交回主循环")
            return False
        self.sleep(1.0)
        frame = self.adb.get_screenshot()
        self._next_airport_check = 0.0
        # 认徽章这一步同时负责把机场配置档切过去（T7 那条路），这里不另开一份逻辑。
        # 确认只认徽章：加载页的背景是随机机场实景，拿它当证据会读出一个跟目标无关的
        # 机场名（findings §5.3）。
        self._airport_identity_check(frame)
        if self.airport_current == target:
            return True
        self.log("🔬 [轮转] 进场后徽章是 %s，不是 %s"
                 % (self.airport_current or "没认出来", target))
        return False

    def _switch_airport(self, target, attempts=2):
        """把当前机场换成 target。返回值是"主界面徽章真读到了 target"。

        规格给的是"确认失败重试 1 次"：两次都是完整重走一遍（不是只重点一次「开始」），
        因为失败大多出在点卡片那一步，重走一遍的成本比诊断便宜。
        """
        for attempt in range(1, attempts + 1):
            if attempt > 1:
                self.log("🛫 [轮转] 重试一次切到 %s" % target)
            if self._switch_airport_once(target):
                return True
            if not self.running or self.paused:
                return False
        return False

    def _airport_rotation_check(self):
        """到点就把 bot 换到下一段机场。只在主界面锚点命中的那一帧之后才问。

        为什么挂在 _periodic_15s_check 里而不是另开一个定时线程：轮转的前提是"现在
        走得开"，而只有主界面锚点说了算 —— 正在过场或加载时切，等于把一次 30s 的进场
        插进另一段进场里。切换一启动画面就换了，所以这里刻意不把 caller 那帧传下去，
        每一步都自己重新截帧。
        """
        plan = self.airport_rotation_plan
        if not plan.active or self.paused or not self.running:
            return
        now = time.time()
        target = plan.due(now, paused=self.paused, current=self.airport_current)
        if not target:
            return
        prev = self.airport_current
        ran = plan.elapsed_min(now)        # finish 之后就拿不到了
        idx = plan.index_of(target)
        ok = False
        try:
            ok = self._switch_airport(target)
        except StopSignal:
            plan.finish(time.time(), False, target)
            raise
        except Exception as e:
            self.log("🔬 [轮转] 切换出了点意外（%s: %s），跳过本段"
                     % (type(e).__name__, e))
        plan.finish(time.time(), ok, target)
        self.log("🛫 [轮转] 第 %s 段 %s→%s，上一段实跑 %s 分钟，%s"
                 % ("?" if idx is None else idx + 1, prev or "无档", target,
                    "未知" if ran is None else "%.1f" % ran,
                    "已确认" if ok else "没确认上"))
        if ok:
            # 刚确认过主界面，把两个节拍都归零：否则下一圈会拿切换前那一帧去判卡死
            self.last_seen_main_interface_time = time.time()
            self.last_periodic_check_time = 0.0

    def _periodic_15s_check(self, force_initial_filter_check=False, screen=None):
        """每 ~8s 一次的兜底检查。screen 传调用方刚截的那帧：这一段原本最多要
        自己再截 13 张，而 scan_and_process 每圈本来就截了一帧新的。"""
        now = time.time()
        if not force_initial_filter_check and now - self.last_periodic_check_time < 8.0:
            return
        self.last_periodic_check_time = now

        # 1. 检测主界面
        if self._main_anchor_on(screen):
            self.last_seen_main_interface_time = time.time()
            # 认机场只许在主界面锚点命中的那一帧上做（findings §6：徽章 md5 只在
            # 主界面有效，列表页/标题页同坐标是别的东西）
            self._airport_identity_check(screen)
            # 轮转同理：能看见主界面才说明"现在走得开"，切换本身会离开这个界面很久
            self._airport_rotation_check()

        # 1.5 2D/3D 视角切换检测（点过切换就不能再用旧帧）
        frame = None if self._ensure_view_mode(screen) else screen

        # 2. 中间领奖区防卡死：快速扫描（最多5次）
        rx, ry, rw, rh = self.REGION_REWARD_RECOVERY
        for _ in range(5):
            if frame is None:
                frame = self.adb.get_screenshot()
            screen = frame
            if screen is None:
                break
            roi = screen[ry:ry + rh, rx:rx + rw]
            clicked = False
            for btn in self.REWARD_FLOW_BUTTONS:
                res = self.adb.locate_image(self.icon_path + btn, confidence=0.65, screen_image=roi)
                if res:
                    self.log(f"🚨 [15s周期检测] 在领奖区域内发现 {btn}，点击恢复...")
                    self.adb.click(res[0] + rx, res[1] + ry, random_offset=6)
                    self.sleep(0.3)
                    clicked = True
                    break
            if not clicked:
                break
            frame = None          # 点过恢复按钮，画面已经变了

        # 3. 筛选状态检查 - 识图版
        if not self._main_anchor_on(frame):
            return
        screen = self._ensure_filter_menu_open(frame)
        if screen is None:
            return

        filter_state = self._detect_filter_state(screen)
        mode1_state = self.FILTER_MODE_STATES['mode1']
        mode2_state = self.FILTER_MODE_STATES['mode2']
        is_mode1 = self._filter_state_matches(filter_state, mode1_state)
        is_mode2 = self._filter_state_matches(filter_state, mode2_state)
        is_mode3 = self.enable_no_takeoff_mode and self._matches_filter_mode3(screen)

        if self.enable_no_takeoff_mode:
            strategy = self._get_no_takeoff_strategy()
            if strategy == 'landing_stand_cycle':
                current_side = self._get_mode3_side(screen) if is_mode3 else None
                if current_side != self._no_takeoff_cycle_side:
                    side_name = '待降落' if self._no_takeoff_cycle_side == 'landing' else '停机坪'
                    self.log(f"📋 [不起飞] 应用{side_name}筛选")
                    want_arrival = (self._no_takeoff_cycle_side == 'landing')
                    mode3_state = {
                        'arrival': want_arrival, 'ground': not want_arrival,
                        'departure': False, 'pending': True
                    }
                    self._apply_filter_state(mode3_state)
            else:
                if not is_mode2:
                    self.log("📋 [不起飞] stand_only → 切换停机坪筛选")
                    self._apply_filter_state(mode2_state)
            return

        if self.enable_filter_stand_only_when_tower_open and all(self._tower_active_slots):
            if not is_mode2:
                self.log("📋 [筛选] 塔台全开，强制切换至模式2(仅停机位)...")
                self._apply_filter_state(mode2_state)
            return

        if (not self.enable_filter_stand_only_when_tower_open) and all(self._tower_active_slots) and is_mode2:
            self.log("📋 [筛选] 已关闭塔台全开仅停机位，恢复模式1(仅待处理)...")
            self._apply_filter_state(mode1_state)
            return

        if not any(self._tower_active_slots) and not self._tower_disabled:
            if is_mode2:
                self.log("📋 [筛选] 塔台状态未初始化，默认切换至仅待处理...")
                self._tower_disabled = True
                self._apply_filter_state(mode1_state)
            return

        need_mode1_only = self._tower_off_force_mode1
        if need_mode1_only and not is_mode1:
            self.log("📋 [筛选] 切换至仅待处理... (塔台已关闭)")
            self._apply_filter_state(mode1_state)
            return

        if is_mode1 or is_mode2:
            return
        self.log("📋 [筛选] 状态异常，默认切换至仅待处理...")
        self._apply_filter_state(mode1_state)

    def _nemu_ipc_debug_save_mismatch(self, nemu_img, adb_img):
        """nemu_ipc 与 ADB 截图不匹配时保存对比图，便于排查"""
        try:
            import datetime
            debug_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nemu_ipc_debug")
            os.makedirs(debug_dir, exist_ok=True)
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            p_n = os.path.join(debug_dir, f"mismatch_nemu_{ts}.png")
            p_a = os.path.join(debug_dir, f"mismatch_adb_{ts}.png")
            save_image_safe(p_n, nemu_img)
            save_image_safe(p_a, adb_img)
            self.log(f"📋 [调试] 已保存对比图: {p_n} / {p_a}")
        except Exception as e:
            self.log(f"📋 [调试] 保存对比图失败: {e}")

    def _droidcast_raw_debug_save_mismatch(self, droidcast_img, adb_img):
        """DroidCast_raw 与 ADB 截图不匹配时保存对比图，便于排查"""
        try:
            import datetime
            debug_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "droidcast_raw_debug")
            os.makedirs(debug_dir, exist_ok=True)
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            p_d = os.path.join(debug_dir, f"mismatch_droidcast_{ts}.png")
            p_a = os.path.join(debug_dir, f"mismatch_adb_{ts}.png")
            save_image_safe(p_d, droidcast_img)
            save_image_safe(p_a, adb_img)
            self.log(f"📋 [调试] 已保存对比图: {p_d} / {p_a}")
        except Exception as e:
            self.log(f"📋 [调试] 保存对比图失败: {e}")

    def _save_list_roi_debug(self, full_screen, list_roi_img, lx, ly, lw, lh):
        """任务列表检测为 0 时保存调试图（WOA_DEBUG=1 或 LIST_DETECT_DEBUG=1）"""
        try:
            base = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
            debug_dir = os.path.join(base, "list_detect_debug")
            os.makedirs(debug_dir, exist_ok=True)
            ts = time.strftime("%Y%m%d_%H%M%S")
            p_full = os.path.join(debug_dir, f"list_debug_full_{ts}.png")
            p_roi = os.path.join(debug_dir, f"list_debug_roi_{ts}.png")
            # 兼容中文路径的保存方式
            save_image_safe(p_full, full_screen)
            save_image_safe(p_roi, list_roi_img)
            self.log(f"📋 [调试] 任务列表调试图已保存至: {debug_dir}")
        except Exception as e:
            self.log(f"📋 [调试] 保存 list_detect 截图失败: {e}")

    def _run_pending_detection(self, list_roi_img):
        """按行识别：每行只保留该行内置信度最高的类型，避免跨行竞争导致相似图标误判。"""
        base_defs = [
            ('pending_ice.png', self.handle_ice_task, 0.76, 'ice', 'task_ice'),
            ('pending_repair.png', self.handle_repair_task, 0.76, 'repair', 'task_repair'),
            ('pending_doing.png', self.handle_vehicle_check_task, 0.80, 'doing', 'task_doing'),
            ('pending_approach.png', self.handle_approach_task, 0.72, 'approach', 'task_approach'),
            ('pending_taxiing.png', self.handle_taxiing_task, 0.76, 'taxiing', 'task_taxiing'),
            ('pending_takeoff.png', self.handle_takeoff_task, 0.76, 'takeoff', 'task_takeoff'),
            ('pending_stand.png', self.handle_stand_task, 0.76, 'stand', 'task_stand')
        ]
        try:
            conf_override = float(os.environ.get("LIST_DETECT_CONF", "0"))
        except ValueError:
            conf_override = 0
        task_defs = [
            (n, h, conf_override if conf_override > 0 else c, t)
            for n, h, c, t, module_name in base_defs
            if self._is_module_enabled(module_name)
        ]
        ROW_HEIGHT = 24

        all_matches = []
        for img_name, handler, conf, t_type in task_defs:
            found = self._fast_locate_all(list_roi_img, img_name, confidence=conf)
            for item in found:
                rel_cx, rel_cy = item['center']
                abs_cx = rel_cx + self.LIST_ROI_X
                abs_cy = rel_cy
                type_for_logic = 'stand' if t_type == 'stand' else ('doing' if t_type == 'doing' else 'other')
                all_matches.append({
                    'y': rel_cy, 'center': (abs_cx, abs_cy), 'handler': handler, 'name': img_name,
                    'score': item['score'], 'type': type_for_logic, 'raw_type': t_type
                })

        if not all_matches:
            return [], []

        # 按 y 先排序，再线性分组，避免 used+全表扫描导致的 O(n^2) 开销。
        all_matches.sort(key=lambda d: d['y'])
        final_tasks = []
        i = 0
        n = len(all_matches)
        while i < n:
            row = [all_matches[i]]
            row_anchor = all_matches[i]['y']
            j = i + 1
            while j < n and abs(all_matches[j]['y'] - row_anchor) <= ROW_HEIGHT:
                row.append(all_matches[j])
                j += 1
            best = max(row, key=lambda x: x['score'])
            final_tasks.append(best)
            i = j

        return all_matches, final_tasks

    def _fast_locate_all(self, screen_roi, template_name, confidence=0.8):
        """快速多目标模板匹配，支持自适应阈值回退以应对低对比度场景。
        
        策略：
        1. 主阈值 = max(confidence - 0.03, 0.65)，略低于调用方置信度以容忍轻微形变
        2. 无匹配时使用回退阈值 = max(confidence - 0.08, 0.62) 二次尝试
        3. 8px 网格桶去重，避免相邻重复命中，兼顾分辨率与去重效果
        """
        if template_name not in self.task_templates:
            return []

        template = self.task_templates[template_name]
        if template is None:
            return []

        try:
            res = cv2.matchTemplate(screen_roi, template, cv2.TM_CCOEFF_NORMED)
        except Exception:
            return []

        h, w = template.shape[:2]

        # 主阈值：略微宽松以容忍游戏画面轻微变化
        primary_conf = max(confidence - 0.03, 0.65)
        ys, xs = np.where(res >= primary_conf)

        # 自适应回退：主阈值无结果时，放宽到更低阈值再试一次
        if len(xs) == 0:
            fallback_conf = max(confidence - 0.08, 0.62)
            if fallback_conf < primary_conf:
                ys, xs = np.where(res >= fallback_conf)

        if len(xs) == 0:
            return []

        # 8px 网格桶聚合重复命中，保留每个桶内最高分
        bucket_size = 8
        best_by_bucket = {}
        for x, y in zip(xs, ys):
            key = (int(x) // bucket_size, int(y) // bucket_size)
            score = float(res[y, x])
            old = best_by_bucket.get(key)
            if old is None or score > old['score']:
                best_by_bucket[key] = {
                    'box': (int(x), int(y), w, h),
                    'center': (int(x) + w // 2, int(y) + h // 2),
                    'score': score,
                }
        return list(best_by_bucket.values())

    def _locate_on_screen(self, image_name, screen, confidence=0.8, region=None):
        if screen is None:
            return None
        if region is None:
            return self.adb.locate_image(self.icon_path + image_name, confidence=confidence, screen_image=screen)
        x, y, w, h = region
        x = max(0, int(x))
        y = max(0, int(y))
        roi = screen[y:y + h, x:x + w]
        result = self.adb.locate_image(self.icon_path + image_name, confidence=confidence, screen_image=roi)
        if result:
            return result[0] + x, result[1] + y
        return None

    def _batch_locate_on_screen(self, screen, specs):
        """在同一帧内做多图匹配，降低重复截图与重复匹配开销。"""
        if screen is None:
            return {key: None for key, _, _, _ in specs}
        results = {}
        for key, image_name, confidence, region in specs:
            results[key] = self._locate_on_screen(image_name, screen, confidence=confidence, region=region)
        return results

    def set_thinking_time_mode(self, mode_index, log_change=True):
        mode_index = int(mode_index)
        if self.thinking_mode == mode_index:
            return
        self.thinking_mode = mode_index
        if self.thinking_mode == 1:
            self.thinking_range = (0.1, 0.4)
            desc = "短 (0.1s-0.4s)"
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
            self._tower_delay_deadline = 0.0

    def _delay_interval_minutes(self):
        """当前生效的续延间隔（分钟）= 档位 × 10；档位为 0 时用默认 30 分钟。"""
        units = self.auto_delay_units
        if units <= 0:
            return self.DELAY_INTERVAL_DEFAULT_UNITS * self.DELAY_UNIT_MINUTES
        return units * self.DELAY_UNIT_MINUTES

    def _tower_wait_from_remaining(self, remaining_sec):
        """按塔台自己的剩余时间排下一次进场：等到只剩最低水位就进去续延。

        刻意不用「本轮完成时刻 + 间隔」：续延动作本身要吃掉几十秒塔台时钟，那样每轮
        净漏一个本轮耗时（实测 169s→139s→120s），几轮后就被游戏红灯接管。按剩余时间
        排程与本轮耗时无关，一轮即收敛到最低水位。
        """
        return max(float(self.DELAY_SKIP_RETRY_SEC),
                   int(remaining_sec) - self.DELAY_TRIGGER_FLOOR_SEC)

    def tower_remaining_sec(self):
        """塔台自己的剩余时间（秒）：最近一次实测值扣掉已流逝的时间。

        和「下一次进场倒计时」是两回事，界面上两行各显示一个。
        从没读到过数字（塔台关闭或尚未初始化）时返回 None。"""
        if self._tower_last_remaining is None:
            return None
        return max(0, int(self._tower_last_remaining
                          - (time.time() - self._tower_last_remaining_ts)))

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

    def log(self, message):
        if not message or not str(message).strip():
            return
        try:
            print(message)
        except (KeyboardInterrupt, SystemExit):
            raise
        except Exception:
            pass
        if self.log_callback:
            try:
                self.log_callback(message)
            except (KeyboardInterrupt, SystemExit):
                raise
            except Exception:
                pass

        if not self.enable_anti_stuck:
            return

        # 【核心修正】智能防卡死逻辑
        # 1. 过滤掉恢复日志本身，防止递归触发
        if "防卡死" in message: return
        # 类别切换/配置日志含 ⚠️（如"⚠️ 机队"），不触发防卡死
        if "[类别]" in message or "📂" in message: return

        # 2. 统计警告次数
        if "⚠️" in message or "超时" in message:
            self.consecutive_timeout_count += 1
        elif "✅" in message or "成功" in message:
            self.consecutive_timeout_count = 0

        # 3. 触发条件：连续告警超过阈值 + 冷却时间已过
        if self.consecutive_timeout_count >= self._anti_stuck_warn_threshold:
            if time.time() - self.last_recovery_time > 16:
                self._record_anti_stuck_trigger("检测到连续多次卡顿，尝试紧急寻找领奖图标")
                self.consecutive_timeout_count = 0
                self.last_recovery_time = time.time()
                self._attempt_emergency_reward_recovery()
            else:
                self.consecutive_timeout_count = 0  # 冷却中，暂时重置

    def _record_anti_stuck_trigger(self, reason):
        if not self.enable_anti_stuck:
            return
        self._anti_stuck_trigger_count += 1
        self.log(f"🚨 [防卡死] {reason}，累计 {self._anti_stuck_trigger_count}/{self._anti_stuck_stop_threshold} 次")
        if self._anti_stuck_trigger_count < self._anti_stuck_stop_threshold:
            return
        self.log("🛠️ [防卡死] 已达到自修复阈值，开始执行恢复流程...")
        if self._attempt_self_heal_and_resume():
            self._anti_stuck_trigger_count = 0
            self._anti_stuck_stop_requested = False
            self.consecutive_timeout_count = 0
            self.last_seen_main_interface_time = time.time()
            self.log("✅ [防卡死] 界面恢复正常，脚本已自动继续运行")
            return

        self.log("⚠️ [防卡死] 本轮自修复未完全恢复，将继续监控并重试")
        if self._anti_stuck_trigger_count < self._anti_stuck_hard_stop_threshold:
            return

        if self._anti_stuck_stop_requested:
            return
        self._anti_stuck_stop_requested = True
        self.log("🛑 [防卡死] 长时间无法恢复，脚本已停止，请检查模拟器界面或当前机场状态")
        self.running = False
        if self.config_callback:
            try:
                self.config_callback("bot_stopped", "防卡死多次触发且自修复失败，已自动停止")
                self._stop_notified = True
            except Exception:
                pass

    def _attempt_self_heal_and_resume(self):
        if self._is_main_interface_ready(retries=2, interval=0.3):
            return True

        for _ in range(3):
            self._attempt_emergency_reward_recovery(max_rounds=4)
            if self._is_main_interface_ready(retries=2, interval=0.4):
                return True

            if self.wait_and_click('back.png', timeout=1.2, click_wait=0.4, random_offset=2):
                self.log("   -> [自修复] 点击 Back")
            if self.wait_and_click('cancel.png', timeout=1.2, click_wait=0.4):
                self.log("   -> [自修复] 点击 Cancel")
            if self._is_main_interface_ready(retries=2, interval=0.4):
                return True

            self.log("   -> [自修复] 执行盲点关闭尝试")
            self.close_window()
            self.sleep(0.8)
            if self._is_main_interface_ready(retries=2, interval=0.5):
                return True

        return False

    def _is_main_interface_ready(self, retries=1, interval=0.0):
        retries = max(1, int(retries))
        for i in range(retries):
            if self.safe_locate('main_interface.png', region=self.REGION_MAIN_ANCHOR, confidence=0.8):
                return True
            if interval > 0 and i < retries - 1:
                self.sleep(interval)
        return False

    def _attempt_emergency_reward_recovery(self, max_rounds=3):
        # 全屏搜索领奖图标
        targets = ['get_award_1.png', 'get_award_2.png', 'get_award_3.png', 'get_award_4.png']
        max_rounds = max(1, int(max_rounds))
        # 尝试循环检测，确保如果点到第1步能接着点第2步
        for _ in range(max_rounds):
            clicked = False
            for t in targets:
                # 使用 region=None 进行全屏搜索，降低一点阈值以防图标变灰或变暗
                res = self.safe_locate(t, confidence=0.65, region=None)
                if res:
                    self.log(f"   -> 🚨 紧急恢复：点击 {t}")
                    self.adb.click(res[0], res[1])
                    self.sleep(1.5)  # 点击后多等一会儿
                    clicked = True
                    break
            if not clicked:
                break

    def wait_and_click(self, image_name, timeout=3.0, click_wait=0.2, confidence=0.8, random_offset=5):
        self._check_running()
        start_time = time.time()
        use_roi = False
        roi_x, roi_y, roi_w, roi_h = 0, 0, 0, 0
        if image_name in self.ICON_ROIS:
            use_roi = True
            roi_x, roi_y, roi_w, roi_h = self.ICON_ROIS[image_name]

        # 实时识图：使用缓存截图 + 更快的轮询间隔 (60ms)
        poll_interval = 0.06
        while time.time() - start_time < timeout:
            self._check_running()
            screen = self.adb.get_screenshot_cached(max_age_ms=50)
            if screen is None:
                time.sleep(poll_interval)
                continue
            if use_roi:
                if roi_y + roi_h > screen.shape[0] or roi_x + roi_w > screen.shape[1]:
                    time.sleep(poll_interval)
                    continue
                search_img = screen[roi_y:roi_y + roi_h, roi_x:roi_x + roi_w]
                offset_x, offset_y = roi_x, roi_y
            else:
                search_img = screen
                offset_x, offset_y = 0, 0

            result = self.adb.locate_image(self.icon_path + image_name, confidence=confidence, screen_image=search_img)
            if result:
                self._check_running()
                real_x = result[0] + offset_x
                real_y = result[1] + offset_y
                self.adb.click(real_x, real_y, random_offset=random_offset)
                if click_wait > 0: self.sleep(click_wait)
                return True
            time.sleep(poll_interval)
        return False

    def start(self):
        if self.running: return
        self.stand_skip_index = 0
        self.in_staff_shortage_mode = False
        self._next_staff_recovery_probe_time = 0.0
        self.last_checked_avail_staff = -1
        self.last_window_close_time = time.time()
        # 初始化计数器
        self.consecutive_timeout_count = 0
        self.consecutive_errors = 0
        self.last_recovery_time = 0
        self._next_interface_check_time = 0.0
        self._anti_stuck_warn_threshold = max(3, int(self._anti_stuck_warn_threshold))
        self._anti_stuck_stop_threshold = max(self._anti_stuck_warn_threshold, int(self._anti_stuck_stop_threshold))
        self._anti_stuck_hard_stop_threshold = max(self._anti_stuck_stop_threshold + 2, int(self._anti_stuck_hard_stop_threshold))
        self._anti_stuck_trigger_count = 0
        self._anti_stuck_stop_requested = False
        self._no_operable_count = 0
        # 重置塔台状态
        self._tower_disabled = False
        self._tower_was_active = False
        self._tower_off_force_mode1 = False
        self._tower_delay_deadline = 0.0
        self._tower_active_slots = [False, False, False, False]
        self._tower_none_read_count = 0
        # 轮转每次启动都从头计时：停机期间挂钟照走，不重置的话第一圈就会发现
        # "上一段早到期"，直接把机场切走（段表本身不动，只清计时）。
        if self.airport_rotation_plan.active:
            self.airport_rotation_plan.reset()
            self.log("🛫 [轮转] 本次启动从第一段重新计时（不继承停机期间的进度）")

        if not self.target_device:
            self.log("❌ 未选择设备！")
            return
        self.running = True
        self.log(f">>> 连接设备: {self.target_device} ...")
        try:
            self.adb = AdbController(
                target_device=self.target_device,
                control_method=self.control_method,
                screenshot_method=self.screenshot_method,
                instance_id=self.instance_id,
            )
            self.adb.set_mumu_path(self.mumu_path)
            method_probe = self.adb.ensure_methods_usable()
            if self.config_callback:
                self.adb.set_nemu_folder_callback(
                    lambda folder: self.config_callback("mumu_path", folder)
                )
            self.adb.set_thinking_strategy(*self.thinking_range)
            self.ocr = SimpleOCR(self.adb, self.icon_path)
            self.log("✅ OCR 模块已加载")
            test_img = self.adb.get_screenshot()
            if test_img is None:
                self.log("❌ 连接成功但无法获取画面！")
                self.running = False
                try:
                    if self.adb:
                        self.adb.close()
                except Exception:
                    pass
                return
            h, w = test_img.shape[:2]
            res_info = self.adb.get_resolution_info() if hasattr(self.adb, 'get_resolution_info') else None
            if res_info:
                raw_w, raw_h = res_info.get('raw', (w, h))
                self.log(f"✅ 画面正常，脚本启动 (设备分辨率: {raw_w}x{raw_h} -> 逻辑分辨率: {w}x{h})")
            else:
                self.log(f"✅ 画面正常，脚本启动 (逻辑分辨率: {w}x{h})")
            ctrl_map = {"adb": "ADB", "uiautomator2": "uiautomator2"}
            ctrl = ctrl_map.get(self.adb.control_method, "ADB")
            shot = self.adb.screenshot_method if self.adb.screenshot_method != "adb" else "ADB"
            self.log(f">>> [模式] 触控: {ctrl}, 截图: {shot}")
            if method_probe.get("repaired"):
                self.log(">>> [模式] 已自动修复不可用方案，当前使用稳定回退组合")
            if os.environ.get("WOA_DEBUG", "").strip().lower() in ("1", "true", "yes"):
                try:
                    debug_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "woa_debug") if not getattr(sys, "frozen", False) else os.path.join(os.path.dirname(sys.executable), "woa_debug")
                    self.log(f">>> [WOA_DEBUG] 已开启，仅在启动时执行方案测试，结果保存至: {debug_dir}")
                except Exception:
                    self.log(">>> [WOA_DEBUG] 已开启，仅在启动时执行方案测试")
                self.log(">>> [WOA_DEBUG] 正在进行截图与触控方案测试...")
                self.adb.run_all_method_tests()
                woa_debug_set_runtime_started()
                self.log(">>> [WOA_DEBUG] 方案测试完成，开始主循环")
                os.environ.pop("WOA_DEBUG", None)
            thread = threading.Thread(target=self._main_loop)
            thread.daemon = True
            self._worker_thread = thread
            thread.start()
        except Exception as e:
            self.log(f"❌ 启动失败: {e}")
            self.running = False
            try:
                if hasattr(self, 'adb') and self.adb:
                    self.adb.close()
            except Exception:
                pass

    def stop(self):
        self.running = False
        self._stop_requested = True
        self.paused = False  # 停止时清除暂停状态
        self._leave_pause_active = False
        self._route_pause_active = False
        self._route_back_clicks = 0
        self.log(">>> 正在停止脚本...")
        self._print_session_stats()
        self._save_stats_to_csv()
        self.next_bonus_retry_time = 0
        adb_ref = getattr(self, 'adb', None)
        if adb_ref:
            threading.Thread(target=self._async_close_adb, args=(adb_ref,), daemon=True).start()
        # 清理模板缓存与强制 GC，释放多开场景下的内存占用
        try:
            if adb_ref:
                adb_ref._template_cache.clear()
        except Exception:
            pass
        import gc
        gc.collect()

    def _show_startup_banner(self):
        """输出醒目公告（GUI 终端自动渲染为金色加粗，跨平台兼容）。"""
        W = 58  # 框内宽度（两个 ║ 之间的字符数）
        B = lambda s: f"║{s:<{W}}║"  # 左对齐自动补齐到 W 宽度

        self.log("")
        self.log(f"╔{'═' * W}╗")
        self.log(B(""))
        self.log(B("  ⭐  WOA AutoBot — 永久免费开源项目"))
        self.log(B(""))
        self.log(B("  若本脚本对您有帮助，可以去 GitHub 给作者点一个 Star 哦~"))
        self.log(B(""))
        self.log(B("  官方仓库：github.com/fengfeng-qwq/WOA-AutoBot-GPL3-base"))
        self.log(B(""))
        self.log(B("  感谢您的使用，本工具将努力为您提供稳定服务！"))
        self.log(B(""))
        self.log(f"╚{'═' * W}╝")
        self.log("")

    def pause(self):
        """暂停脚本运行，保留所有状态，可通过 resume() 恢复。"""
        if not self.running:
            return
        if self.paused:
            return
        self.paused = True
        self.log("⏸️ [暂停] 脚本已暂停，点击「继续」恢复运行")

    def resume(self):
        """恢复暂停的脚本。"""
        if not self.running:
            return
        if not self.paused:
            return
        self.paused = False
        self._leave_pause_active = False
        self._route_pause_active = False
        self._route_back_clicks = 0
        # 重置界面检测计时，防止暂停期间累计的"未检测到主界面"触发防卡死
        self.last_seen_main_interface_time = time.time()
        self.last_periodic_check_time = 0.0
        self.last_window_close_time = time.time()
        # 界面线程只置旗标（这里截图点击会抢工作线程的设备，也会卡住界面）
        self._filter_recheck_pending = True
        self.log("▶️ [继续] 脚本已恢复运行")

    def _print_session_stats(self):
        start = self._run_start_time
        if start is not None:
            secs = max(0, int(time.time() - start))
            h, rest = divmod(secs, 3600)
            m, s = divmod(rest, 60)
            if h > 0:
                dur = f"{h}小时{m}分{s}秒"
            else:
                dur = f"{m}分{s}秒"
            self.log(f"[统计] 本次运行时长: {dur}")
        a = self._stat_session_approach
        d = self._stat_session_depart
        sc = self._stat_session_stand_count
        ss = self._stat_session_stand_staff
        if a + d + sc == 0:
            return
        self.log(f"[统计] ═══════════════════════════════════")
        self.log(f"[统计]  ✈ 进场飞机:  {a} 架次")
        self.log(f"[统计]  ✈ 离场飞机:  {d} 架次")
        self.log(f"[统计]  ✈ 分配地勤:  {sc} 架次 / {ss} 人次")
        self.log(f"[统计] ═══════════════════════════════════")

    def _add_stats_to_csv_date(self, target_date, a, d, sc, ss):
        """将 (a,d,sc,ss) 累加到 CSV 中 target_date 所在行。若 a+d+sc==0 则不写。
        所有实例共用同一个 woa_stats.csv，使用文件锁防止并发写入冲突。
        CSV 路径统一使用 get_app_data_dir()，与 GUI 端读取路径保持一致。"""
        import csv
        if a + d + sc == 0:
            return
        try:
            from platform_utils import lock_file, unlock_file
            from core.platform import get_app_data_dir
            base_dir = get_app_data_dir()
            os.makedirs(base_dir, exist_ok=True)
            csv_path = os.path.join(base_dir, "woa_stats.csv")
            lock_path = csv_path + ".lock"
            header = ["date", "approach", "depart", "stand_count", "stand_staff"]
            # 使用文件锁保证多实例安全
            with open(lock_path, "w") as lf:
                lf.write("1")
                lf.flush()
                lock_file(lf)
                try:
                    rows = []
                    if os.path.isfile(csv_path):
                        with open(csv_path, "r", encoding="utf-8-sig") as f:
                            reader = csv.reader(f)
                            for i, row in enumerate(reader):
                                if i == 0 and row and row[0].strip().lower() == "date":
                                    continue
                                if len(row) >= 5:
                                    rows.append(row)
                    found = False
                    for row in rows:
                        if row[0] == target_date:
                            row[1] = str(int(row[1]) + a)
                            row[2] = str(int(row[2]) + d)
                            row[3] = str(int(row[3]) + sc)
                            row[4] = str(int(row[4]) + ss)
                            found = True
                            break
                    if not found:
                        rows.append([target_date, str(a), str(d), str(sc), str(ss)])
                    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
                        writer = csv.writer(f)
                        writer.writerow(header)
                        writer.writerows(rows)
                finally:
                    unlock_file(lf)
        except Exception as e:
            self.log(f"⚠️ 保存统计数据失败: {e}")

    def _save_stats_to_csv(self):
        """停止时将当日累计写入 CSV（本次运行 0 点后的部分）。

        CSV 是按日期累加写入的，所以一次运行只能落一次：手动停止走 stop()、
        崩溃或异常退出走 _finish_run()，靠这个 flag 去重。"""
        if self._stats_flushed:
            return
        self._stats_flushed = True
        a, d, sc, ss = self._stat_approach, self._stat_depart, self._stat_stand_count, self._stat_stand_staff
        today = time.strftime("%Y-%m-%d")
        self._add_stats_to_csv_date(today, a, d, sc, ss)

    @staticmethod
    def _async_close_adb(adb):
        try:
            adb.close()
        except Exception:
            pass

    def _main_loop(self):
        crash = None
        try:
            self._do_main_loop()
        except StopSignal:
            pass
        except (KeyboardInterrupt, SystemExit):
            raise
        except BaseException as exc:
            crash = exc
            self._write_thread_crash_report()
            traceback.print_exc()
        finally:
            self._finish_run(crash)

    def _finish_run(self, crash=None):
        """工作线程的唯一出口：置停止标志、落当天统计、通知 GUI。

        以前崩溃时这三件事都没做，界面会一直停在「运行中」并拒绝再次启动，
        跑了几小时的统计也随进程一起丢掉。
        """
        self.running = False
        try:
            self._save_stats_to_csv()
        except Exception:
            traceback.print_exc()
        if crash is not None:
            try:
                self.log(f"🛑 [异常] 主循环已退出: {crash}")
            except Exception:
                pass
        # 手动停止、或别处已经通知过（防卡死自动停机），都不再重复通知 GUI
        if self._stop_requested or self._stop_notified or not self.config_callback:
            return
        try:
            self.config_callback("bot_stopped",
                                 f"主循环异常退出：{crash}" if crash else "主循环已结束")
        except Exception:
            pass

    def _write_thread_crash_report(self):
        """从工作线程安全地写入崩溃报告（不碰 tkinter）"""
        try:
            from gui_launcher import _write_crash_report
            exc_type, exc_value, exc_tb = sys.exc_info()
            if exc_type:
                path = _write_crash_report(exc_type, exc_value, exc_tb)
                if path:
                    self.log(f"🛑 [严重错误] 脚本异常退出，日志已保存至: {path}")
        except (ImportError, AttributeError):
            exc_type, exc_value, _ = sys.exc_info()
            self.log(f"🛑 [严重错误] 崩溃报告模块不可用: {exc_type.__name__ if exc_type else 'Unknown'}: {exc_value}")
        except Exception:
            traceback.print_exc()

    def _do_main_loop(self):
        self._run_start_time = time.time()
        self._stat_date = time.strftime("%Y-%m-%d")
        self._stats_flushed = False
        self._stop_requested = False
        self._stop_notified = False
        self.log("[DEBUG] 主循环线程已启动")
        self.sleep(0.3)
        self.last_periodic_check_time = 0.0
        # 每小时醒目公告定时器（首次启动后 1 小时触发）
        self._next_hourly_notice_time = time.time() + 3600.0
        # 启动时显示赞助公告
        self._show_startup_banner()
        if self.enable_no_takeoff_mode:
            self._no_takeoff_cycle_side = 'landing'
            self._no_takeoff_cycle_next_switch_time = time.time() + self._no_takeoff_switch_interval
        self._periodic_15s_check(force_initial_filter_check=True)
        if self.enable_no_takeoff_mode:
            self._schedule_no_takeoff_auto_logout()
        if self.enable_standalone_logout:
            self._schedule_standalone_logout()
        # 启动时读取塔台倒计时
        try:
            self._init_tower_countdown()
        except StopSignal:
            raise
        except Exception as e:
            self.log(f"🗼 [塔台] ⚠️ 初始化塔台失败: {e}，跳过")
            self._tower_disabled = True
        idle_count = 0
        gc_counter = 0
        while self.running:
            try:
                # ── 暂停检查（最高优先级）──
                self._check_paused()

                # ── 离开游戏自动暂停：前台包名检测（内部 2s 节流）──
                if self.enable_leave_auto_pause:
                    self._check_game_foreground()

                # ── 航线管理界面自动暂停：玩家接手保护（内部 1.5s 节流，连续 2 次确认）──
                if self.enable_route_pause and self._check_route_interface():
                    continue
                
                if self._handle_server_error_popup():
                    idle_count = 0
                    continue

                # 刚从暂停回来：先补查一次右侧筛选栏再干活。右栏收起时任务列表整片
                # 都是错的，这一趟排在最前；启动那一趟在进循环前已经跑过了。
                if self._filter_recheck_pending:
                    self._filter_recheck_pending = False
                    self.log("🔬 [筛选] 刚从暂停回来，先补查一次右栏")
                    self._periodic_15s_check(force_initial_filter_check=True)

                # ── 类别轮换（最高优先级，每轮主循环都检查）──
                now_ts = time.time()
                # 优先处理来自 set_category_processing 的"切回全部"请求
                if self._pending_switch_to_all:
                    self._pending_switch_to_all = False
                    self._switch_to_category(-1)
                elif self.enable_category_processing:
                    any_enabled = any(self.category_selection.get(c["key"], False) for c in SIDEBAR_CATEGORIES)
                    if any_enabled and now_ts >= self._next_category_switch_time:
                        enabled_count = sum(1 for c in SIDEBAR_CATEGORIES if self.category_selection.get(c["key"], False))
                        if enabled_count >= 2:
                            idx, label = self._cycle_to_next_category()
                            self._next_category_switch_time = now_ts + self.category_cycle_interval
                            self.log(f"📂 [类别] 切换处理类别 → {label}")
                        else:
                            # 仅 1 个类别 → 确保选中，不进入轮换循环
                            self._cycle_to_next_category()
                    elif not any_enabled and self._current_category_index != -1:
                        self._switch_to_category(-1)
                elif self._current_category_index != -1:
                    self._switch_to_category(-1)
                now_date = time.strftime("%Y-%m-%d")
                if self._stat_date and now_date != self._stat_date:
                    a, d, sc, ss = self._stat_approach, self._stat_depart, self._stat_stand_count, self._stat_stand_staff
                    self._add_stats_to_csv_date(self._stat_date, a, d, sc, ss)
                    if a + d + sc > 0:
                        self.log(f"[统计] 已跨 0 点，将 {self._stat_date} 的统计写入 CSV（进场 {a} / 离场 {d} / 地勤 {sc} 架 {ss} 人次）")
                    self._stat_approach = 0
                    self._stat_depart = 0
                    self._stat_stand_count = 0
                    self._stat_stand_staff = 0
                    self._stat_date = now_date
                if self._is_module_enabled('lifecycle'):
                    now_ts = time.time()
                    # 请求切换回模式1（来自配置变更）
                    if self._request_switch_mode1:
                        self._request_switch_mode1 = False
                        self._force_switch_filter_mode1()
                    # 不起飞模式：轮切定时切换
                    if (self.enable_no_takeoff_mode and
                        self._get_no_takeoff_strategy() == 'landing_stand_cycle' and
                        now_ts >= self._no_takeoff_cycle_next_switch_time):
                        self._toggle_no_takeoff_cycle_side(reason="定时切换")
                        self._periodic_15s_check(force_initial_filter_check=True)
                    # 不起飞模式：自动小退
                    if (self.enable_no_takeoff_mode and
                        self._no_takeoff_auto_logout_next_time > 0 and
                        now_ts >= self._no_takeoff_auto_logout_next_time):
                        self.log("📋 [不起飞] 到达自动小退间隔，执行小退")
                        self._do_no_takeoff_small_logout()
                        self._schedule_no_takeoff_auto_logout()
                    # 独立小退
                    if (self.enable_standalone_logout and
                        self._standalone_logout_next_time > 0 and
                        now_ts >= self._standalone_logout_next_time):
                        self.log("📋 [小退] 独立小退触发")
                        self._do_no_takeoff_small_logout()
                        self._schedule_standalone_logout()
                # 塔台倒计时：故意放在生命周期门外面判断 —— 续延开关开着却被模块关吃掉的话，
                # 启动初始化那句「马上尝试全部激活」就永远兑不了（2026-11-01 现场）。
                if self._tower_check_should_run() and self._check_tower_countdown():
                    idle_count = 0
                    continue
                did_work = self.scan_and_process() if self._is_module_enabled('scanner') else False
                if did_work:
                    # 任务完成 → 极速继续扫描
                    self.sleep(0.008)
                    idle_count = 0
                else:
                    if self._is_module_enabled('idle_recovery'):
                        # 自适应空闲：短缺模式下放宽间隔降低 CPU
                        if self.in_staff_shortage_mode:
                            self.sleep(0.06)
                        else:
                            self.sleep(0.030)
                        idle_count += 1
                        # 约 1.5s 无任务 → 关窗防止卡在过渡界面
                        if idle_count >= 50:
                            self.close_window()
                            idle_count = 0
                    else:
                        self.sleep(0.020)
                        idle_count = 0
                # GC 频率降低，减少卡顿感
                gc_counter += 1
                if gc_counter > 200:
                    gc.collect()
                    gc_counter = 0
            except StopSignal:
                self.log(">>> [系统] 停止指令，终止...")
                break
            except (KeyboardInterrupt, SystemExit):
                break
            except Exception as e:
                # 出现异常，打印堆栈
                traceback.print_exc()
                error_msg = f"❌ 运行出错: {e}"
                self.log(error_msg)
                
                # 如果连续出错，主动触发系统的异常处理逻辑（生成报告并重启或停止）
                self.consecutive_errors += 1
                
                if self.consecutive_errors >= 6:
                    self.log("🛑 检测到持续报错，脚本将终止运行以防止僵死状态")
                    self._write_thread_crash_report()
                    self.running = False
                    break
                
                try:
                    self.sleep(1.5)
                except (StopSignal, KeyboardInterrupt, SystemExit):
                    break
                except Exception:
                    break
            else:
                # 如果成功运行一轮，重置连续错误计数
                self.consecutive_errors = 0
        self.log(">>> 脚本已完全停止")
        try:
            if hasattr(self, 'adb') and self.adb:
                self.adb.close()
        except Exception:
            pass

    def random_sleep(self, min_s, max_s):
        self._check_running()
        self.sleep(random.uniform(min_s, max_s))
        self._check_running()

    def sleep(self, seconds):
        end_time = time.time() + seconds
        while time.time() < end_time:
            self._check_running()
            remaining = end_time - time.time()
            sleep_time = min(0.1, remaining)
            if sleep_time > 0: time.sleep(sleep_time)

    def close_window(self):
        if self.adb is None:
            return
        self.adb.double_click(self.CLOSE_X, self.CLOSE_Y, random_offset=30)
        self.last_window_close_time = time.time()
        self.sleep(0.05)

    def find_and_click(self, image_name, confidence=0.78, wait=0.35, random_offset=10,
                       screen=None):
        self._check_running()
        # screen 由调用方给的情况：一张帧要连着搜好几张模板（菜单文案有两种），
        # 不传进来就会每换一张模板多截一帧。
        if screen is None:
            screen = self.adb.get_screenshot_cached(max_age_ms=40)
        if screen is None: return False
        search_img = screen
        offset_x, offset_y = 0, 0
        if image_name in self.ICON_ROIS:
            roi = self.ICON_ROIS[image_name]
            x, y, w, h = roi
            if y + h <= screen.shape[0] and x + w <= screen.shape[1]:
                search_img = screen[y:y + h, x:x + w]
                offset_x, offset_y = x, y
        result = self.adb.locate_image(self.icon_path + image_name, confidence=confidence, screen_image=search_img)
        if result:
            self._check_running()
            real_x = result[0] + offset_x
            real_y = result[1] + offset_y
            self.adb.click(real_x, real_y, random_offset=random_offset)
            self.sleep(wait)
            return True
        return False

    def safe_locate(self, image_name, confidence=0.8, region=None):
        self._check_running()
        if self.adb is None:
            return None
        if region is None:
            return self.adb.locate_image(self.icon_path + image_name, confidence=confidence)
        screen = self.adb.get_screenshot_cached(max_age_ms=40)
        if screen is None: return None
        x, y, w, h = region
        x = max(0, int(x))
        y = max(0, int(y))
        if y + h > screen.shape[0] or x + w > screen.shape[1]:
            return None
        search_img = screen[y:y + h, x:x + w]
        result = self.adb.locate_image(self.icon_path + image_name, confidence=confidence, screen_image=search_img)
        if result:
            return (result[0] + x, result[1] + y)
        return None

    def _iter_region_fallbacks(self, region, pad_x=0, pad_y=0):
        x, y, w, h = region
        candidates = [region]
        if pad_x > 0 or pad_y > 0:
            candidates.extend([
                (x - pad_x, y - pad_y, w + pad_x * 2, h + pad_y * 2),
                (x - pad_x, y, w + pad_x * 2, h),
                (x, y - pad_y, w, h + pad_y * 2),
                (x + pad_x // 2, y, w, h),
                (x - pad_x // 2, y, w, h),
            ])
        unique = []
        for candidate in candidates:
            if candidate not in unique:
                unique.append(candidate)
        return unique

    def _frame_vote(self, frame):
        """三帧投票：手上这一帧是不是"坏的那张"。只在读不出来的时候才走。

        代价是两次截图 —— nemu_ipc 空闲 113ms、游戏负载下实测能到 1s，所以给
        `FRAME_VOTE_BUDGET` 硬上限；取不满 3 帧就如实写「帧未投成」而不是假装投过。
        同一帧只投一次：一圈里 `check_global_staff` 和 `_read_task_cost` 共用同一帧，
        两个都读不出时不该再截两轮（缓存键用的是降采样指纹，不是对象身份 —— 免得
        把一张 4MB 的原帧吊在内存里）。

        返回 (该用哪一帧, 写进日志的一句话)。
        """
        if frame is None or getattr(self, 'adb', None) is None \
                or not hasattr(frame, 'shape') or len(frame.shape) < 2:
            return frame, "无帧可比"
        try:
            key = hashlib.md5(_thumb(frame).tobytes()).hexdigest()[:12]
        except Exception:
            return frame, "帧不可比（降采样失败）"
        cache = getattr(self, '_vote_cache', None)
        if cache is not None and cache[0] == key:
            return cache[1], cache[2]
        frames = [frame]
        t0 = time.time()
        while len(frames) < 3:
            if time.time() - t0 >= self.FRAME_VOTE_BUDGET:
                break
            got = self.adb.get_screenshot()
            if got is None:
                break
            frames.append(got)
            # 一帧下去就已经超预算，就别再截第二次：真机上 nemu_ipc 空闲 113ms，
            # 和游戏抢 CPU 时能到 1s 以上，封顶的意思是"最多多截一帧"。
            if len(frames) < 3 and time.time() - t0 >= self.FRAME_VOTE_BUDGET:
                break
        took = time.time() - t0
        self._vote_runs = getattr(self, '_vote_runs', 0) + 1
        good = frame
        if not _fusabler(frames):
            note = "帧未投成 %d/3 取帧%.2fs" % (len(frames), took)
        else:
            dm = _fdiff(frames, size=self.FRAME_VOTE_SIZE)
            idx = _foutlier(frames, size=self.FRAME_VOTE_SIZE, dm=dm)
            worst = sorted(max(r) for r in dm)          # 每帧与"最不像自己"的那帧差多少
            if idx is None:
                note = "无离群共识 差异%d~%d 取帧%.2fs" % (worst[0], worst[-1], took)
            elif idx == 0:
                self._vote_outliers = getattr(self, '_vote_outliers', 0) + 1
                good = frames[1]
                note = "帧离群被丢弃 0/3 余两帧差%d 取帧%.2fs" % (dm[1][2], took)
            else:
                note = "离群的是补来的第 %d 帧，本帧可用 差异%d~%d 取帧%.2fs" % (
                    idx, worst[0], worst[-1], took)
        self._vote_cache = (key, good, note)
        return good, note

    def _staff_ladder(self, screen_image):
        deadline = time.time() + 0.9
        for region in self._iter_region_fallbacks(self.REGION_GLOBAL_STAFF, pad_x=18, pad_y=10):
            text = self.ocr.recognize_number(region, mode='global', screen_image=screen_image)
            if text:
                result = self.ocr.parse_staff_count(text)
                if result:
                    used, total, avail = result
                    if total > self.STAFF_TOTAL_SANITY:
                        # parse_staff_count 把 '/' 后面的所有数字并成一个数，所以数字模板多吞
                        # 一位（邻居胶囊/滚动中的半个字）就交回 '68/714' → 可用 646。这个数是
                        # 直接进判定的：10-17 00:58:43 可用地勤 6 -> 646 -> 6（1s 后回头）。
                        # 71 与 714 之间没有结构可分，只能按合理性拦一道，拦下就换下一区。
                        # 用 🔬 不用 ⚠️ —— log() 把任何含 ⚠️ 的行计入防卡死的连续告警数，
                        # 这一条只是读数体检，不该有资格触发紧急领奖恢复。
                        self.log("🔬 [地勤读数可疑] %r → 用%d/总%d，本来会被当成可用 %d 用掉"
                                 "（上限 %d），换下一区"
                                 % (text, used, total, avail, self.STAFF_TOTAL_SANITY))
                    else:
                        return avail
            if time.time() >= deadline:
                return None
        return None

    def _parse_staff_val(self, text):
        """影子专用解析器：从 rec 交回的串里取「可用/总数」，算出可用数。

        不复用 ocr.parse_staff_count —— 它把 '/' 后面的整串数字都当分母，而 rec 在真机上
        经常把邻居胶囊或飞机光标一起吞进来：'40/71 4' 被读成 40 和 714，交回 674，于是
        一次本来**一致**的读取被记成不一致（10-17 夜里 19 条不一致离线重放：4 条其实一致、
        5 条本就含糊，只有 10 条是真不一致，且全属同一次模板误读）。
        影子存在的意义就是独立复核，跟着同一个 bug 走就没意义了，所以这里自己扫：
        分子取 '/' 前紧邻的 ≤3 位，分母取 '/' 后紧邻的 ≤3 位；分母后面还跟着数字
        （'68/714'）就是含糊串，不猜 —— 交回 None 让它落进「onnx 没读出」。
        总数还要过与模板同一条 STAFF_TOTAL_SANITY（现值 700）：2026-10-24 20:03 那个机场
        总人数是 103（'49/103'），原来只收两位分母，整晚 98% 被记成「onnx 读不出」。
        前缀杂点（'¥41/71'、'-‘61/71'）天然被跳过，因为分子只往回吃数字。
        """
        if not text:
            return None
        i = text.find("/")
        if i <= 0:
            # rec 偶尔把斜杠读成 '1'：'52/75' → '52175'。只在整串正好 5 位、
            # 中间那位是 '1' 时按 2+1+2 拆，别把普通杂串也猜成数字。
            # 2026-10-24 14:49 的真机帧就是这个（模板读 73/75→可用 2，真值 52/75→23）。
            if len(text) == 5 and text.isdigit() and text[2] == "1":
                av, bv = int(text[:2]), int(text[3:])
                return bv - av if bv >= av else None
            return None
        a = ""
        j = i - 1
        while j >= 0 and text[j].isdigit() and len(a) < 3:
            a = text[j] + a
            j -= 1
        b = ""
        k = i + 1
        while k < len(text) and text[k].isdigit() and len(b) < 3:
            b += text[k]
            k += 1
        if not a or not b or (k < len(text) and text[k].isdigit()):
            return None
        av, bv = int(a), int(b)
        limit = getattr(self, "STAFF_TOTAL_SANITY", 700) if self is not None else 700
        if bv > limit or av > bv:
            return None
        return bv - av

    def _ocr_shadow(self, what, frame, region, tmpl_val, parse):
        """双跑对账（规格 §6）：同一块 ROI 让 ONNX 也读一遍，**只写日志不改判定**。

        ONNX 只拿主区 +6px —— 它没有模板阶梯那六个回退区的便宜可占，这样比才公平。
        模型或 onnxruntime 不在的时候这里完全静默，引擎照旧跑模板阶梯。
        """
        if frame is None or not getattr(frame, "shape", None) or len(frame.shape) < 2:
            return
        if self.textocr.available() is False:
            return
        x, y, w, h = region
        pad = 6
        crop = frame[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad]
        if crop is None or crop.size == 0:
            return
        t0 = time.time()
        text, conf = self.textocr.read(crop)
        ms = (time.time() - t0) * 1000
        val = parse(text)
        s = self._shadow
        s["n"] += 1
        s["ms"] += ms
        if val is None:
            s["onnx_none"] += 1
        if tmpl_val is not None and val is not None:
            if tmpl_val == val:
                s["agree"] += 1
            else:
                s["diff"] += 1
                self.log("⚠️ [OCR双跑] %s 模板=%r onnx=%r(文本%r conf%.2f) 不一致"
                         % (what, tmpl_val, val, text, conf))
                # 不一致的更要存图：规格 §6 要求"人工核对 ≥20 例后判定哪边对"，
                # 不存下当时那一块就只能各凭一张嘴说对方错了。
                self._save_ocr_fail_crop(what, crop, text, conf, tmpl_val, force=True,
                                         frame=frame, region=region)
        elif tmpl_val is None and val is not None:
            s["onnx_only"] += 1
            self.log("🔬 [OCR双跑] %s 模板没读出，onnx 读出 %r（文本%r conf%.2f）"
                     % (what, val, text, conf))
        elif tmpl_val is not None:
            s["tmpl_only"] += 1
            # 这一条是 <10% 失败率的分母来源，不写出来就只剩一个数、查不到是哪一帧
            self.log("🔬 [OCR双跑] %s onnx 没读出（模板=%r 文本%r conf%.2f）"
                     % (what, tmpl_val, text, conf))
            self._save_ocr_fail_crop(what, crop, text, conf, tmpl_val,
                                     frame=frame, region=region)
        else:
            # 两边都读不出。04:02:56 那次花费就是这种：共识帧上六区全落空、onnx 也交回
            # 空串 —— 那不是识别力问题，是**这个固定框此刻没有数字**（卡片滚走/布局不同）。
            # 不单独计数的话，这一类会被读成"模型和模板一样差"，而它真正指向的是 ROI 位置。
            s["both_none"] += 1
            self.log("🔬 [OCR双跑] %s 两边都读不出（onnx 文本%r conf%.2f）"
                     % (what, text, conf))
            self._save_ocr_fail_crop(what, crop, text, conf, tmpl_val,
                                     frame=frame, region=region)
        if s["n"] % 20 == 0:
            n = s["n"]
            self.log("📊 [OCR双跑] %d 次：一致 %d 不一致 %d 只有模板 %d 只有onnx %d "
                     "onnx读不出 %d（失败率 %.1f%%，目标<10%%）两边都读不出 %d｜均耗时 %.0fms"
                     % (n, s["agree"], s["diff"], s["tmpl_only"], s["onnx_only"],
                        s["onnx_none"], 100.0 * s["onnx_none"] / n, s["both_none"],
                        s["ms"] / n))
        return val, conf, text

    def _save_ocr_fail_crop(self, what, crop, text, conf, tmpl_val, force=False,
                            frame=None, region=None):
        """把 onnx 读废了的那一小块存下来。

        为什么必须存：真机上它交回来的是 '6171'（模板同一帧读到 61/71→可用 10），
        而我事后用同一个 ROI 重截却是 '68/71' 带斜杠 —— 说明这是**特定屏幕状态**下
        才掉的笔画，不存下当时那一块就永远复现不了，只能瞎猜预处理。
        只存数字胶囊（无账号信息），「onnx 没读出」每 2 次存一张、最多 200 张。
        force=True（两边不一致）不许走那个 1/2 节流：它稀有、每条都要人判谁对，
        而且和上面那类共用计数器就会被隔条丢掉 —— 10-17 05:57:38 模板=664 那条正是
        这么丢的，而它是"该不该让 ONNX 参与判定"这个决定唯一的现场证据。
        """
        d = os.environ.get("WOA_OCR_FAIL_DIR") or paths.workspace_path("tmp", "ocr_fail")
        n = getattr(self, '_ocr_fail_n', 0)
        self._ocr_fail_n = n + 1
        if n >= 400 or (n % 2 and not force):
            return
        try:
            if crop is None or not getattr(crop, 'size', 0):
                return
            os.makedirs(d, exist_ok=True)
            # 文件名只用 ASCII：cv2.imwrite 在 Windows 上遇到非 ASCII 路径会写出乱码名，
            # 事后连自己都 imdecode 不回来（第一批 19 张就是这么废了名字，只能靠 fromfile 捞）。
            tag = {"地勤": "staff", "花费": "cost", "塔台": "tower",
                   "黄底按钮": "button"}.get(what, "x")
            # isalnum() 对汉字也返回 True，而 rec 交回乱码时（'蹇僟'）汉字进了文件名，
            # cv2.imwrite 写出的就是 GBK 字节的乱码名，事后按名字捞不回来 —— 只留 ASCII。
            safe = "".join(ch for ch in (text or "")[:8]
                           if ch.isascii() and ch.isalnum()) or "empty"
            p = os.path.join(d, "%s#%03d_%s_%s_m%s_t%s_c%.2f.png"
                             % (time.strftime("%H%M%S"), n, tag, safe,
                                tmpl_val, self.instance_id, conf))
            cv2.imwrite(p, crop)
            # 同时存一张更大范围的上下文图：失败裁片的主 ROI 有时会把胶囊底部切掉，
            # 人标时看这张才能看到完整数字；精确裁片仍留给 OCR 回放。
            if frame is not None and region is not None:
                ctx = context_crop(frame, region, pad=40)
                if ctx is not None and getattr(ctx, "size", 0):
                    cv2.imwrite(p[:-4] + "_ctx.png", ctx)
        except Exception:
            pass

    def _staff_onnx_read(self, frame):
        """地勤胶囊的 ONNX 单读：主区 +6px，与影子同一块 crop。

        解析一律走 `_parse_staff_val` —— 分子/分母各 ≤3 位、分母后面还跟数字就算含糊、
        总数还要过 STAFF_TOTAL_SANITY。这套口径对 ONNX 同样生效：'68/714' 这种串在谁
        名下读出来都一样是含糊串，不能因为换了识别器就把 646 当可用人数放过去。"""
        text, conf = self.textocr.read_text(frame, self.REGION_GLOBAL_STAFF, pad=6)
        return self._parse_staff_val(text), conf, text or ""

    def check_global_staff(self, screen_image=None):
        """读全局可用地勤数。

        给整次回退阶梯加一道 0.9s 的闸：实测成功读只要 9ms，而六个外层区 × 每个
        内部六个候选 × 最多 ~10 个二值化变体 × ~11 个数字模板全跑完要 2.63s ——
        失败时那五六个外层区都是白工。真帧上把读取区故意偏移 40px 也只要第 1 个
        候选就救得回来（累计 835ms），所以这道闸不会把读得到的情况改成读不到。
        短缺模式下检查节奏是 0.6s，没有这道闸的话节奏会被这次 OCR 自己顶死。
        同一个办法塔台倒计时那条读法早就在用（_read_tower_times 的 deadline）。

        失败才投票（规格 §4）：真机上这条读法 1812 次成功 / 10 次失败，补两帧的
        代价摊到整个夜里几乎为零，而读出来的「本帧是不是坏帧」只有失败时才想知道。

        ONNX 优先短路（2026-11-01，照 _read_task_cost 的写法）：高置信直接返回，不再
        先跑一遍阶梯。省下的不是吞吐（阶梯成功只要几 ms），而是一条代码路径和失败
        那一次的 2.63s；低置信、读不出、模型不在三种情况照旧落回阶梯 + 共识帧 + 影子。
        """
        if (self.staff_decider_mode == "on" and screen_image is not None
                and getattr(screen_image, "shape", None) is not None
                and self.textocr.available() is not False):
            onnx_val, onnx_conf, onnx_text = self._staff_onnx_read(screen_image)
            if onnx_val is not None and onnx_conf >= CONF_THRESHOLD:
                self._staff_direct += 1
                if self._staff_direct == 1 or self._staff_direct % 20 == 0:
                    self.log("📊 [地勤判定] ONNX 高置信直过第 %d 次（本次 %r conf%.2f，"
                             "另有 %d 次走阶梯）"
                             % (self._staff_direct, onnx_val, onnx_conf, self._decider_n))
                return onnx_val
        frame_used = screen_image
        val = self._staff_ladder(screen_image)
        if val is None:
            good, note = self._frame_vote(screen_image)
            self.log("🔬 [坏帧] 地勤读取失败｜%s" % note)
            if good is not screen_image and good is not None:
                val = self._staff_ladder(good)
                frame_used = good
                if val is not None:
                    self.log("   -> 换共识帧后读出 %d" % val)
        shadow = self._ocr_shadow("地勤", frame_used, self.REGION_GLOBAL_STAFF,
                                  val, self._parse_staff_val)
        if shadow is not None and self.staff_decider_mode != "off":
            onnx_val, onnx_conf, onnx_text = shadow
            choice, why = choose_staff(val, onnx_val, onnx_conf)
            self._decider_n += 1
            if choice != val:
                self._decider_changed += 1
                self.log("🧪 [OCR裁判] 模板=%r onnx=%r conf%.2f 会选=%r（%s）"
                         % (val, onnx_val, onnx_conf, choice, why))
            if self._decider_n % 100 == 0:
                self.log("📊 [OCR裁判] %d 次：会改 %d（%s）"
                         % (self._decider_n, self._decider_changed,
                            self.staff_decider_mode))
            if self.staff_decider_mode == "on":
                val = choice
        return val

    def _cost_ladder(self, regions, screen_image, budget):
        """在给定的一帧上跑回退阶梯，不写日志。返回 (cost, tried, text, spent, cut)。"""
        t0 = time.time()
        deadline = t0 + budget
        text = ''
        tried = 0
        for i, region in enumerate(regions):
            text = self.ocr.recognize_number(region, mode='task',
                                             screen_image=screen_image) or ''
            tried = i + 1
            cost = self.ocr.parse_cost(text)
            if cost is not None:
                return cost, tried, text, time.time() - t0, False
            if time.time() >= deadline:
                return None, tried, text, time.time() - t0, True
        return None, tried, text, time.time() - t0, False

    def _read_task_cost(self, budget=0.9, screen_image=None, retry_budget=3.0):
        """读卡片上的地勤花费数字；读不到时**日志必须分型**，且坏帧要能救回来。

        闸和 check_global_staff 同一道（0.9s）：六个回退区只在读失败时才被跑满。
        但失败这一句以前只写「读取花费失败，盲做」，把两种完全不同的病混在一起：

        - `闸内未跑完`：0.9s 到点，候选区还没试完；
        - `全部候选落空`：六个区全跑完都没读出 —— 这一帧真的读不出来。

        13 点这一小时它占停机位轮次的 35/94 = 37%，不分开就查不下去。分型上线后
        真机 15/15 全是「闸内未跑完」，而且**全停在第 2 区**、耗时 1.19~1.44s。
        （「每个区各截一屏拖慢了」的假设已**证伪**：传帧下去耗时一位小数都没变。
        「0.9s 太紧」也被当年那个截断探针否掉了：22:48 截断#8 把闸后四区跑完仍无解。
        探针本身已于 2026-11-01 退役 —— ONNX 优先上线后它一次都没再触发过。）

        真凶是帧：00:12→00:45 的 8/8 次失败都是「手上这帧和之后两帧不一样、而那两帧
        彼此只差 0~31 像素」—— 屏幕在读取这一路里一直在变。所以这里加第二遍：投票判出
        本帧离群时，**就在共识帧上再跑一遍**，预算放大到 retry_budget，读得出就真用它。
        """
        regions = self._iter_region_fallbacks(self.REGION_TASK_COST, pad_x=12, pad_y=6)
        # ONNX 优先（2026-10-25）：高置信直接过，跳过模板阶梯 —— 那条阶梯的失败路径
        # 是 2.63s 的来源（六个回退区全落空）。跳过不会丢可读帧：花费双跑至今
        # 「模板独有 0」，模板从来没有救回过 ONNX 读不出的帧。
        if (self.cost_decider_mode == "on" and screen_image is not None
                and getattr(screen_image, "shape", None) is not None
                and self.textocr.available() is not False):
            onnx_cost, onnx_conf, onnx_text = self._cost_onnx_read(screen_image)
            if onnx_cost is not None and onnx_conf >= CONF_THRESHOLD:
                self._cost_direct += 1
                if self._cost_direct == 1 or self._cost_direct % 20 == 0:
                    self.log("📊 [花费判定] ONNX 高置信直过第 %d 次（本次 %r conf%.2f）"
                             % (self._cost_direct, onnx_cost, onnx_conf))
                return onnx_cost
        cost, tried, text, spent, cut = self._cost_ladder(regions, screen_image, budget)
        frame_used = screen_image
        if cost is None:
            good, note = self._frame_vote(screen_image)
            reason = "闸内未跑完 %d/%d 区 %.2fs" % (tried, len(regions), spent) if cut \
                else "全部候选落空 %d/%d 区 %.2fs" % (tried, len(regions), spent)
            self.log("⚠️ 读取花费失败，盲做（%s 末读到%r｜%s）" % (reason, text, note))
            if good is not None and good is not screen_image:
                # 本帧被判离群：共识帧是"屏幕已经停下"的那一张，值得再跑一遍（实测取它只花
                # 0.03s）。这一遍读得出就直接用 —— 比盲做后"验证失败 + 切下一任务"便宜。
                c2, tried2, text2, spent2, cut2 = self._cost_ladder(regions, good, retry_budget)
                if c2 is not None:
                    self.log("   -> 换共识帧后读出 %r（%.2fs 第 %d/%d 区）"
                             % (c2, spent2, tried2, len(regions)))
                    self._cost_rescued = getattr(self, '_cost_rescued', 0) + 1
                    cost, frame_used = c2, good
                else:
                    self.log("   -> 换共识帧仍读不出（%.2fs 跑到第 %d/%d 区%s 末读到%r）"
                             % (spent2, tried2, len(regions), "就被掐" if cut2 else "全落空", text2))
        shadow = self._ocr_shadow("花费", frame_used, self.REGION_TASK_COST,
                                  cost, self.ocr.parse_cost)
        # 模板与共识帧都空手时，低置信 ONNX 也比盲做便宜（盲做=白点一次+验证失败切任务）
        if (cost is None and self.cost_decider_mode == "on"
                and shadow is not None and shadow[0] is not None):
            self.log("🔬 [花费判定] 模板空手，用 onnx %r（文本%r conf%.2f）"
                     % (shadow[0], shadow[2], shadow[1]))
            cost = shadow[0]
        return cost

    def _cost_onnx_read(self, frame):
        """花费胶囊的 ONNX 单读：主区 +6px，与影子同一块 crop。"""
        x, y, w, h = self.REGION_TASK_COST
        pad = 6
        crop = frame[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad]
        if crop is None or not getattr(crop, "size", 0):
            return None, 0.0, ""
        text, conf = self.textocr.read(crop)
        val = self.ocr.parse_cost(text) if text else None
        return val, conf, text or ""

    def _note_frame(self, frame):
        """被动记账：把循环里本来就要取的那一帧喂进稳定度状态机。

        为什么不靠 `_wait_stable`：那条路挂在 `_verify_and_redirect` 里，而那个函数
        第一行就 `if self.enable_speed_mode: return True` —— 这份配置 speed_mode 是
        开的，真机上它一次都没跑过（它的汇总行写「N 次」，日志里 0 条；只有这里
        写「N 帧」的那 4 条）。改成"用已经在手上的帧"，零额外截图。

        这一版**只观察不拦点击**：先量清"点击落在稳帧还是不稳帧上"，再决定要不要拿
        它当闸门 —— 直接拦有可能把流程饿死（雷达画面一直有飞机在动）。
        真机 23:25 起 200 帧量到了：未稳 82~86%，相似度 p50 0.946~0.955、p95 1.000、
        最低 0.361。0.98 这道门五帧里过不去四帧，当闸门就是把每次开卡都变成等满预算。
        顺带把 `_last_thumb` 记在这里，`settle_sim` 才有数据来源。返回 (stable, sim)。
        """
        if frame is None:
            return False, None
        st = getattr(self, '_frame_stab', None)
        if st is None:
            st = self._frame_stab = FrameStability(sim_threshold=self.FRAME_STABLE_SIM,
                                                   need=self.FRAME_STABLE_NEED)
        sim_prev = st.last_similarity
        stable = st.is_stable(frame)
        self._last_thumb = _thumb(frame)
        self._stab_calls = getattr(self, '_stab_calls', 0) + 1
        if not stable:
            self._stab_unstable = getattr(self, '_stab_unstable', 0) + 1
        wq = getattr(self, '_stab_sims', None)
        if wq is None:
            from collections import deque
            wq = self._stab_sims = deque(maxlen=200)
        if sim_prev is not None:
            wq.append(sim_prev)
        if self._stab_calls % 50 == 0 and wq:
            srt = sorted(wq)
            self.log("📈 [稳定] %d 帧：未稳 %d（%.0f%%）相似度 p50 %.3f p95 %.3f 最低 %.3f"
                     % (self._stab_calls, self._stab_unstable,
                        100.0 * self._stab_unstable / self._stab_calls,
                        srt[len(srt) // 2],
                        srt[min(len(srt) - 1, int(len(srt) * 0.95))], srt[0]))
        return stable, sim_prev

    def _wait_stable(self, budget=0.6):
        """取一帧"画面已经稳住"的图；超预算就把最后一帧交出去。

        稳定是**偏好不是闸门**：截图本身要 0.4~1.4s，0.6s 常常只够看 1~2 眼，
        真把"必须稳定"当条件就会退化成什么都不干。所以超时照样往下走，但把
        等没等到、等了多久记下来 —— 每 50 次汇总一行，验收要看的就是这几个数。
        返回 (frame, stable, waited_s)。
        """
        st = FrameStability(sim_threshold=self.FRAME_STABLE_SIM,
                            need=self.FRAME_STABLE_NEED)
        t0 = time.time()
        frame = self.adb.get_screenshot()
        if frame is None:
            return None, False, time.time() - t0
        stable = st.is_stable(frame)
        frames = 1
        while not stable and (time.time() - t0) < budget:
            self.sleep(0.05)
            f2 = self.adb.get_screenshot()
            if f2 is None:
                break
            frames += 1
            frame = f2
            stable = st.is_stable(frame)
        waited = time.time() - t0
        # 存下这一帧的缩略图，给降落的 settle_sim 当"稳定后的那一帧"。
        # 存缩略图而不是原帧：原帧可能被下层复用/覆盖，230KB 的小图不会。
        self._last_thumb = _thumb(frame)
        self._stab_calls = getattr(self, '_stab_calls', 0) + 1
        if not stable:
            self._stab_unstable = getattr(self, '_stab_unstable', 0) + 1
        self._stab_wait_sum = getattr(self, '_stab_wait_sum', 0.0) + waited
        self._stab_frames = getattr(self, '_stab_frames', 0) + frames
        self._stab_worst = max(getattr(self, '_stab_worst', 0.0), waited)
        wq = getattr(self, '_stab_waits', None)
        if wq is None:
            from collections import deque
            wq = self._stab_waits = deque(maxlen=200)
        wq.append(waited)
        if self._stab_calls % 50 == 0:
            srt = sorted(wq)
            p50 = srt[len(srt) // 2]
            p95 = srt[min(len(srt) - 1, int(len(srt) * 0.95))]
            self.log("📈 [稳定] %d 次：未稳 %d（%.0f%%）p50 %.2fs p95 %.2fs 最长 %.2fs "
                     "平均取 %.1f 帧"
                     % (self._stab_calls, self._stab_unstable,
                        100.0 * self._stab_unstable / self._stab_calls,
                        p50, p95, self._stab_worst,
                        self._stab_frames / self._stab_calls))
        return frame, stable, waited

    def _verify_and_redirect(self, expected_status_img):
        if self.enable_speed_mode: return True
        status_map = [
            ('status_stand.png', self.handle_stand_task),
            ('status_takeoff.png', self.handle_takeoff_task),
            ('status_taxiing.png', self.handle_taxiing_task),
            ('status_approach.png', self.handle_approach_task),
            ('pending_approach.png', self.handle_approach_task),
            ('status_ice.png', self.handle_ice_task),
            ('status_doing.png', self.handle_vehicle_check_task)
        ]

        # 构建别名：属于同一 handler 的图标互为等价
        _handler_aliases = {}
        for img, h in status_map:
            _handler_aliases.setdefault(h, []).append(img)
        _expected_aliases = _handler_aliases.get(
            dict(status_map).get(expected_status_img), [expected_status_img])

        x, y, w, h = self.REGION_STATUS_TITLE

        def _scan_statuses(full_screen):
            specs = [(img, img, 0.7, (x, y, w, h)) for img, _ in status_map]
            # 第二道兜底：列表右栏那个红色 "--" 是第一道；这里再看卡片左下的按钮本体。
            # 全屏匹配（region=None），和 _landing_match 一样 —— 打的是同一个槽位。
            specs.append(('assign_route.png', 'assign_route.png',
                          self.ASSIGN_ROUTE_CONF, None))
            return self._batch_locate_on_screen(full_screen, specs)

        def _no_route(hits):
            """命中「指派航线」= 这架要玩家手动指派航线，脚本别碰它。"""
            if not hits.get('assign_route.png'):
                return False
            self.log("⏭ [跳过] 航班暂无航线（需手动指派航线），关闭窗口")
            self.close_window()
            return True

        # 以前是"两次取帧 + sleep(0.08)"硬重试：游戏在播动画/翻页时那两帧都是半成品，
        # 分数落在中间地带。现在改成"等到画面稳定，最多 0.6s"；超时也照用最后一帧。
        for attempt in range(2):
            full_screen, _stable, _waited = self._wait_stable(0.6)
            if full_screen is None: continue
            status_hits = _scan_statuses(full_screen)
            if _no_route(status_hits):
                return False
            # 接受期望图标或其别名
            if any(status_hits.get(alias) for alias in _expected_aliases):
                return True
            if attempt == 0:
                self.sleep(0.08)

        self.log(f"   -> 状态校验不匹配 ({expected_status_img})，尝试纠错...")
        full_screen = self.adb.get_screenshot()
        if full_screen is None: return False
        status_hits = _scan_statuses(full_screen)
        if _no_route(status_hits):
            return False
        found = next((img for img, _ in status_map if status_hits.get(img)), None)
        if found:
            for img, handler in status_map:
                if img == found:
                    if img == 'status_doing.png' and time.time() <= self.doing_task_forbidden_until:
                        self.log("   -> ⏳ Doing 任务尚在6秒冷却中，关闭窗口")
                        self.close_window()
                        return False
                    self.log(f"   -> ↪️ 自动跳转至: {img}")
                    try:
                        handler()
                    except TypeError:
                        handler(None)
                    return False
        # 过渡画面可能还未完全渲染，稍等后最终尝试
        self.sleep(0.15)
        full_screen = self.adb.get_screenshot()
        if full_screen is not None:
            status_hits = _scan_statuses(full_screen)
            if _no_route(status_hits):
                return False
            if status_hits.get(expected_status_img):
                return True
            # 任何已知状态都接受，自行跳转
            found = next((img for img, _ in status_map if status_hits.get(img)), None)
            if found:
                for img, handler in status_map:
                    if img == found:
                        if img == 'status_doing.png' and time.time() <= self.doing_task_forbidden_until:
                            self.log("   -> ⏳ Doing 任务尚在6秒冷却中，关闭窗口")
                            self.close_window()
                            return False
                        self.log(f"   -> ↪️ 自动跳转至: {img}")
                        try:
                            handler()
                        except TypeError:
                            handler(None)
                        return False
        self.log("   -> 未知状态，平滑退出")
        self.close_window()
        return False

    def _update_staff_tracker(self, val):
        if val is None:
            if self.last_read_success:
                self.log(f"⚠️ [状态监测] 可用地勤读取失败")
                self.last_read_success = False
            return
        if not self.last_read_success:
            self.log(f"📊 [状态监测] 读取恢复: {val}")
            self.last_read_success = True
            self.last_checked_avail_staff = val
        elif val != self.last_checked_avail_staff:
            if self.last_checked_avail_staff == -1:
                self.log(f"📊 [状态监测] 当前可用地勤: {val}")
            else:
                self.log(f"📊 [状态监测] 可用地勤: {self.last_checked_avail_staff} -> {val}")
            self.last_checked_avail_staff = val

    def _tower_crop(self, screen, slot):
        """塔台某槽的 ONNX crop：主区外扩 x+8 / y+4。判定与对账共用同一块才比得公平。"""
        x, y, w, h = self.TOWER_TIME_REGIONS[slot]
        crop = screen[max(0, y - 4):y + h + 4, max(0, x - 8):x + w + 8]
        return crop if getattr(crop, "size", 0) else None

    def _tower_onnx_read(self, screen, slot):
        """塔台倒计时的 ONNX 单读。

        返回 (秒数, conf, 原始串, crop)；模型不在、裁片为空、串解析不出都交回
        (None, 0.0, "", None)。"""
        crop = self._tower_crop(screen, slot)
        if crop is None:
            return None, 0.0, "", None
        text, conf = self.textocr.read(crop)
        secs = self.ocr.parse_tower_time(text) if text else None
        return secs, conf, text or "", crop

    @staticmethod
    def _tower_time_marked(text):
        """串里有没有小时/分钟标记。

        没有就是漏位的可疑形状 —— '8m35s' 被读成 '35s' 正是这个（少一个分钟位就少
        8 分钟，剩余时间偏小会让续延提前）。这种一律交给模板阶梯交叉核。"""
        t = (text or "").lower()
        return "h" in t or "m" in t

    def _read_delay_duration(self, frame):
        """滑条上「持续时间」的读数：ONNX 高置信且带分钟位优先，模板兜底。

        与塔台倒计时同一套两道闸（conf≥0.85 + 串里有 h/m）：这一处判错的方向是
        "以为已经滑到位了"，比慢半拍贵得多，所以无分钟位的形状照旧让模板再读一遍。
        返回 (秒数, 采用的原始串)。每次续延只读一次，所以不另设缓存。"""
        if frame is not None and self.textocr.available() is not False:
            text, conf = self.textocr.read_text(frame, self.DELAY_DURATION_OCR_REGION, pad=6)
            secs = self.ocr.parse_tower_time(text) if text else None
            if secs is not None and conf >= CONF_THRESHOLD and self._tower_time_marked(text):
                return secs, text or ""
        text = self.ocr.recognize_number(self.DELAY_DURATION_OCR_REGION, mode='task',
                                         screen_image=frame)
        return (self.ocr.parse_tower_time(text) if text else None), (text or "")

    def _tower_ladder_read(self, region, fast, deadline, screen):
        """原来那套模板阶梯：候选逐个读，取更大值。返回 (秒数, 读到的原始串集合)。"""
        best_secs = None
        raws = set()
        candidates = list(self._iter_region_fallbacks(region, pad_x=(8 if fast else 12), pad_y=4))
        if fast:
            candidates = candidates[:2]
        for candidate in candidates:
            if deadline is not None and time.time() >= deadline:
                break
            text = self.ocr.recognize_number(candidate, mode='task', screen_image=screen)
            if text:
                raws.add(text)
            secs = self.ocr.parse_tower_time(text)
            if secs is None:
                continue
            # 取更大值可减少 OCR 漏位把 8m35s 误读成 35s 的情况。
            if best_secs is None or secs > best_secs:
                best_secs = secs
        return best_secs, raws

    def _measure_tower_times(self, screen, fast=True, deadline=None):
        """在给定的一帧截图上识别四个控制器的倒计时，返回 (times, raw_by_slot)。

        判定顺序（2026-11-01 切 ONNX 优先，与花费/地勤同一档规则）：ONNX 高置信**且串里
        带 h/m 标记** → 直接采用、跳过模板阶梯；其余一律照旧跑阶梯并用阶梯的值（低置信
        ONNX 只在阶梯也空手时才补位）。切这一刀的理由是实测：真机一轮 4 槽模板阶梯 8.3 s
        （16:01 启动）与 9.6 s（15:37 续延），而同一帧上 ONNX 每槽只有几十毫秒。

        漏位防护没削：无 h/m 标记的串（'35s'）走阶梯交叉核，阶梯读出什么就用什么 ——
        那句"取更大值"注释防的就是这个，只是现在换成两道闸而不是一句 max。

        纯计算：只读 self.ocr / self.textocr 与几何候选，不碰 adb、不写共享状态，
        因此可以在子线程里跑（续延后的那次实测就是这么挪出主循环的）。"""
        times = [None, None, None, None]
        raw_by_slot = [set() for _ in range(4)]
        s = self._tower_src
        can_onnx = self.textocr.available() is not False
        for i, region in enumerate(self.TOWER_TIME_REGIONS):
            secs, conf, text, crop = None, 0.0, "", None
            if can_onnx and (deadline is None or time.time() < deadline):
                t0 = time.time()
                secs, conf, text, crop = self._tower_onnx_read(screen, i)
                s["read"] += 1
                s["ms"] += (time.time() - t0) * 1000
            s["n"] += 1
            if secs is not None and conf >= CONF_THRESHOLD and self._tower_time_marked(text):
                times[i], raw_by_slot[i] = secs, {text}
                s["onnx_high"] += 1
                continue
            tmpl_secs, tmpl_raw = self._tower_ladder_read(region, fast, deadline, screen)
            if tmpl_secs is not None:
                times[i], raw_by_slot[i] = tmpl_secs, tmpl_raw
                s["ladder_fallback"] += 1
            elif secs is not None and self._tower_time_marked(text):
                # 阶梯空手：带分钟位但分数不够的 ONNX 也比交回 None 便宜（None 只能等下一轮）。
                # 无分钟位的串（'35s'）不补 —— 那正是漏位形状，补进去就是把 8m35s 当 35s 用。
                times[i], raw_by_slot[i] = secs, {text}
                s["onnx_only"] += 1
            else:
                s["none"] += 1
            # 兜底这一路才双读对账：直采的那一路没有比较对象。模型根本不在的时候
            # 连对账都不做 —— 那条路要的就是"和切之前一模一样"。
            if can_onnx:
                self._tower_shadow(screen, i, tmpl_secs, deadline=deadline,
                                   onnx=(text, conf, secs, crop))
        if s["n"] >= s["printed"] + 20:
            # 按"跨过一个 20 槽的水位"打，不按 n%20==0：deadline 掐掉的轮次不满 4 槽，
            # 取模那条一路都可能永远差一格不出。
            s["printed"] = s["n"]
            fb = s["ladder_fallback"] + s["onnx_only"] + s["none"]
            self.log("📊 [塔台来源分桶] %d 槽：onnx直采 %d 阶梯兜底 %d 只有onnx %d 都读不出 %d"
                     "｜兜底率 %.0f%%｜onnx 均耗时 %.0fms（读 %d 次）"
                     % (s["n"], s["onnx_high"], s["ladder_fallback"], s["onnx_only"],
                        s["none"], 100.0 * fb / s["n"],
                        (s["ms"] / s["read"]) if s["read"] else 0.0, s["read"]))
        return times, raw_by_slot

    def _tower_shadow(self, screen, slot, tmpl_secs, deadline=None, onnx=None):
        """兜底那一路的双读对账：ONNX 与模板同框比一次，**不参与判定**。

        2026-11-01 起只在阶梯兜底时被叫到（ONNX 直采那一路没有比较对象）。与地勤双跑
        同一套口径：不一致与单边读出都要留现场（存精确裁片 + 上下文图），不然"该不该
        切"就只能靠嘴。诊断行一律 🔬/📊 —— 告警符和"超"字样的词会喂防卡死计数。

        `onnx=(文本, conf, 秒数, crop)` 由调用方把刚读过的那份递进来：同一帧同一块
        crop，没有再读一遍的必要。不递就自己读一次（老调用方照旧）。
        """
        if screen is None or not getattr(screen, "shape", None) or len(screen.shape) < 2:
            return
        if deadline is not None and time.time() >= deadline:
            return
        if onnx is not None:
            text, conf, secs, crop = onnx
            ms = 0.0
            if crop is None:
                return
        else:
            if self.textocr.available() is False:
                return
            crop = self._tower_crop(screen, slot)
            if crop is None:
                return
            t0 = time.time()
            text, conf = self.textocr.read(crop)
            ms = (time.time() - t0) * 1000
            secs = self.ocr.parse_tower_time(text) if text else None
        s = self._tower_shadow_st
        s["n"] += 1
        s["ms"] += ms
        if tmpl_secs is not None and secs is not None:
            if tmpl_secs == secs:
                s["agree"] += 1
            else:
                s["diff"] += 1
                self.log("🔬 [塔台影子] 槽%d 模板=%ss onnx=%ss(文本%r conf%.2f) 不一致"
                         % (slot + 1, tmpl_secs, secs, text, conf))
                self._save_ocr_fail_crop("塔台", crop, text, conf, tmpl_secs,
                                         force=True, frame=screen,
                                         region=self.TOWER_TIME_REGIONS[slot])
        elif tmpl_secs is None and secs is not None:
            s["onnx_only"] += 1
            self.log("🔬 [塔台影子] 槽%d 模板没读出，onnx 读出 %ss（文本%r conf%.2f）"
                     % (slot + 1, secs, text, conf))
        elif tmpl_secs is not None:
            s["tmpl_only"] += 1
            self.log("🔬 [塔台影子] 槽%d onnx 没读出（模板=%ss 文本%r conf%.2f）"
                     % (slot + 1, tmpl_secs, text, conf))
            self._save_ocr_fail_crop("塔台", crop, text, conf, tmpl_secs,
                                     frame=screen, region=self.TOWER_TIME_REGIONS[slot])
        else:
            s["both_none"] += 1
        if s["n"] % 20 == 0:
            self.log("📊 [塔台影子] %d 槽：一致 %d 不一致 %d 只有模板 %d 只有onnx %d "
                     "都读不出 %d｜均耗时 %.0fms"
                     % (s["n"], s["agree"], s["diff"], s["tmpl_only"],
                        s["onnx_only"], s["both_none"], s["ms"] / s["n"]))

    def _read_tower_times(self, open_menu=True, fast=False, budget_start=None, budget_sec=None):
        """OCR 读取四个控制器的倒计时，返回 [秒数, ...] 列表（读取失败的为 None）
        open_menu=True 时智能判断是否需要关窗再打开塔台菜单；False 时假设菜单已打开。
        注意：此方法不关闭菜单，由调用方负责。"""
        def _budget_exhausted(guard=0.0):
            if budget_start is None or budget_sec is None:
                return False
            return (time.time() - budget_start) >= max(0.0, budget_sec - guard)

        if open_menu:
            # 快速模式下尽量避免关窗，优先直接尝试打开塔台菜单。
            if not fast:
                if self._is_tower_icon_visible():
                    self.log("🗼 [塔台] 塔台图标可见，直接打开菜单...")
                else:
                    self.log("🗼 [塔台] 塔台图标不可见，先关闭窗口...")
                    self.close_window()
                    self.sleep(0.25)
            if not self._open_tower_menu(fast=fast, budget_start=budget_start, budget_sec=budget_sec):
                return [None, None, None, None]
        else:
            if not fast:
                self.log("🗼 [塔台] 菜单已打开，直接读取...")
        times = [None, None, None, None]
        raw_by_slot = [set() for _ in range(4)]
        passes = 1 if fast else 2
        deadline = (budget_start + budget_sec - 0.15) \
            if (budget_start is not None and budget_sec is not None) else None
        # 这一步会独占主循环十几秒且中间没有输出，不报一声容易被当成卡死
        ocr_start = time.time()
        self.log("🗼 [塔台] 正在 OCR 识别 4 个控制器的倒计时，约需 5-15 秒，请稍候…")
        for _ in range(passes):
            if _budget_exhausted(guard=0.2):
                break
            screen = self.adb.get_screenshot()
            if screen is None:
                self.log("🗼 [塔台] ⚠️ 截图失败，无法读取控制器时间")
                continue
            new_times, new_raw = self._measure_tower_times(screen, fast=fast, deadline=deadline)
            for i in range(4):
                raw_by_slot[i] |= new_raw[i]
                if new_times[i] is not None and (times[i] is None or new_times[i] > times[i]):
                    times[i] = new_times[i]
            if all(v is not None for v in times):
                break
            if not fast:
                self.sleep(0.12)
            else:
                self.sleep(0.03)

        if not fast:
            for i in range(4):
                if times[i] is not None:
                    self.log(f"   塔台控制器 {i+1}: {times[i]}s")
                else:
                    raw_preview = ", ".join(sorted(raw_by_slot[i])) if raw_by_slot[i] else "无"
                    self.log(f"   塔台控制器 {i+1}: 无有效数字 (raw={raw_preview})")
        spent = time.time() - ocr_start
        got = [t for t in times if t is not None and t > 0]
        if got:
            # 记下这次实测值：红灯路径不再前读，靠它推算续延基线
            self._tower_last_remaining = min(got)
            self._tower_last_remaining_ts = time.time()
        self.log("🗼 [塔台] 倒计时 OCR 完成，读到 %d/4，用时 %.1fs"
                 % (len(got), spent))
        return times

    def _handle_server_error_popup(self, force=False):
        """处理游戏内部错误弹窗，检测到 `error_ok.png` 时自动点击“好的”。"""
        now = time.time()
        if not force and now - self._last_error_popup_check_ts < self._error_popup_check_interval:
            return False
        self._last_error_popup_check_ts = now

        screen = self.adb.get_screenshot()
        ok_pos = self._locate_on_screen('error_ok.png', screen, confidence=0.75)
        if not ok_pos:
            return False

        if self.enable_error_restart:
            if self._count_server_error():
                return True  # 已触发游戏重启，弹窗随进程消失，无需再点
        self.log("⚠️ [异常弹窗] 检测到服务器错误弹窗，正在点击“好的”关闭...")
        for _ in range(3):
            self.adb.click(ok_pos[0], ok_pos[1], random_offset=8)
            self.sleep(0.18)
            next_screen = self.adb.get_screenshot()
            next_ok = self._locate_on_screen('error_ok.png', next_screen, confidence=0.75)
            if not next_ok:
                self.log("✅ [异常弹窗] 错误弹窗已关闭")
                return True
            ok_pos = next_ok
        self.log("⚠️ [异常弹窗] 尝试关闭失败，将在后续循环继续处理")
        return True

    def _count_server_error(self):
        """错误弹窗计数：窗口时间内累计，达到阈值触发一次游戏重启。
        返回 True 表示本轮已触发重启。"""
        now = time.time()
        if now - self._server_error_window_start > self.error_restart_window_min * 60:
            self._server_error_window_start = now
            self._server_error_count = 0
        self._server_error_count += 1
        self.log(f"⚠️ [异常弹窗] {self.error_restart_window_min} 分钟内第 {self._server_error_count}/{self.error_restart_threshold} 次服务器错误")
        if self._server_error_count >= self.error_restart_threshold:
            self._server_error_count = 0
            self._server_error_window_start = 0.0
            self._restart_game()
            return True
        return False

    def _force_stop_game(self):
        """force-stop 后重新拉起游戏。返回 True 表示启动命令已发出。"""
        try:
            r = self.adb.run_cmd(["shell", "am", "force-stop", self.GAME_PACKAGE], timeout=15)
            if r is None or getattr(r, "returncode", 1) != 0:
                return False
            self.sleep(2.0)
            r = self.adb.run_cmd(["shell", "monkey", "-p", self.GAME_PACKAGE,
                                  "-c", "android.intent.category.LAUNCHER", "1"], timeout=20)
            return r is not None and getattr(r, "returncode", 1) == 0
        except Exception as e:
            self.log(f"🚨 [自动重启] 启动命令异常: {e}")
            return False

    def _wait_for_template(self, template_name, region, timeout_sec, threshold=0.8):
        """轮询截图等待模板出现，返回命中位置 (x, y)；超时返回 None。"""
        t0 = time.time()
        while time.time() - t0 < timeout_sec:
            if not self.running or self.paused:
                return None
            screen = self.adb.get_screenshot_cached(max_age_ms=200)
            if screen is not None:
                pos = self._locate_on_screen(template_name, screen, confidence=threshold, region=region)
                if pos:
                    return pos
            time.sleep(1.0)
        return None

    def _click_and_wait_next(self, click_tpl, click_region, next_tpl, next_region,
                             next_threshold=0.8, max_clicks=5, per_wait=15, log_name=""):
        """点击按钮并等待下一页锚点出现；冷启动后游戏可能吞掉前几次点击，未出现则重点击。"""
        for attempt in range(1, max_clicks + 1):
            if not self.running or self.paused:
                return False
            screen = self.adb.get_screenshot_cached(max_age_ms=200)
            pos = None
            if screen is not None:
                pos = self._locate_on_screen(click_tpl, screen, confidence=0.8, region=click_region)
            if pos:
                if attempt > 1:
                    self.log(f"🔄 [自动重启] {log_name}第 {attempt} 次点击...")
                self.adb.click(pos[0], pos[1], random_offset=4)
            else:
                self.log(f"🚨 [自动重启] 未找到按钮 {click_tpl}（第 {attempt}/{max_clicks} 次）")
            t0 = time.time()
            while time.time() - t0 < per_wait:
                if not self.running or self.paused:
                    return False
                s = self.adb.get_screenshot_cached(max_age_ms=200)
                if s is not None and self._locate_on_screen(next_tpl, s, confidence=next_threshold, region=next_region):
                    return True
                time.sleep(1.0)
        self.log(f"🚨 [自动重启] {max_clicks} 次点击后仍未等到下一页锚点")
        return False

    def _restart_game(self):
        """自动重启游戏：force-stop → 标题页「开始」→ 机场选择页「开始」→ 主界面。

        每一步之间响应暂停/停止；任一步失败则中止，交由主循环状态机自行归位。"""
        self.log("🚨 [自动重启] 服务器错误频繁，开始自动重启游戏（全程约 1-2 分钟）...")
        if not self._force_stop_game():
            self.log("🚨 [自动重启] force-stop/拉起失败，放弃本轮重启")
            return False
        if not self._wait_for_template("game_start.png", self.GAME_START_ROI, 120):
            self.log("🚨 [自动重启] 未检测到游戏标题页（120s），重试一次 force-stop")
            if not self._force_stop_game():
                return False
            if not self._wait_for_template("game_start.png", self.GAME_START_ROI, 60):
                self.log("🚨 [自动重启] 重试后仍未检测到标题页，放弃本轮重启")
                return False
        self.log("🎮 [自动重启] 已到标题页，点击「开始」...")
        if not self._click_and_wait_next("game_start.png", self.GAME_START_ROI,
                                         "airport_start.png", self.AIRPORT_START_ROI,
                                         log_name="标题页「开始」"):
            return False
        if not self.running or self.paused:
            return False
        self.log("🎮 [自动重启] 已选择机场，点击「开始」进场...")
        if not self._click_and_wait_next("airport_start.png", self.AIRPORT_START_ROI,
                                         "main_dock_tower.png", self.ROUTE_DOCK_ROI,
                                         next_threshold=0.85, per_wait=20, log_name="机场「开始」"):
            return False
        # 重启完成后复位防卡死计时，让主循环重新接管
        self.last_seen_main_interface_time = time.time()
        self.last_periodic_check_time = 0.0
        self.last_window_close_time = time.time()
        self.log("✅ [自动重启] 游戏已重启并回到主界面，恢复自动化")
        return True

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
        """点击(577,822)打开塔台菜单，并校验 tower_1.png 是否出现，返回 True/False。

        先确认菜单没有打开：塔台图标是开关式的，菜单已开时再点一次会把它关掉，
        这正是上一轮误判失败 → 关窗 → 下一轮点击的自锁来源。"""
        max_attempts = 1 if fast else 2
        verify_wait = 0.7 if fast else 1.2
        retry_wait = 0.12 if fast else 0.5
        for attempt in range(max_attempts):
            if budget_start is not None and budget_sec is not None \
                    and (time.time() - budget_start) >= budget_sec - 0.2:
                break
            if self._tower_menu_shown(0.0, budget_start=budget_start, budget_sec=budget_sec):
                return True
            self.adb.click(577, 822)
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

    def _init_tower_countdown(self):
        """启动时读取塔台倒计时，判断哪些控制器活跃，设置定时器。
        先通过 tower.png 可见性 + 像素灰度判断塔台是否关闭，避免不必要的菜单操作。"""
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
            return
        self._tower_active_slots = active
        self._tower_disabled = False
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

    def _tower_check_should_run(self):
        """塔台检查这一圈该不该跑。

        归生命周期模块管，但**自动续延开着就必须跑**：续延开关和生命周期模块是两个
        独立开关，只认后者的话，用户开了续延、关了生命周期，启动时那句
        「马上尝试全部激活」就成了空头支票（2026-11-01 的现场正是这样）。
        「塔台全开仅停机位」同理：筛选每 15s 读 _tower_active_slots，而启动/小退会
        不受门控地写它；复查被门挡掉的话缓存只写不刷，塔台到期后筛选仍拿旧值
        强制模式2（2026-11-08 现场：lifecycle 关+续延关+仅停机位开）。
        纯监控（三个开关都关）仍然跟着生命周期模块走。"""
        return (self._is_module_enabled('lifecycle') or self.enable_auto_delay
                or self.enable_filter_stand_only_when_tower_open)

    def _check_tower_countdown(self):
        """定期检查塔台倒计时：
        - 监控模式（开关关闭）: 打开菜单确认塔台状态，更新活跃槽位
        - 续延模式（开关开启）: 到间隔 → 打开菜单 → 校准 → 点击「全部激活」"""
        monitor_start = time.time()
        monitor_budget = self.TOWER_READ_MAX_SEC

        # 先收账：上一轮丢给后台的续延实测，结果回来了就据此校正排程
        self._collect_tower_async_measure()

        if self._tower_delay_deadline <= 0:
            if self.enable_auto_delay:
                try:
                    self._init_tower_countdown()
                except Exception as e:
                    self.log(f"🗼 [塔台] ⚠️ 重新初始化失败: {e}")
            # 塔台关闭不再是终态：靠 deadline 退避节流，到点仍要复查（可能已被玩家打开）
            if self._tower_delay_deadline <= 0:
                return False
        if time.time() < self._tower_delay_deadline:
            return False
        if not self._is_main_interface_ready(retries=1, interval=0.08):
            self._tower_delay_deadline = time.time() + 8.0
            self.log("🗼 [塔台] 不在主界面，延后 8s")
            return False
        if not self._is_tower_icon_visible():
            # 快速重试只给前两次（多半是被弹窗临时遮挡），之后转为长退避，
            # 否则塔台长时间不可见时会变成每 5s 一条的刷屏热循环
            self._tower_icon_miss += 1
            wait = (5.0 if self._tower_icon_miss <= 2 else self.TOWER_ICON_RETRY_SEC)
            self._tower_delay_deadline = time.time() + wait
            self.log("🗼 [塔台] 未检测到塔台图标（连续第 %d 次），%.0fs 后重试"
                     % (self._tower_icon_miss, wait))
            return False
        self._tower_icon_miss = 0
        self._tower_delay_deadline = 0.0

        # ─── 打开菜单：两个模式共用，失败时单独退避，不与"读到空"混为一谈 ───
        self.log("🗼 [塔台] %s到期，打开菜单..."
                 % ("延时续延" if self.enable_auto_delay else "状态监控"))
        if not self._open_tower_menu(fast=True, budget_start=monitor_start,
                                     budget_sec=monitor_budget):
            self._tower_open_fail_streak += 1
            wait = min(8.0 * (2 ** (self._tower_open_fail_streak - 1)), self.TOWER_OFF_RETRY_SEC)
            self._tower_delay_deadline = time.time() + wait
            self.log("🗼 [塔台] 菜单打不开（连续第 %d 次），%.0fs 后重试；"
                     "不据此判定塔台状态，也不计入续延失败"
                     % (self._tower_open_fail_streak, wait))
            self._close_tower_menu(fast=True)
            return True
        self._tower_open_fail_streak = 0
        times = self._read_tower_times(open_menu=False, fast=True,
                                       budget_start=monitor_start, budget_sec=monitor_budget)

        # ─── 监控模式：仅确认塔台状态 ───
        if not self.enable_auto_delay:
            active = [t is not None and t > 0 for t in times]
            active_count = sum(active)
            self.log(f"🗼 [塔台] OCR: {times}，活跃: {active_count}/4")

            if active_count == 0:
                if any(t is None for t in times) and any(self._tower_active_slots):
                    self._tower_none_read_count += 1
                    if self._tower_none_read_count >= 3:
                        self.log("🗼 [塔台] 连续3次OCR空，判定塔台已关闭")
                        self._tower_disabled = True
                        self._tower_active_slots = [False, False, False, False]
                        self._tower_none_read_count = 0
                        # 全关不是终态：不排退避的话 deadline 留 0，复查跑一次就死
                        self._tower_delay_deadline = time.time() + self.TOWER_OFF_RETRY_SEC
                        if self._tower_was_active and self.enable_cancel_stand_filter:
                            self._tower_off_force_mode1 = True
                    else:
                        self._tower_delay_deadline = time.time() + 8.0
                        self._close_tower_menu(fast=True)
                        return True
                else:
                    self._tower_none_read_count = 0
                    self._tower_disabled = True
                    self._tower_active_slots = [False, False, False, False]
                    self.log("🗼 [塔台] 全部关闭")
                    # 与 _handle_tower_found_closed 同口径：长退避后仍要复查
                    self._tower_delay_deadline = time.time() + self.TOWER_OFF_RETRY_SEC
                    if self._tower_was_active and self.enable_cancel_stand_filter:
                        self._tower_off_force_mode1 = True
            else:
                self._tower_none_read_count = 0
                self._tower_active_slots = active
                valid_times = [t for t, a in zip(times, active) if a]
                max_time = max(valid_times)
                self._tower_delay_deadline = time.time() + max_time + 10
                slots_str = ",".join(str(i+1) for i, a in enumerate(active) if a)
                self.log(f"🗼 [塔台] 活跃: [{slots_str}]，{int(max_time)}s 后再次确认")
            self._close_tower_menu(fast=True)
            return True

        # ─── 延时模式：到期 → 全部激活 → OCR 验证 ───
        active = [t is not None and t > 0 for t in times]
        if sum(active) == 0:
            if any(t is None for t in times) and any(self._tower_active_slots):
                # 菜单确认已打开却一行数字都没读到，是 OCR 异常而非塔台关闭
                self._tower_none_read_count += 1
                wait = max(self.DELAY_SKIP_RETRY_SEC,
                           8.0 * self._tower_none_read_count)
                self._tower_delay_deadline = time.time() + wait
                self.log("🗼 [塔台] ⚠️ 菜单内没读到倒计时（连续第 %d 次），%.0fs 后重试"
                         % (self._tower_none_read_count, wait))
                self._close_tower_menu(fast=True)
                return True
            self._tower_active_slots = [False, False, False, False]
            self.log("🗼 [塔台] 检测到塔台已关闭")
            if self._tower_was_active and self.enable_cancel_stand_filter:
                self._tower_off_force_mode1 = True
            if self.enable_no_takeoff_mode:
                # 不起飞模式刻意只开 4 号控制器，不自动全开
                self._handle_tower_found_closed(menu_open=True)
                return True
            # 自动续延已开启 → 塔台关闭不是终态，继续往下走「全部激活」把它开起来
            self._tower_disabled = False

        self._tower_none_read_count = 0
        self._tower_active_slots = active
        self.log(f"🗼 [塔台] 活跃: {[i+1 for i,a in enumerate(active) if a]}，OCR: {times}")

        # ─── 校准：剩余时间已够撑到下一轮就不动手，避免把银币花在用不上的时长上 ───
        interval_sec = self._delay_interval_minutes() * 60
        valid_times = [t for t, a in zip(times, active) if a and t is not None and t > 0]
        if valid_times and min(valid_times) >= interval_sec + self.DELAY_CALIBRATE_MARGIN_SEC:
            wait = self._tower_wait_from_remaining(min(valid_times))
            self._tower_delay_deadline = time.time() + wait
            self.log(f"🗼 [塔台] 最短剩余 {int(min(valid_times))}s 够撑到下一轮，"
                     f"本轮跳过（省银币），{wait}s 后再看")
            self._close_tower_menu(fast=True)
            return True

        # 执行「全部激活」
        self.log(f"🗼 [塔台] 到期续延：本次延长 {interval_sec // 60} 分钟")
        # 把刚读到的值当基线传下去，省掉续延流程里那次重复读
        self._perform_tower_delay(menu_already_open=True, baseline_times=times)
        self._close_tower_menu(fast=True)

    # ========== 塔台延时：全部激活策略 ==========

    # 「全部激活」面板底部动作按钮所在的带（逻辑坐标 x, y, w, h）
    TOWER_ACTION_BAND = (400, 760, 700, 100)
    TOWER_ACTION_MIN_AREA = 800

    def _find_tower_action_button(self, screen):
        """定位「全部激活」面板底部的黄色动作按钮，返回逻辑坐标 (x, y)；找不到返回 None。

        按钮文字随塔台状态变化（未激活时是「激活」，已激活时是「延长」），位置还会随档位
        左右移动（10 分钟档右侧多一个「观看广告」按钮会把动作按钮挤到左边），
        所以按黄色实心连通块来找，而不是模板或固定坐标。
        """
        if screen is None:
            return None
        x0, y0, w, h = self.TOWER_ACTION_BAND
        zone = screen[y0:y0 + h, x0:x0 + w]
        if zone.size == 0 or zone.ndim != 3:
            return None
        b = zone[:, :, 0].astype(int)
        g = zone[:, :, 1].astype(int)
        r = zone[:, :, 2].astype(int)
        mask = (((r > 170) & (g > 120) & (b < 120) & ((g - b) > 60))).astype(np.uint8)
        num, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
        best_area, best_box = 0, None
        for i in range(1, num):
            area = int(stats[i, cv2.CC_STAT_AREA])
            bw, bh = int(stats[i, cv2.CC_STAT_WIDTH]), int(stats[i, cv2.CC_STAT_HEIGHT])
            if area <= best_area or area < self.TOWER_ACTION_MIN_AREA or bh < 20:
                continue
            best_area = area
            best_box = (int(stats[i, cv2.CC_STAT_LEFT]), int(stats[i, cv2.CC_STAT_TOP]), bw, bh)
        if best_box is None:
            return None
        bx, by, bw, bh = best_box
        return x0 + bx + bw // 2, y0 + by + bh // 2

    def _find_slider_knob(self):
        """在持续时间滑条 ROI 内找绿色滑钮，返回逻辑坐标 (x, y)；找不到返回 (None, None)。"""
        import numpy as np
        screen = self.adb.get_screenshot()
        if screen is None:
            return None, None
        x0, y0, w, h = self.DELAY_SLIDER_KNOB_ROI
        zone = screen[y0:y0 + h, x0:x0 + w]
        g, r, b = zone[:, :, 1].astype(int), zone[:, :, 2].astype(int), zone[:, :, 0].astype(int)
        ys, xs = ((g > 140) & (g > r * 1.2) & (g > b * 1.2)).nonzero()
        if len(ys) < 20:
            return None, None
        return x0 + int(xs.mean()), y0 + int(ys.mean())

    def _set_delay_slider(self, minutes):
        """把持续时间滑条拖到 minutes 分钟（游戏物理上限 120 分钟，超过按上限处理）。

        慢拖 1200ms（快滑会被滑条弹回），OCR 读「持续时间」校验，
        偏差超一档自动微调一次；仍失败则按游戏滑条记忆档延长（仅日志提示）。
        返回 True 表示滑条已定位到目标档位。"""
        minutes = max(10, min(120, int(minutes)))
        x_left, x_right = self.DELAY_SLIDER_TRACK_X
        y = self.DELAY_SLIDER_Y
        target_x = int(x_left + (minutes - 10) / 110.0 * (x_right - x_left))
        tdx, tdy = self.adb._logical_to_device_point(target_x, y)
        for attempt in (1, 2):
            kx, ky = self._find_slider_knob()
            if kx is None:
                self.log("   🗼 ⚠️ 未找到持续时间滑条绿钮，按游戏记忆档延长")
                return False
            start = max(x_left, min(x_right, kx))
            sdx, sdy = self.adb._logical_to_device_point(start, ky)
            self.adb.run_cmd(["shell", "input", "swipe",
                              str(sdx), str(sdy), str(tdx), str(tdy), "1200"], timeout=10)
            self.sleep(0.8)
            secs, dtext = self._read_delay_duration(self.adb.get_screenshot())
            if secs is not None and abs(secs - minutes * 60) <= 300:
                self.log(f"   🗼 持续时间已设为 {minutes} 分钟")
                return True
            if attempt == 1:
                self.log("   🗼 滑条校验偏差 (期望 %dm, 实际 %ss 读到%r)，微调重试..."
                         % (minutes, secs, dtext))
            else:
                self.log(f"   🗼 ⚠️ 滑条未能定位到 {minutes}m，按游戏记忆档延长")
        return False

    def _reliable_click(self, x, y):
        """run_cmd 直连点击（逻辑坐标），绕开可能静默失效的长连接通道。"""
        dx, dy = self.adb._logical_to_device_point(int(x), int(y))
        self.adb.run_cmd(["shell", "input", "tap", str(dx), str(dy)], timeout=10)

    def _do_delay_all(self, target_minutes=None):
        """点击「全部激活」按钮并确认延时弹窗。返回 True/False。
        流程：全部激活 → 一次确认(delay/delay_1「延长」) → 二次确认(yes.png「是」)。
        target_minutes：续延间隔（分钟），>0 时点「延长」前先把持续时间滑条拖到该档位。
        所有关键点击走 run_cmd 直连（长连接通道会静默吞点击），且「延长」点击带
        「校验是弹窗出现、未出现则重点」循环；二次确认必须看到过「是」并确认其消失
        才算成功，杜绝弹窗从未出现也误判成功的假阳性。"""
        self.log("   🗼 点击「全部激活」按钮")
        bx, by = self.TOWER_DELAY_ALL_BTN
        self._reliable_click(bx, by)
        self.sleep(0.5)

        # ── 第一阶段：等「延长」弹窗出现 → 拖滑条 → 点「延长」→ 等「是」弹窗出现 ──
        t0 = time.time()
        first_ok = False
        extend_clicks = 0
        while time.time() - t0 < 15.0 and extend_clicks < 3:
            self._check_running()
            screen = self.adb.get_screenshot()
            if screen is None:
                self.sleep(0.2)
                continue
            if self._locate_on_screen('yes.png', screen, confidence=0.75):
                first_ok = True  # 「是」弹窗已出现，直接进第二阶段
                break
            pos = None
            for btn in ('delay.png', 'delay_1.png'):
                pos = self._locate_on_screen(btn, screen, confidence=0.75)
                if pos:
                    break
            if not pos:
                # 塔台未激活时面板上没有「延长」按钮，只有一个黄色「激活」按钮
                pos = self._find_tower_action_button(screen)
                if pos:
                    self.log("   🗼 未找到「延长」按钮，改点黄色动作按钮（塔台应为未激活）")
            if pos:
                if target_minutes:
                    self._set_delay_slider(target_minutes)
                extend_clicks += 1
                self.log(f"   🗼 点击「延长」（第 {extend_clicks}/3 次）")
                self._reliable_click(pos[0], pos[1])
                wt = time.time()
                while time.time() - wt < 2.5:
                    self._check_running()
                    screen = self.adb.get_screenshot()
                    if screen is not None and self._locate_on_screen('yes.png', screen, confidence=0.75):
                        first_ok = True
                        break
                    self.sleep(0.2)
                if first_ok:
                    break
            self.sleep(0.2)
        if not first_ok:
            self.log("   🗼 ⚠️ 一次确认弹窗未出现/延长未生效")
            return False

        # ── 第二阶段：二次确认（yes.png「是」）——看到过并确认消失才算成功 ──
        self.sleep(0.4)
        t1 = time.time()
        second_ok = False
        yes_seen = False
        while time.time() - t1 < 6.0:
            self._check_running()
            screen = self.adb.get_screenshot()
            if screen is None:
                self.sleep(0.2)
                continue
            yes_pos = self._locate_on_screen('yes.png', screen, confidence=0.75)
            if yes_pos:
                yes_seen = True
                self.log("   🗼 点击二次确认 (yes.png)")
                self._reliable_click(yes_pos[0], yes_pos[1])
                self.sleep(0.5)
                verify = self.adb.get_screenshot()
                if verify is not None and not self._locate_on_screen('yes.png', verify, confidence=0.75):
                    second_ok = True
                    break
            self.sleep(0.25)

        if second_ok:
            self.log("   🗼 ✅ 二次确认完成")
            return True

        # ── 兜底：确实看到过「是」且所有弹窗已自行消失，才视为成功 ──
        screen = self.adb.get_screenshot()
        if yes_seen and screen is not None:
            has_popup = any(self._locate_on_screen(btn, screen, confidence=0.75)
                            for btn in ('delay.png', 'delay_1.png', 'yes.png'))
            if not has_popup:
                self.log("   🗼 ℹ️ 确认弹窗已自行消失，视为成功")
                return True

        self.log("   🗼 ⚠️ 二次确认超时")
        return False

    def _read_tower_times_fast(self):
        """读一次四个控制器的倒计时（菜单需已打开）。"""
        return self._read_tower_times(open_menu=False, fast=True,
                                      budget_start=time.time(),
                                      budget_sec=self.TOWER_READ_MAX_SEC)

    def _delay_grew(self, pre_times, post_times):
        """比较续延前后：任意控制器倒计时变长即 True，读得出且都没变长 False，
        两边都读不出 None（无法判断）。

        刻意不限定在"已知活跃槽位"上：误判成失败会触发重点「全部激活」，可能重复花
        银币；误判成成功只是少重试一次，下一轮还会按实测剩余重新排程。宁可宽松。"""
        comparable = False
        for i in range(4):
            before, after = pre_times[i], post_times[i]
            if after is None or after <= 0:
                continue
            if before is None or before <= 0:
                # 原本读不到数字（塔台未激活）：能读到正数就是开起来了
                self.log(f"🗼 OCR验证: 控制器{i+1} 无→{after}s ✅")
                return True
            comparable = True
            if after > before:
                self.log(f"🗼 OCR验证: 控制器{i+1} {before}s→{after}s ✅")
                return True
        return False if comparable else None

    def _read_and_check_delay(self, pre_times):
        """等一帧后读倒计时并与基线比较，返回 (是否已上账, 读到的时间列表)。"""
        self.sleep(0.6)
        post_times = self._read_tower_times_fast()
        return self._delay_grew(pre_times, post_times) is True, post_times

    def _start_tower_async_measure(self, pre_times, target, baseline_ts):
        """把续延后的那次实测丢到子线程：截图仍在主线程拿（菜单还开着），
        识别的 8~10 秒不占主循环。截图失败返回 False，调用方退回同步读。"""
        if self._tower_async and not self._tower_async.get("done"):
            return False     # 已有一个在跑：这次改同步读，别让在途结果被覆盖丢掉
        frame = self.adb.get_screenshot()
        if frame is None:
            return False
        self._tower_async = {"frame": frame, "pre": list(pre_times), "target": target,
                             "baseline_ts": baseline_ts, "started": time.time(),
                             "times": None, "done": False}
        threading.Thread(target=self._tower_async_worker, daemon=True).start()
        return True

    def _tower_async_worker(self):
        job = self._tower_async
        if not job:
            return
        try:
            times, _ = self._measure_tower_times(job["frame"], fast=True)
        except Exception as exc:
            times = [None, None, None, None]
            job["error"] = repr(exc)      # 不在子线程里 log()，交回主线程再打
        job["times"] = times
        job["done"] = True      # 结果先落位再置标志，主线程见 done 即可安全取

    def _collect_tower_async_measure(self):
        """取回后台识别结果并据此校正排程；返回是否处理了一个结果。"""
        job = self._tower_async
        if not job:
            return False
        if not job["done"]:
            if time.time() - job["started"] < self.TOWER_ASYNC_TIMEOUT_SEC:
                return False
            self._tower_async = None
            self.log("🗼 [塔台] ⚠️ 后台识别未按时返回，沿用估算的排程")
            return True
        self._tower_async = None
        post_times = job["times"] or [None, None, None, None]
        if job.get("error"):
            self.log(f"🗼 [塔台] ⚠️ 后台识别异常 {job['error']}，沿用估算的排程")
            return True
        got = [t for t in post_times if t is not None and t > 0]
        if got:
            self._tower_last_remaining = min(got)
            self._tower_last_remaining_ts = time.time()
            self._tower_active_slots = [t is not None and t > 0 for t in post_times]
        grew = self._delay_grew(job["pre"], post_times)
        self._finish_tower_delay(grew, post_times, job["pre"], job["target"],
                                 job["baseline_ts"], note="（后台实测校正）")
        return True

    def _register_delay_failure(self, note):
        """续延未确认成功：累计失败轮数，到上限自动关开关，并安排下一次尝试。"""
        self._delay_fail_streak += 1
        if self._delay_fail_streak >= self.DELAY_FAIL_LIMIT:
            self.enable_auto_delay = False
            self._delay_fail_streak = 0
            if self.config_callback:
                self.config_callback("auto_delay_enabled", False)
            # 关掉续延但保留状态监控：塔台活跃与否仍驱动筛选策略
            self._tower_delay_deadline = time.time() + 60
            self.log(f"🗼 [塔台] ❌ 连续 {self.DELAY_FAIL_LIMIT} 轮续延失败，"
                     f"已自动关闭塔台自动续延，请检查银币余额/塔台界面后手动开启")
        else:
            self._tower_delay_deadline = time.time() + 30
            self.log(f"🗼 [塔台] ❌ {note}（连续第 {self._delay_fail_streak} 轮），30s 后再次尝试")

    def _finish_tower_delay(self, grew, post_times, pre_times, target, baseline_ts, note=""):
        """按实测（读不到则按估算）确定下一次进场；数字没变长则按失败计一轮。"""
        if grew is False:
            # 弹窗流程走完但倒计时没变长：多半是银币不足被游戏拒了。只记失败，
            # 不重复点「全部激活」——万一是这次读歪了，重点就是白花一份银币。
            self.log(f"🗼 [塔台] ⚠️ 倒计时未变长（银币不足？），按失败计一轮{note}")
            self._register_delay_failure("倒计时未变长")
            return
        # 确认上账才清失败计数：弹窗走完不等于银币扣成功
        self._delay_fail_streak = 0
        got = [t for t in post_times if t is not None and t > 0]
        if got:
            remaining = min(got)
            src = "实测剩余 %d 分钟" % (remaining // 60)
        else:
            base = [t for t in pre_times if t is not None and t > 0]
            remaining = ((min(base) if base else 0) + target * 60
                         - (time.time() - baseline_ts))
            src = "剩余估算 %d 分钟" % (int(remaining) // 60)
        wait = self._tower_wait_from_remaining(remaining)
        self._tower_delay_deadline = time.time() + wait
        self.log(f"🗼 [塔台] ✅ 全部激活完成{note}，{src}，{int(wait) // 60} 分钟后再续延")

    def _perform_tower_delay(self, menu_already_open=False, baseline_times=None):
        """执行一次塔台续延：打开菜单(如需) → 「全部激活」→ 拖滑条到间隔档位 → 确认。

        续延量 = 间隔（≤120 分钟，游戏滑条物理上限内一次完成，不再累加续延）。
        成功后按「续延后实测的剩余时间」排下一次进场；失败时按 关窗重试×2 → 回主界面
        重开菜单 兜底。
        menu_already_open=True 时假设菜单已打开、无需关窗重开。
        baseline_times：调用方刚读到的倒计时，直接当校验基线，省掉这里再读一次；
        传 None 时用「上次实测 − 已流逝时间」推算（红灯路径就是这种，它不再前读）。"""
        self.log(f"🗼 [塔台] 开始延时操作，菜单已打开: {menu_already_open}")
        # 确保菜单打开
        if not menu_already_open:
            self.close_window()
            self.sleep(0.3)
            if not self._open_tower_menu():
                self.log("🗼 [塔台] ⚠️ 菜单打开失败，30s 后再次尝试")
                self._tower_delay_deadline = time.time() + 30
                return

        target = self._delay_interval_minutes()
        if baseline_times is not None:
            pre_times = list(baseline_times)
            pre_read_ts = self._tower_last_remaining_ts or time.time()
        else:
            pre_read_ts = time.time()
            if self._tower_last_remaining is not None:
                est = int(self._tower_last_remaining - (pre_read_ts
                                                       - self._tower_last_remaining_ts))
                pre_times = [est if est > 0 else None] * 4
            else:
                pre_times = [None] * 4
        self.log(f"🗼 [塔台] 本次延长 {target} 分钟，基线 {pre_times}")

        ok = self._do_delay_all(target)
        if ok:
            # 弹窗流程确认成功 → 实测交后台线程，主循环不陪它等那 8~10 秒
            self._finish_tower_delay_success(pre_times, target, pre_read_ts)
            self._close_tower_menu()
            return

        # UI 没确认：先同步读一次数字兜底（弹窗判定漏判但实际加上去了的情况）
        grew, post_times = self._read_and_check_delay(pre_times)
        ok = grew is True
        if grew is None:
            self.log("🗼 [塔台] ⚠️ 未读到倒计时，暂按弹窗流程的结果处理")

        # 重试：关窗后重新点击（最多 2 次）
        for retry in range(2):
            if ok:
                break
            self.log(f"🗼 [塔台] ⚠️ 延时未确认，关窗重试 ({retry+1}/2)...")
            self.close_window()
            self.sleep(0.5)
            ok = self._do_delay_all(target)
            if not ok:
                ok, post_times = self._read_and_check_delay(pre_times)

        # 仍失败：退回主界面，重新打开菜单再试一次
        if not ok:
            self.log("🗼 [塔台] ⚠️ 关窗重试仍失败，退回主界面后重开菜单...")
            self.close_window()
            self.sleep(0.3)
            self.wait_and_click('back.png', timeout=3.0, click_wait=0.5, random_offset=2)
            self.sleep(0.5)
            if self._open_tower_menu():
                ok = self._do_delay_all(target)
                if not ok:
                    ok, post_times = self._read_and_check_delay(pre_times)

        if not ok:
            self._register_delay_failure("重试失败")
            self._close_tower_menu()
            return

        # 阶梯里靠数字救回来的成功：直接按这次实测排程
        self._tower_disabled = False
        self._tower_was_active = True
        self._finish_tower_delay(True, post_times, pre_times, target, pre_read_ts)
        self._close_tower_menu()

    def _finish_tower_delay_success(self, pre_times, target, pre_read_ts):
        """弹窗流程已确认续延：把实测丢到子线程，先按估算排程，结果回来再校正。"""
        base = [t for t in pre_times if t is not None and t > 0]
        self.sleep(0.6)      # 等面板刷新出新的倒计时，再截这一帧
        if self._start_tower_async_measure(pre_times, target, pre_read_ts):
            est = (min(base) if base else 0) + target * 60 - (time.time() - pre_read_ts)
            wait = self._tower_wait_from_remaining(est)
            self._tower_delay_deadline = time.time() + wait
            self.log(f"🗼 [塔台] ✅ 全部激活完成，估算剩余 {int(est) // 60} 分钟，"
                     f"{int(wait) // 60} 分钟后再续延（后台识别中，结果回来会校正）")
            return
        # 截不到帧（ADB 抖动）→ 退回同步读一次
        grew, post_times = self._read_and_check_delay(pre_times)
        if any(t is not None for t in post_times):
            self._tower_active_slots = [t is not None and t > 0 for t in post_times]
        self._finish_tower_delay(grew, post_times, pre_times, target, pre_read_ts)

    def _check_and_perform_auto_delay(self, screen=None):
        """红灯最高优先级检测：发现任意塔台红灯 → 立即打开菜单 → 点击「全部激活」。"""
        if not self.enable_auto_delay or self._tower_disabled:
            return False
        if time.time() < self.doing_task_forbidden_until:
            return False

        if screen is None:
            screen = self.adb.get_screenshot()
        if screen is None:
            return False
        if not self._is_tower_icon_visible(screen):
            return False

        is_triggered = False
        for (x, y) in self.TOWER_CHECK_POINTS:
            try:
                b, g, r = screen[y, x]
                if self._is_point_red(int(b), int(g), int(r)):
                    is_triggered = True
                    break
            except Exception:
                pass

        if is_triggered:
            self.log("🚨 [最高优] 监测到塔台红灯！立即打开菜单全部激活")
            self.close_window()
            self.sleep(0.3)
            if not self._open_tower_menu():
                self.log("🗼 [塔台] ⚠️ 红灯触发但菜单打开失败，30s 后再试")
                self._tower_delay_deadline = time.time() + 30
                return True
            # 红灯本身就是「需要续延」的像素证据，不再前读一次（非 fast 要 25 秒，
            # 而这条路径恰恰是在余量快见底时才进来的）。基线由上次实测倒推，
            # 活跃掩码和下一次排程都由续延后那次实测给出。
            self._perform_tower_delay(menu_already_open=True)
            self._close_tower_menu()
            return True
        return False

    def _color_blobs(self, screen, window, kind, merge, shape):
        """在 window=(x,y,w,h) 内按颜色找连通块（先膨胀，把描边+文字合成整块）。"""
        if screen is None or screen.ndim != 3:
            return []
        x, y, w, h = window
        zone = screen[y:y + h, x:x + w]
        if zone.size == 0:
            return []
        b = zone[:, :, 0].astype(int)
        g = zone[:, :, 1].astype(int)
        r = zone[:, :, 2].astype(int)
        if kind == "yellow":
            m = ((r > 190) & (g > 140) & (b < 120) & ((r - b) > 80))
        elif kind == "green":
            m = ((g > 170) & (r < 160) & ((g - r) > 50))
        else:
            m = ((r > 190) & (g < 110) & (b < 110))
        m = cv2.dilate(m.astype(np.uint8), np.ones((merge, merge), np.uint8))
        count, _, stats, _ = cv2.connectedComponentsWithStats(m, 8)
        wmin, wmax, hmin, hmax = shape
        out = []
        for i in range(1, count):
            bw, bh, area = int(stats[i, 2]), int(stats[i, 3]), int(stats[i, 4])
            if area >= 200 and wmin <= bw <= wmax and hmin <= bh <= hmax:
                out.append((x + int(stats[i, 0]), y + int(stats[i, 1]), bw, bh, area))
        return out

    def _find_vehicle_popup_button(self, screen, kind="yellow"):
        """弹窗里按颜色找「购买」(黄) / 「确认」(绿) 按钮，返回逻辑坐标中心。

        不用固定坐标：不同车辆的弹窗左右位置不一样（实测差 65 像素）。
        """
        shape = (60, 140, 18, 45) if kind == "yellow" else (60, 140, 18, 50)
        blobs = self._color_blobs(screen, self.VEHICLE_POPUP_BTN_WIN, kind,
                                  9 if kind == "yellow" else 5, shape)
        if not blobs:
            return None
        bx, by, bw, bh, _ = max(blobs, key=lambda b: b[4])
        return bx + bw // 2, by + bh // 2

    def _vehicle_popup_open(self, screen):
        return (self._find_vehicle_popup_button(screen, "yellow") is not None
                or self._find_vehicle_popup_button(screen, "green") is not None)

    def _find_vehicle_shortage_icon(self, screen):
        """底部保障条里「黄色实心图标 + 右上角红色徽标」= 车辆/设备不足。

        返回图标中心：模板匹配只能给到红标自己的位置，而红标压在图标右上角，
        点它等于点图标的边角，弹窗不一定出来。
        """
        for ix, iy, iw, ih, _ in self._color_blobs(
                screen, self.VEHICLE_SUPPORT_ROW_WIN, "yellow", 5, (40, 90, 40, 90)):
            badge = self._color_blobs(screen, (ix + iw - 14, max(0, iy - 16), 36, 30),
                                      "red", 3, (10, 60, 10, 60))
            if badge:
                return ix + iw // 2, iy + ih // 2
        return None

    def _wait_vehicle_popup_button(self, kind, timeout):
        end = time.time() + timeout
        while time.time() < end:
            self._check_running()
            pos = self._find_vehicle_popup_button(self.adb.get_screenshot(), kind)
            if pos:
                return pos
            self.sleep(0.2)
        return None

    def _wait_vehicle_popup_closed(self, timeout):
        end = time.time() + timeout
        while time.time() < end:
            self._check_running()
            if not self._vehicle_popup_open(self.adb.get_screenshot()):
                return True
            self.sleep(0.2)
        return False

    def _buy_vehicle_flow(self):
        """黄「购买」→ 绿「确认」→ 弹窗关闭。返回是否确实买成。"""
        buy = self._wait_vehicle_popup_button("yellow", 2.5)
        if not buy:
            self.log("   -> ⚠️ 弹窗里没找到黄色「购买」按钮")
            return False
        self.log(f"   -> 🛒 点击「购买」 @{buy}")
        self._reliable_click(*buy)
        confirm = self._wait_vehicle_popup_button("green", 3.0)
        if confirm:
            self.log(f"   -> ✅ 点击「确认」 @{confirm}")
            self._reliable_click(*confirm)
        if not self._wait_vehicle_popup_closed(2.5):
            self.log("   -> ⚠️ 点完确认弹窗仍在（绿币不足？），本轮放弃")
            return False
        return True

    def _exit_vehicle_buy_scene(self, max_rounds=4):
        """尝试从车辆购买界面安全退回，避免在购买页卡死。"""
        max_rounds = max(1, int(max_rounds))
        for _ in range(max_rounds):
            self._check_running()
            screen = self.adb.get_screenshot()
            if screen is None:
                self.sleep(0.15)
                continue
            if not self._vehicle_popup_open(screen):
                return True
            # 依次尝试返回、取消和右上角关闭，尽量兼容不同弹窗层级。
            if self.wait_and_click('back.png', timeout=0.9, click_wait=0.3, random_offset=2):
                continue
            if self.wait_and_click('cancel.png', timeout=0.9, click_wait=0.3):
                continue
            self.close_window()
            self.sleep(0.25)
        return not self._vehicle_popup_open(self.adb.get_screenshot())

    def handle_vehicle_check_task(self, target_pos=None):
        self.sleep(0.2)
        self.log(">>> [任务] 检查 Doing 状态...")
        screen = self.adb.get_screenshot()
        batch_hits = self._batch_locate_on_screen(screen, [
            # 限定在保障条带内找红标：右侧类别栏也有一模一样的红色徽标，
            # 全屏匹配会在它上面命中，然后被下面的回退逻辑当成点击目标
            ('red_warning', 'red_warning.png', 0.75, self.VEHICLE_SUPPORT_ROW_WIN),
            ('ground_done', 'ground_support_done.png', 0.8, self.REGION_BOTTOM_ROI),
        ])
        red_warn = batch_hits.get('red_warning')
        icon_pos = self._find_vehicle_shortage_icon(screen)
        if red_warn or icon_pos:
            self._no_operable_count = 0
            if not self.enable_vehicle_buy:
                self.log("   -> 🚨 发现车辆不足但未开启购买，跳过当前任务")
                self.close_window()
                return False
            if not icon_pos:
                # 只匹配到红标、没定位到黄色图标本体：此时任何点击都是盲点，
                # 曾因此点到底部条其他图标把视角带进 3D，宁可不买也不能乱点
                self.log("   -> 🚨 只匹配到红色徽标，未定位到保障图标本体，本轮不点击")
                return False
            tap = icon_pos
            self.log("   -> 🚨 发现车辆不足，准备购买 @%s" % (tap,))
            self._reliable_click(*tap)
            self.sleep(0.5)
            bought = self._buy_vehicle_flow()
            if not self._exit_vehicle_buy_scene():
                self.log("⚠️ [Doing] 购买界面未能正常退出，临时禁止 Doing 任务 8s")
                self.doing_task_forbidden_until = time.time() + 8.0
                return False
            self.close_window()
            if not bought:
                # 不把开关永久关掉：原实现一次绿币不足就再也不自动买车了
                self.log("   -> 🚗 本轮未购买成功（开关保持开启）")
                return False
            self.log("   -> ✅ 车辆购买完成")
            return True
        if screen is not None:
            res_done = batch_hits.get('ground_done')
            if res_done:
                self._no_operable_count = 0
                self.log("   -> 🕒 发现延误/完成飞机")
                if self.enable_delay_bribe:
                    agent_loc = self._locate_on_screen('stand_agent_false.png', screen)
                    if agent_loc:
                        self.log("   -> [贿赂] 点击服务代理...")
                        self.adb.click(agent_loc[0], agent_loc[1])
                        self.sleep(0.25)
                        bribe_ok = False
                        verify_start = time.time()
                        while time.time() - verify_start < 2.0:
                            self._check_running()
                            verify_screen = self.adb.get_screenshot()
                            if self._locate_on_screen('stand_agent_true.png', verify_screen, confidence=0.8):
                                bribe_ok = True
                                break
                            self.sleep(0.1)
                        if bribe_ok:
                            self.log("   -> [贿赂] 代理已激活")
                        else:
                            self.log("   -> [贿赂] 激活未确认，跳过结束服务避免误推出")
                            self.close_window()
                            return False
                self.adb.click(res_done[0], res_done[1])
                self.log("   -> ✅ 点击结束服务")
                self.sleep(0.5)
                return True
        self._no_operable_count += 1
        self.log(f"   -> 未发现可操作项目 ({self._no_operable_count}/{self._no_operable_threshold})")
        self.close_window()
        if self._no_operable_count >= self._no_operable_threshold:
            self.log("📋 [调度] 未发现可操作项目达到阈值，切换下个任务")
            self._no_operable_count = 0
            return False
        return True

    FAMILY_SLOT_NAMES = ['landing_permitted', 'push_back', 'takeoff', 'takeoff_by_gliding',
                         'cross_runway', 'wait', 'start_ground_support', 'start_ice',
                         'start_repair', 'ground_support_done', 'assign_route']
    FAMILY_SHADOW_EVERY = 8

    def _family_scores(self, screen):
        """在底部动作区上给整族黄底按钮各打一分（11 个模板 × 340x130 实测约 22ms）。"""
        x, y, w, h = self.REGION_BOTTOM_ROI
        roi = screen[y:y + h, x:x + w]
        if roi is None or roi.size == 0 or roi.ndim != 3:
            return {}
        g = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        out = {}
        for n in self.FAMILY_SLOT_NAMES:
            p = self.icon_path + n + '.png'
            if not os.path.exists(p):
                continue
            t = cv2.imread(p, cv2.IMREAD_GRAYSCALE)
            if t is None or g.shape[0] < t.shape[0] or g.shape[1] < t.shape[1]:
                continue
            out[n] = float(cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED).max())
        return out

    def _family_shadow(self, screen, center, tag):
        """降落判定点的族判据**影子**：只报"族判据会不会否决这次点击"，不改判定。

        为什么还要真机数据：规格 §5 要决定的是"要不要拿族判据替掉 0.96"，可现有 176 张
        裁片只有 6 种唯一画面、4 个正样本，离线两个刻度只差 0.0034，分不出高下。要替
        就得先看见两者在真帧上的不一致率。

        只在命中点落在底部动作区时才算 —— 族是那一排黄底按钮的族，全屏别处的相似像素
        不在这个族里，比了也是假数。
        """
        if screen is None or getattr(screen, 'shape', None) is None or screen.ndim != 3:
            return
        self._fam_n = getattr(self, '_fam_n', 0) + 1
        if self._fam_n % self.FAMILY_SHADOW_EVERY:
            return
        x, y, w, h = self.REGION_BOTTOM_ROI
        if not center or not (x <= center[0] <= x + w and y <= center[1] <= y + h):
            self._fam_offroi = getattr(self, '_fam_offroi', 0) + 1
            return
        scores = self._family_scores(screen)
        if 'landing_permitted' not in scores:
            return
        fam = getattr(self, '_slot_family', None)
        if fam is None:
            fam = self._slot_family = SlotFamily("bottom_slot",
                                                 {k: v for k, v in scores.items()},
                                                 min_margin=self.FAMILY_MIN_MARGIN,
                                                 min_obs=self.FAMILY_MIN_OBS)
        winner, _conf = fam.rank(scores)
        fam.observe(scores, winner)
        ok, note = fam.decide(scores, 'landing_permitted', self.LANDING_PERMITTED_CONF)
        thr = (self._last_match_score or 0.0) >= self.LANDING_PERMITTED_CONF
        s = self._fam_stat = getattr(self, '_fam_stat', {"n": 0, "agree": 0, "diff": 0})
        s["n"] += 1
        if ok == thr:
            s["agree"] += 1
        else:
            s["diff"] += 1
        self.log("🔬 [族影子] 第%d次 tag=%s 全屏分=%.4f 区内的分=%.4f 现阈值=%s｜%s｜%s"
                 % (self._fam_n, tag, self._last_match_score, scores['landing_permitted'],
                    "点" if thr else "不点", note, "一致" if ok == thr else "不一致"))
        if s["n"] % 20 == 0:
            self.log("📊 [族影子] %d 次：与现阈值一致 %d 不一致 %d｜命中点在区外跳过 %d 次"
                     % (s["n"], s["agree"], s["diff"], getattr(self, '_fam_offroi', 0)))

    def _landing_match(self, screen, tag):
        """全屏找「落地许可」，返回 (分数, 中心)。

        两件事和原先不一样，都是有原因的：
        1) 位置一律拿得到，命中与否由调用方拿分数和 LANDING_PERMITTED_CONF 比 ——
           灰区里那批"低分假阳性"也得有位置，否则裁不出片。
        2) 分数落在灰区 [0.86,0.96] 时存一张裁片 + 一行 manifest，事后能复算阈值。
           去重由采样器按画面内容哈希做（同一种画面每天只留几张）—— 原先按
           (tag, 分数, 中心) + 8 秒去重，结果 117 张里 113 张字节完全相同。
        """
        path = self.icon_path + 'landing_permitted.png'
        conf = self.LANDING_PERMITTED_CONF
        score, center = self.adb.locate_image_scored(
            path, confidence=conf, screen_image=screen)
        self._last_match_score = score
        self._last_sample_event = None
        try:
            from core import sampler
            ev = sampler.new_event_id()
            r = sampler.gray_zone_crop(
                screen, ev, "landing_match",
                "landing_%.3f" % score, center, self.adb.template_size(path),
                score, "hit" if score >= conf else "miss", tag=tag)
            # 只有真存下来才留 event_id，否则点击处会去挂一个数据集里没有的事件。
            # 三处传进来的 screen 都来自 get_screenshot()（不走缓存）—— 用缓存帧
            # 裁片会存到同一帧的复制品上，那是本步骤最容易犯的错。
            self._last_sample_event = ev if r == "saved" else None
            if r == "budget_full" and not self._sample_budget_warned:
                self._sample_budget_warned = True
                self.log("⚠️ [采样] 今日样本预算已用满，之后的灰区不再落盘")
        except Exception as e:
            if not self._sample_error_warned:
                self._sample_error_warned = True
                self.log("⚠️ [采样] 采样器异常，本次运行不再采样：%r" % (e,))
        self._family_shadow(screen, center, tag)
        return score, center

    CARD_ID_X = (1355, 1512)   # 卡片正面：机型 + 机场三字码 + 国旗；避开左侧共用的任务图标列
    CARD_ID_H = 64

    def _card_identity(self, screen, center):
        """卡片正面条带的像素哈希 —— 「是不是同一架」的可核证据。

        位置不是身份：列表会重排，别的飞机补进同一个槽位就会伪装成 reappeared。
        实测（2026-10-11 真机）：同一列连拍三帧，14 个 64px 窗口零差异（卡片正面
        不自己动）；同一帧内 7 张卡片的哈希 7/7 互不相同。所以这条带能把「真没落地」
        和「位置撞了」分开。
        """
        try:
            x0, x1 = self.CARD_ID_X
            top = int(center[1]) - self.UNASSIGNED_CARD_TOP_DY
            y0 = max(0, top)
            y1 = min(screen.shape[0], top + self.CARD_ID_H)
            if x1 > screen.shape[1] or (y1 - y0) < self.CARD_ID_H // 2:
                return None
            return hashlib.md5(screen[y0:y1, x0:x1].tobytes()).hexdigest()[:12]
        except Exception:
            return None

    def _arm_landing_label(self, tag, screen=None):
        """点完降落挂一个待判事件：同一架再出现在候选里，就说明那一下没生效。

        每次命中都得有一行事件可 join。原先只在"这次恰好存了裁片"时才挂，而裁片
        本来就稀有（要落在灰区或抽中 1/40），实测一小时 65 次点击、0 条标签 ——
        等于交了个不会响的标签器。

        `screen` 是**点这一下当时的那一帧**，存它的缩略图（320x180，约 230KB）；
        resolve 时拿它和"稳定后的那一帧"比，得到 `settle_sim` —— 这是把"点击到底
        生效没有"从位置和 60 秒的猜测变成画面证据的那一步。
        """
        fp = (self._current_task or {}).get('center')
        ev = self._last_sample_event
        self._last_sample_event = None
        if not fp:
            return
        if ev is None:
            try:
                from core import sampler
                ev = sampler.new_event_id()
                sampler.record_hit(ev, "landing_match", self._last_match_score,
                                   "hit", tag)
            except Exception:
                return
        self._pending_landing_label = {"event_id": ev, "fp": tuple(fp),
                                       "ts": time.time(),
                                       "name": (self._current_task or {}).get('name'),
                                       "card": (self._current_task or {}).get('card'),
                                       "thumb": _thumb(screen),
                                       "score": round(self._last_match_score, 4),
                                       "tag": tag}

    def _resolve_landing_label(self):
        """弱标签 reappeared：上一次点完降落，同一架又在候选里出现 → 负样本。

        身份优先用**卡片正面条带哈希**（`_card_identity`）：位置撞上但卡片内容变了，
        是列表重排把别的飞机补进了同一个槽位，不算同一架。拿不到哈希时才退回
        「位置 ±80px + 模板名」这套**弱**判据，并把 `id` 写成 `pos`，下游能分开算。
        ±80px 只在弱判据下用：列表会滚动，太紧会把同一架判成两架。

        标签行必须带上当时的分数与出口，下游才能按簇拆开看（巡检就发现过把 48%
        误读成阈值失效，其实 54/56 的命中分数是 0.997 的真「落地许可」）。
        """
        p = self._pending_landing_label
        if not p:
            return
        self._pending_landing_label = None
        now = time.time()
        if now - p["ts"] > 60.0:
            return
        cur = self._current_task or {}
        fp = cur.get('center')
        if not fp:
            return
        # 模板名也要一样：位置撞上但类别不同（stand 位补进来一架 takeoff）不算同一架
        if cur.get('name') != p.get("name"):
            return
        cur_card = cur.get('card')
        if cur_card and p.get('card'):
            ident = "card"
            if cur_card != p['card']:
                return
        else:
            ident = "pos"
            if abs(fp[0] - p["fp"][0]) > 80 or abs(fp[1] - p["fp"][1]) > 80:
                return
        try:
            from core import sampler
            settle = _sim(p.get("thumb"), getattr(self, '_last_thumb', None))
            sampler.append_record({"event_id": p["event_id"], "kind": "label",
                                   "ts": now,
                                   "local": time.strftime("%Y-%m-%d %H:%M:%S"),
                                   "downstream": "reappeared",
                                   "gap_s": round(now - p["ts"], 1),
                                   "settle_sim": None if settle is None else round(settle, 4),
                                   "score": p.get("score"), "tag": p.get("tag"),
                                   "id": ident,
                                   "card": cur_card or p.get('card'),
                                   "task": p.get("name")})
        except Exception:
            pass

    def handle_approach_task(self, target_pos=None):
        self.sleep(0.15 + random.uniform(0, 0.1))
        # _verify_and_redirect 失败时已关窗，直接退出不继续
        if not self._verify_and_redirect('status_approach.png'):
            return False
        self.log(">>> [任务] 处理进场...")
        # 先结算上一次点完降落的弱标签：这一架又出现在候选里，就说明那一下没生效
        self._resolve_landing_label()

        is_fast = getattr(self.adb, 'screenshot_method', 'adb') in ('nemu_ipc', 'uiautomator2')
        # 分配机位之前的预算。实测一轮的开销几乎全是截图（全屏模板匹配每个只要
        # 25~29ms，三个约 80ms；而「分配机位→机位已选中」这种"一次截图+一次匹配"
        # 的间隔中位就有 1s），所以 3s 预算其实只够看 3 眼屏幕。
        approach_deadline = time.time() + (3.0 if is_fast else 6.0) + random.uniform(0, 0.8)
        assigned_stand = False

        def _rclick(x, y, r=8):
            """拟人点击：高斯偏移 ±r px"""
            self.adb.click(int(random.gauss(x, r/3)), int(random.gauss(y, r/3)))

        def _rwait(base, jitter=0.08):
            """拟人等待：base + 随机抖动"""
            self.sleep(base + random.uniform(0, jitter))

        while time.time() < approach_deadline:
            self._check_running()
            round_t0 = time.time()
            screen = self.adb.get_screenshot()
            self._note_frame(screen)          # 只记账，不拦点击
            if screen is None:
                time.sleep(random.uniform(0.06, 0.10))
                continue

            # ── 步骤 A：全屏检测机位选择界面 → 点击 ──
            if not assigned_stand:
                has_off = self.adb.locate_image(self.icon_path + 'stand_vacant_off.png',
                                                confidence=0.7, screen_image=screen)
                has_on  = self.adb.locate_image(self.icon_path + 'stand_vacant_on.png',
                                                confidence=0.7, screen_image=screen)
                if has_off or has_on:
                    self.log("   -> 分配机位 @ (490,770)")
                    _rclick(490, 770)
                    _rwait(0.3)
                    vfy = self.adb.get_screenshot()
                    if vfy is not None and self.adb.locate_image(
                        self.icon_path + 'stand_vacant_on.png', confidence=0.7, screen_image=vfy):
                        self.log("   -> ✓ 机位已选中")
                    assigned_stand = True
                    # 机位分配这一步自己就吃掉 1~2 眼（点击 + 0.3s 等待 + 验证截图），
                    # 而"等降落按钮"才是真正要等的东西 —— 分配完重新起算预算，
                    # 否则 37/391 次会在降落按钮出现之前就超时关窗走人。
                    approach_deadline = time.time() + (5.0 if is_fast else 8.0)
                    continue

            # ── 步骤 B：已分配机位 → 全屏找确认/降落按钮 ──
            # 这里不再需要"刚分配就跳过本轮"的标记：每轮开头都重新截一帧，
            # 步骤 B 拿到的本来就是新画面，跳过只会白烧一轮。
            if assigned_stand:
                # B1：全屏检查降落按钮
                # 带分数打日志：黄底黑字的按钮模板互相串扰（实测这张打在「指定机位」
                # 上 0.905、打在「领取奖励」上 0.897），只记"命中"分不出真假。
                b1_score, lp = self._landing_match(screen, "B1")
                if b1_score >= self.LANDING_PERMITTED_CONF:
                    self.log(f"   -> ✅ 点击降落 (B1) @ ({lp[0]},{lp[1]}) 分={b1_score:.3f}")
                    _rclick(lp[0], lp[1])
                    self._stat_approach += 1
                    self._arm_landing_label("B1", screen)
                    self._stat_session_approach += 1
                    _rwait(0.05, 0.03)
                    return True
                lpro = self.adb.locate_image(self.icon_path + 'landing_prohibited.png',
                                             confidence=0.65, screen_image=screen)
                if lpro:
                    self.log("   -> 🚫 跑道被占用，禁止降落")
                    return True

                # B2：全屏找确认按钮（降低阈值提高检出率）
                sc = self._locate_on_screen('stand_confirm.png', screen, confidence=0.7)
                if sc:
                    self.log("   -> 点击确认机位")
                    _rclick(sc[0], sc[1])
                    _rwait(0.3, 0.1)

                # B3：全屏等待降落按钮（循环中也检测 stand_confirm 兜底）
                post_deadline = time.time() + (6.0 if is_fast else 10.0) + random.uniform(0, 1.5)
                while time.time() < post_deadline:
                    self._check_running()
                    s2 = self.adb.get_screenshot()
                    if s2 is None:
                        time.sleep(random.uniform(0.08, 0.12)); continue
                    if self._locate_on_screen('main_interface.png', s2,
                                              confidence=0.8, region=self.REGION_MAIN_ANCHOR):
                        self.log("   -> ℹ️ 窗口已关闭，判定为塔台接管")
                        return True
                    # B3 中也检测 stand_confirm，兜底 B2 可能的漏检
                    sc2 = self._locate_on_screen('stand_confirm.png', s2, confidence=0.7)
                    if sc2:
                        self.log("   -> B3兜底：点击确认机位")
                        _rclick(sc2[0], sc2[1])
                        _rwait(0.3, 0.1)
                        continue
                    # B3 的"窗口还开着时就等出落地许可"实测一次都没成立过：
                    # 592 次进入本循环、592 次都在上面那个 main_interface 检查里
                    # 原地退出（manifest 里 tag=B3 零行，B3兜底/跑道被占用/超时三条
                    # 出口也全为 0）。落地许可实际全部由 C 拿到。原先挂在这里的
                    # _landing_match("B3") 与 _arm_landing_label("B3") 已删。
                    lpro2 = self.adb.locate_image(self.icon_path + 'landing_prohibited.png',
                                                  confidence=0.65, screen_image=s2)
                    if lpro2:
                        self.log("   -> 🚫 跑道被占用，禁止降落")
                        return True
                    time.sleep(random.uniform(0.08, 0.12))
                self.log("   -> ℹ️ 超时未检测到降落按钮，关闭窗口")
                self.close_window()
                return True

            # ── 步骤 C：全屏搜 landing_permitted（飞机已有停机位）──
            c_score, lp = self._landing_match(screen, "C")
            if c_score >= self.LANDING_PERMITTED_CONF:
                self.log(f"   -> ✅ 点击降落 (C) @ ({lp[0]},{lp[1]}) 分={c_score:.3f}")
                _rclick(lp[0], lp[1])
                self._stat_approach += 1
                self._arm_landing_label("C", screen)
                self._stat_session_approach += 1
                _rwait(0.05, 0.03)
                return True

            # 一轮超过 2.5s 就说明截图在抽风（全屏匹配实测每个 25~29ms，一轮三个
            # 也才 80ms，剩下的时间只可能是 get_screenshot 的长尾）。原先这种
            # "标称 3s 预算、实际中位 6s / 最长 38s 才超时"的情况在日志里看不出来。
            round_cost = time.time() - round_t0
            if round_cost > 2.5:
                self.log(f"⚠️ [进场] 单轮耗时 {round_cost:.1f}s（截图长尾，非匹配）")

            time.sleep(random.uniform(0.06, 0.10))

        self.log("⚠️ 进场超时")
        self.close_window()
        self.sleep(1.0 + random.uniform(0, 0.3))
        return False

    def handle_taxiing_task(self, target_pos=None):
        self.sleep(0.2)
        if not self._verify_and_redirect('status_taxiing.png'): return True
        self.log(">>> [任务] 处理跑道穿越...")
        if self._route_blocked(self.adb.get_screenshot(), "（跑道穿越）"):
            return False
        taxi_timeout = 1.0 if getattr(self.adb, 'screenshot_method', 'adb') in ('nemu_ipc', 'uiautomator2') else 3.0
        if self.wait_and_click('cross_runway.png', timeout=taxi_timeout, click_wait=0): return True
        self.log("⚠️ 未找到按钮")
        self.close_window()
        return False

    def _route_blocked(self, screen, where=""):
        """卡片左下写着「指派航线」= 这架没有航线，得玩家手动指派，脚本别碰。

        为什么不挂在 `_verify_and_redirect` 里：那个函数第一行就是
        `if self.enable_speed_mode: return True`，而这份配置 speed_mode 是开的
        （真机日志里「状态校验不匹配」出现 0 次可以证明）—— 挂在它后面等于没挂。
        这里要防的是**具体那一下点击**：离场阶段1 用 confidence=0.8 在底部 ROI 里
        找动作按钮，而 push_back / takeoff_by_gliding / takeoff 打在「指派航线」上
        分别有 0.9063 / 0.9079 / 0.8990，跑道穿越那条 cross_runway 也有 0.8371，
        全会被点下去 —— 一点就进航线指派界面并把视角带到 3D，脚本再切回 2D，来回打转。
        """
        if screen is None:
            return False
        bx, by, bw, bh = self.REGION_BOTTOM_ROI
        roi = screen[by:by + bh, bx:bx + bw]
        if not self.adb.locate_image(self.icon_path + 'assign_route.png',
                                     confidence=self.ASSIGN_ROUTE_CONF,
                                     screen_image=roi):
            return False
        self.log("⏭ [跳过] 航班暂无航线（需手动指派航线）%s，关闭窗口" % (where,))
        self.close_window()
        return True

    def handle_takeoff_task(self, target_pos=None):
        self.sleep(0.2)
        if not self._verify_and_redirect('status_takeoff.png'): return True
        self.log(">>> [任务] 处理离场...")
        start_time = time.time()
        action_buttons = ['push_back.png', 'taxi_to_runway.png', 'wait.png', 'takeoff_by_gliding.png', 'takeoff.png',
                          'get_award_1.png', 'get_award_4.png', 'start_general.png']
        reward_buttons = ['get_award_1.png', 'get_award_4.png']
        sm = getattr(self.adb, 'screenshot_method', 'adb')
        scan_timeout = 1.5 if sm in ('nemu_ipc', 'uiautomator2') else 5.0
        while time.time() - start_time < scan_timeout:
            self._check_running()
            screen = self.adb.get_screenshot()
            self._note_frame(screen)          # 只记账，不拦点击
            if screen is None: continue
            # 兜底要在任何一次点击之前：底部 ROI 的 0.8 阈值挡不住「指派航线」
            if self._route_blocked(screen, "（离场）"):
                return False

            # ── 阶段0：领奖预扫描。领取奖励有两处落点，两处都得扫 ──
            # 结算弹窗压在屏幕中央（REGION_REWARD_RECOVERY），而左下面板上那张
            # 「领取奖励」在中央区只有 0.456 分、在底部动作区有 0.974 分（拿用户
            # 真截图量的）。原先只扫中央区，阶段1 又以"奖励键已在上方扫过"为由跳过
            # 奖励键，于是左下面板那张谁都不点，只能等 anti_stuck 的紧急全屏搜索兜底，
            # 中间是十几轮"扫描超时 + close_window"。
            # 命中后马上走"点第一张 → 立刻找第二张确认页"，不等周期检测回来。
            reward_scan = [(roi, b) for roi in (self.REGION_REWARD_RECOVERY,
                                                self.REGION_BOTTOM_ROI)
                           for b in reward_buttons]
            for (rx, ry, rw, rh), rbtn in reward_scan:
                reward_roi = screen[ry:ry + rh, rx:rx + rw]
                rres = self.adb.locate_image(self.icon_path + rbtn, confidence=0.65, screen_image=reward_roi)
                if rres:
                    reward_x = rres[0] + rx
                    reward_y = rres[1] + ry
                    self.log(f"   -> 🎁 [领奖] 发现 {rbtn}，进入领奖流程")
                    self.adb.click(reward_x, reward_y, random_offset=8)
                    self.sleep(0.3)
                    got_step2 = False
                    t2_start = time.time()
                    def _reward_step2_click(name):
                        return self.find_and_click(name, confidence=0.72, wait=0.5, random_offset=8)
                    while time.time() - t2_start < 15.0:
                        self._check_running()
                        if _reward_step2_click('get_award_2.png') or \
                                _reward_step2_click('get_award_3.png') or \
                                _reward_step2_click('get_award_4.png'):
                            got_step2 = True
                            break
                        time.sleep(0.1)
                    if not got_step2:
                        self.log("🛑 领奖流程卡死")
                        return False
                    self.log("   -> 领奖确认，等待开始检测下一步...")
                    self.sleep(1.4)
                    t3_timeout = 1.0 if sm in ('nemu_ipc', 'uiautomator2') else 2.0
                    t3_start = time.time()
                    bx, by, bw, bh = self.REGION_BOTTOM_ROI
                    while time.time() - t3_start < t3_timeout:
                        self._check_running()
                        s3_screen = self.adb.get_screenshot()
                        if s3_screen is None:
                            time.sleep(0.1)
                            continue
                        s3_roi = s3_screen[by:by + bh, bx:bx + bw]
                        for final_btn in ['push_back.png', 'taxi_to_runway.png', 'start_general.png']:
                            res_final = self.adb.locate_image(self.icon_path + final_btn, confidence=0.7,
                                                              screen_image=s3_roi)
                            if res_final:
                                if final_btn in ('push_back.png', 'taxi_to_runway.png'):
                                    self._stat_depart += 1
                                    self._stat_session_depart += 1
                                self.adb.click(res_final[0] + bx, res_final[1] + by, random_offset=8)
                                self.log("   -> ✅ 离场动作执行完毕")
                                return True
                        time.sleep(0.06)
                    if self.safe_locate('green_dot.png', region=self.REGION_GREEN_DOT):
                        self.log("   -> ⚠️ 检测到绿点，跳转至地勤分配...")
                        self.sleep(0.3)
                        return self.handle_stand_task()
                    self.log("   -> ℹ️ 未检测到绿点，判定为塔台已接管")
                    return True

            # ── 阶段1：底部ROI扫描常规操作按钮 ──
            bx, by, bw, bh = self.REGION_BOTTOM_ROI
            roi_img = screen[by:by + bh, bx:bx + bw]
            for btn in action_buttons:
                # 奖励键由上方阶段0 负责（它现在两处 ROI 都扫，包括这个底部区），
                # 这里跳过，省一次匹配也避免同帧里两处各点一次
                if btn in reward_buttons:
                    continue
                res = self.adb.locate_image(self.icon_path + btn, confidence=0.8, screen_image=roi_img)
                if res:
                    x = res[0] + bx
                    y = res[1] + by
                    if btn in ('push_back.png', 'taxi_to_runway.png'):
                        self._stat_depart += 1
                        self._stat_session_depart += 1
                    self.adb.click(x, y, random_offset=8)
                    self.sleep(0.25)
                    return True
            time.sleep(0.06)
        self.log("⚠️ 离场任务扫描超时")
        self.close_window()
        return False

    def handle_stand_task(self, target_pos=None):
        self.sleep(0.1)
        if not self._verify_and_redirect('status_stand.png'): return True
        self.log(">>> [任务] 处理停机位队列...")
        _stand_deadline = time.time() + 30.0
        while time.time() < _stand_deadline:
            self._check_running()
            # 地勤那一路一圈只截一帧、重试才换帧。以前 check_global_staff() 和
            # _read_task_cost() 都空手调用，各自在每个回退区里重新截屏 —— 一次
            # 失败读最多 12 张截图，0.9s 的闸根本不够排队（真机 9/9 都是
            # 「闸内未跑完」，7 次停在第 2 区）。
            # 下面读花费前会再截一张：那是"贴住当前屏幕"，不是回到每区各截一屏。
            frame = self.adb.get_screenshot()
            avail_staff = None
            is_read_success = False
            for _ in range(3):
                val = self.check_global_staff(screen_image=frame)
                if val is not None and val < 900:
                    avail_staff = val
                    is_read_success = True
                    self._update_staff_tracker(val)
                    break
                self.sleep(0.12)
                # 重试要换新帧：读的是同一份像素的话，三次重试等于一次
                nf = self.adb.get_screenshot()
                if nf is not None:
                    frame = nf
            if avail_staff is None:
                self.log("⚠️ 无法读取地勤人数，尝试盲做")
                self._update_staff_tracker(None)
                avail_staff = 999
                is_read_success = False
            # 花费读取要贴着"此刻的屏幕"。上面那一帧从截出来到这里已经被地勤读取消耗了
            # 1~3 秒：真机 00:12→00:45 的 8/8 次失败全是「帧离群被丢弃 0/3」，而补来的两帧
            # 彼此只差 0~31 个像素（屏幕早停了，是我们拿着旧帧）；换成共识帧，探针就在
            # 闸后第 3/6 区读出 8。多截这一帧实测 0.05s，比一次盲做便宜得多。
            fresh = self.adb.get_screenshot()
            required_cost = self._read_task_cost(
                screen_image=fresh if fresh is not None else frame)
            self._stat_last_required_cost = required_cost
            if required_cost is None:
                if self._perform_stand_action_sequence(force_verify=not is_read_success):
                    self.log("   -> 盲做成功")
                    self.stand_skip_index = 0
                    self.doing_task_forbidden_until = time.time() + 6.0
                    self.next_list_refresh_time = time.time() + 6.0
                    return True
                else:
                    if self.in_staff_shortage_mode:
                        self.log("🛑 盲做触发人员不足")
                        self.close_window()
                        if self._try_get_bonus_staff():
                            self.stand_skip_index = 0
                            return True
                    self.stand_skip_index += 1
                    return False
            self.log(f"   -> 需求: {required_cost}+1 | 可用: {avail_staff}")

            if avail_staff >= (required_cost + 1):
                self.in_staff_shortage_mode = False
                self._next_staff_recovery_probe_time = 0.0
                green_screen = self.adb.get_screenshot()
                if self._locate_on_screen('green_dot.png', green_screen, region=self.REGION_GREEN_DOT):
                    self.log("   -> ✅ 地勤人员充足，开始分配")
                    if self._perform_stand_action_sequence(force_verify=not is_read_success):
                        self.log("   -> 地勤保障开始成功")
                        self.stand_skip_index = 0
                        self.doing_task_forbidden_until = time.time() + 6.0
                        self.next_list_refresh_time = time.time() + 6.0
                        return True
                    else:
                        if not self.in_staff_shortage_mode:
                            self.log("   -> 操作未成功，跳过本架")
                            self.stand_skip_index += 1
                            return False
                else:
                    self.log("   -> ⚠️ 人员充足但未检测到绿点，跳过")
                    self.close_window()
                    return False

            self.log(f"🛑 人力不足 (缺 {required_cost + 1 - avail_staff})，跳过本架尝试下一架")
            self.close_window()
            if self._try_get_bonus_staff():
                self.log("   -> 领取成功，重试")
                self.stand_skip_index = 0
                return True
            # 逐架跳过而非全局阻断：仅跳过当前不能满足的飞机
            self.stand_skip_index += 1
            # 连续3架以上都失败才进入全局短缺模式，且冷却日志避免刷屏
            if self.stand_skip_index >= 3:
                self.in_staff_shortage_mode = True
                self._next_staff_recovery_probe_time = time.time() + self._staff_recovery_probe_interval
                now_ts = time.time()
                last_log = getattr(self, '_last_staff_shortage_log_ts', 0.0)
                if now_ts - last_log > 8.0:  # 8秒内不重复刷短缺日志
                    self.log(f"🛑 连续 {self.stand_skip_index} 架均人力不足，进入短缺模式，{self._staff_recovery_probe_interval}s 后探测恢复")
                    self._last_staff_shortage_log_ts = now_ts
            self.last_known_available_staff = avail_staff
            return False

    def handle_ice_task(self, target_pos=None):
        self.sleep(0.2)
        if not self._verify_and_redirect('status_ice.png'): return True
        self.log(">>> [任务] 处理除冰...")
        ice_timeout = 1.0 if getattr(self.adb, 'screenshot_method', 'adb') in ('nemu_ipc', 'uiautomator2') else 3.0
        if self.wait_and_click('start_ice.png', timeout=ice_timeout, click_wait=0.5):
            self.log("   -> 除冰开始")
            return True
        self.log("⚠️ 未找到除冰按钮")
        self.close_window()
        return False

    def handle_repair_task(self, target_pos=None):
        self.sleep(0.2)
        self.log(">>> [任务] 处理维修/维护...")
        action_buttons = ['go_repair.png', 'start_repair.png', 'start_general.png']
        start_time = time.time()
        repair_timeout = 1.0 if getattr(self.adb, 'screenshot_method', 'adb') in ('nemu_ipc', 'uiautomator2') else 3.0
        while time.time() - start_time < repair_timeout:
            self._check_running()
            screen = self.adb.get_screenshot()
            if screen is None: continue
            bx, by, bw, bh = self.REGION_BOTTOM_ROI
            roi_img = screen[by:by + bh, bx:bx + bw]
            for btn in action_buttons:
                res = self.adb.locate_image(self.icon_path + btn, confidence=0.8, screen_image=roi_img)
                if res:
                    abs_x = res[0] + bx
                    abs_y = res[1] + by
                    self.adb.click(abs_x, abs_y)
                    self.log(f"   -> ✅ 维护开始 ({btn})")
                    self.sleep(0.5)
                    if btn == 'start_repair.png':
                        self._check_running()
                        s2 = self.adb.get_screenshot()
                        if s2 is not None:
                            roi2 = s2[by:by + bh, bx:bx + bw]
                            res2 = self.adb.locate_image(self.icon_path + 'go_repair.png', confidence=0.8, screen_image=roi2)
                            if res2:
                                self.adb.click(res2[0] + bx, res2[1] + by)
                                self.log("   -> ✅ 点击 go_repair")
                                self.sleep(0.5)
                    return True
            time.sleep(0.1)
        self.log("⚠️ 未找到维修按钮")
        self.close_window()
        return False

    def _try_get_bonus_staff(self):
        if not self.enable_bonus_staff: return False
        now = time.time()
        if now < self.next_bonus_retry_time: return False
        self.log(">>> [福利] 开始领取流程...")
        if self.find_and_click('top_ground_staff.png', wait=0.8):
            self.adb.click(800, 580)
            self.sleep(2.0)
            if self.wait_and_click('get_staff.png', timeout=2.0, click_wait=1.0, confidence=0.7):
                self.log("   -> ✅ 领取成功！")
                self.sleep(2.0)
                self.next_bonus_retry_time = time.time() + (2 * 60 * 60)
                # back.png 偏移量减小
                self.find_and_click('back.png', wait=0.5, random_offset=2)
                self.sleep(3.0)
                return True
            else:
                self.log("   -> 未找到领取按钮")
                self.next_bonus_retry_time = time.time() + (15 * 60)
                # back.png 偏移量减小
                self.find_and_click('back.png', wait=0.5, random_offset=2)
                self.sleep(3.0)
                return True
        self.log("❌ 未找到顶部地勤图标")
        self.next_bonus_retry_time = time.time() + (15 * 60)
        return False

    def _perform_stand_action_sequence(self, force_verify=False):
        if self.slide_min_duration >= self.slide_max_duration:
            rand_duration = self.slide_min_duration
        else:
            rand_duration = random.randint(self.slide_min_duration, self.slide_max_duration)

        start_x = int(random.gauss(494, 5))
        start_y = int(random.gauss(574, 5))
        end_x = random.randint(800, 900)
        end_y = int(random.gauss(574, 5))

        self.log(f"   -> [动作] 拟人滑块: ({start_x},{start_y})->({end_x},{end_y}) 耗时:{rand_duration}ms")
        self.adb.swipe(start_x, start_y, end_x, end_y, duration_ms=rand_duration)

        self.sleep(0.1)
        agent_x = int(random.gauss(803, 5))
        agent_y = int(random.gauss(646, 5))
        self.adb.click(agent_x, agent_y)
        self.sleep(0.3)

        if self.safe_locate('insufficient_ground_staff.png', confidence=0.7):
            self.log("🛑 警告：人员不足 (盲操作后检测)")
            self.in_staff_shortage_mode = True
            self.last_known_available_staff = 0
            self.close_window()
            return False

        should_skip = self.enable_skip_staff and (not force_verify)
        if should_skip:
            self.log("   -> [极速] 跳过地勤验证")
        else:
            if self.enable_skip_staff and force_verify:
                self.log("   -> [安全] 地勤人数未知，强制执行验证")
            self.sleep(0.2)
            check_x, check_y = 63, 546
            b, g, r = self.adb.get_pixel_color(check_x, check_y)
            target_b, target_g, target_r = 153, 220, 96
            diff = abs(b - target_b) + abs(g - target_g) + abs(r - target_r)
            is_green = diff < 100

            if is_green:
                self.log("   -> [颜色检测] ✅ 通过")
            else:
                self.log(f"   -> [颜色检测] ❌ 失败 (diff={diff})")

            is_success_icon = self.safe_locate('stand_agent_true.png', confidence=0.85)
            if is_success_icon:
                self.log("   -> [图标检测] ✅ 通过")
            else:
                self.log("   -> [图标检测] ❌ 失败")
            if not (is_green and is_success_icon):
                self.log("🛑 验证失败：颜色或图标未通过")
                if self.safe_locate('insufficient_ground_staff.png', confidence=0.7):
                    self.log("   -> 原因：发现了人员不足警告，跳过本架")
                    self.stand_skip_index += 1
                    if self.stand_skip_index >= 3:
                        self.in_staff_shortage_mode = True
                        self._next_staff_recovery_probe_time = time.time() + self._staff_recovery_probe_interval
                self.close_window()
                return False

        if self.wait_and_click('start_ground_support.png', timeout=2.0, click_wait=0):
            self._stat_stand_count += 1
            self._stat_session_stand_count += 1
            cost = self._stat_last_required_cost
            if cost is not None:
                add_staff = cost + 1
                self._stat_stand_staff += add_staff
                self._stat_session_stand_staff += add_staff
            self.sleep(0.5)
            return True
        else:
            if self.safe_locate('insufficient_ground_staff.png', confidence=0.7):
                self.log("🛑 警告：人员不足 (寻找开始按钮时)，跳过本架")
                self.stand_skip_index += 1
                if self.stand_skip_index >= 3:
                    self.in_staff_shortage_mode = True
                    self._next_staff_recovery_probe_time = time.time() + self._staff_recovery_probe_interval
            self.close_window()
            return False

    def _check_and_recover_interface(self, current_screen=None):
        now_ts = time.time()
        if now_ts < self._next_interface_check_time:
            return
        self._next_interface_check_time = now_ts + self._interface_check_interval

        main_hit = self._locate_on_screen('main_interface.png', current_screen, confidence=0.8, region=self.REGION_MAIN_ANCHOR)
        if main_hit:
            self.last_seen_main_interface_time = now_ts
            return
        if current_screen is None and self.safe_locate('main_interface.png', region=self.REGION_MAIN_ANCHOR, confidence=0.8):
            self.last_seen_main_interface_time = now_ts
            return
        if not self.enable_anti_stuck:
            return
        elapsed = now_ts - self.last_seen_main_interface_time
        if elapsed > self.STUCK_TIMEOUT:
            self._record_anti_stuck_trigger(f"未检测到主界面已 {int(elapsed)} 秒，尝试强行返回")

            # First Start 恢复逻辑
            if self.find_and_click('first_start_1.png', wait=0.3):
                self.log("   -> 尝试 First Start 恢复流程...")
                fs_start = time.time()
                found_step2 = False
                while time.time() - fs_start < 4.0:
                    self._check_running()
                    if self.find_and_click('first_start_2.png', wait=0.3):
                        found_step2 = True
                        break
                    self.sleep(0.3)

                if found_step2:
                    self.log("   -> 正在等待返回主界面...")
                    wait_main = time.time()
                    while time.time() - wait_main < 15.0:
                        self._check_running()
                        if self.safe_locate('main_interface.png', region=self.REGION_MAIN_ANCHOR, confidence=0.8):
                            self.last_seen_main_interface_time = time.time()
                            self.log("   -> ✅ 恢复成功")
                            return
                        self.sleep(0.5)

            if self.wait_and_click('back.png', timeout=0.8, click_wait=0.3, random_offset=2):
                self.log("   -> 点击了 Back 按钮")
                self.last_seen_main_interface_time = time.time()
                return
            if self.wait_and_click('cancel.png', timeout=0.8, click_wait=0.3):
                self.log("   -> 点击了 Cancel 按钮")
                self.last_seen_main_interface_time = time.time()
                return
            self.log("   -> 尝试盲点关闭区域")
            self.close_window()
            self.last_seen_main_interface_time = time.time() - (self.STUCK_TIMEOUT - 5)

    def _task_key(self, task):
        center = task.get('center', (0, 0))
        return f"{task.get('name', '')}:{center[0]}:{center[1]}"

    def _is_task_on_cooldown(self, task):
        key = self._task_key(task)
        until = self._task_fail_cooldown.get(key, 0.0)
        return time.time() < until

    def _mark_task_failed(self, task):
        key = self._task_key(task)
        self._task_fail_cooldown[key] = time.time() + self._task_fail_cooldown_sec

    def _cleanup_task_cooldown(self):
        now = time.time()
        expired = [k for k, v in self._task_fail_cooldown.items() if v <= now]
        for k in expired:
            self._task_fail_cooldown.pop(k, None)

    def _execute_task(self, task, screen=None):
        # 短缺模式下跳过冗余日志，减少 I/O 卡顿
        if not (self.in_staff_shortage_mode and task['type'] == 'stand'):
            self.log(f"识别结果: {task['name']} (分数: {task['score']:.2f})")
        self.adb.click(task['center'][0] + 60, task['center'][1], random_offset=8)
        # handler 是无参调用的（target_pos 从来没传进去），所以把这一架的列表位置
        # 和**扫描那一帧上的卡片正面哈希**记在这里，给进场的弱标签当身份用。
        # 哈希必须取自"扫到这条候选的那一帧"：handler 里再截图就晚了，列表会重排。
        self._current_task = {'type': task['type'], 'name': task['name'],
                              'center': tuple(task['center']),
                              'card': (self._card_identity(screen, task['center'])
                                       if screen is not None else None)}
        try:
            result = task['handler']()
        except (StopSignal, KeyboardInterrupt, SystemExit):
            raise
        except TypeError:
            result = task['handler'](None)

        if result:
            self._task_fail_cooldown.pop(self._task_key(task), None)
            return True

        self._mark_task_failed(task)
        self.log(f"📋 [调度] 当前任务未满足，自动切换下一任务: {task['name']}")
        return False

    # ═══════════════════════════════════════════════════════════
    #  实时智能状态机 — 秒级响应核心
    # ═══════════════════════════════════════════════════════════

    # 游戏界面状态枚举
    STATE_MAIN = 'main'             # 主界面（可看到飞机列表）
    STATE_TASK_DETAIL = 'task'      # 任务详情弹窗
    STATE_TOWER_MENU = 'tower'      # 塔台菜单
    STATE_POPUP = 'popup'           # 弹窗（领奖/错误/确认）
    STATE_UNKNOWN = 'unknown'       # 无法识别
    STATE_TRANSITION = 'transition' # 界面切换过渡中

    def _reward_overlay_present(self, screen):
        """中间领奖区里是否压着领奖按钮 —— 用来把"盖住屏幕中央的结算弹窗"
        从"主界面"里分出来。

        只认 get_award_1..4 这四个领奖图标，不用 REWARD_FLOW_BUTTONS 全集：
        那里面 push_back / taxi_to_runway / start_general 是**飞机动作按钮**，
        正常主界面上也会出现，拿它们判弹窗会把正常界面误判成弹窗。
        实测分离度很干净：这张弹窗截图上四个图标 ROI 内 0.73~0.94，
        同一批图标在没有弹窗的实时画面 ROI 内只有 0.19~0.24。
        阈值取 0.65，与 _periodic_15s_check 的兜底扫描一致。
        """
        rx, ry, rw, rh = self.REGION_REWARD_RECOVERY
        h, w = screen.shape[:2]
        if ry + rh > h or rx + rw > w:
            return False
        roi = screen[ry:ry + rh, rx:rx + rw]
        for btn in ('get_award_1.png', 'get_award_2.png',
                    'get_award_3.png', 'get_award_4.png'):
            if self.adb.locate_image(self.icon_path + btn, confidence=0.65,
                                     screen_image=roi):
                return True
        return False

    def _quick_detect_state(self, screen):
        """毫秒级游戏界面状态识别（纯视觉，零 OCR）。
        
        检测顺序按出现频率排序，命中即返回，避免全量扫描。
        利用截图缓存，连续调用不会重复抓取。
        """
        if screen is None:
            return self.STATE_UNKNOWN

        h, w = screen.shape[:2]
        # 边界检查
        if h < 100 or w < 100:
            return self.STATE_UNKNOWN

        # 1. 主界面检测（最高频，优先检查主界面锚点图标）
        loc = self.adb.locate_image(
            self.icon_path + 'main_interface.png',
            confidence=0.75,
            screen_image=screen[self.REGION_MAIN_ANCHOR[1]:self.REGION_MAIN_ANCHOR[1]+self.REGION_MAIN_ANCHOR[3],
                                self.REGION_MAIN_ANCHOR[0]:self.REGION_MAIN_ANCHOR[0]+self.REGION_MAIN_ANCHOR[2]]
        )
        if loc is not None:
            # 主界面锚点在弹窗底下依然完好：结算弹窗只盖中间，左面板 / 底部 dock /
            # 右侧列表都露着，实测「领取奖励并续签航线」那张弹窗上 main_interface.png
            # 仍有 0.983 分。于是这里直接判 STATE_MAIN，唯一会处理领奖弹窗的
            # _handle_popup_state 根本没机会跑 —— 结果脚本对着被挡住的机位面板连做
            # 22 次「读取花费失败，盲做」+「验证失败」，卡了约 2.5 分钟才靠 anti_stuck
            # 兜回来。所以判主界面之前，先看中间领奖区有没有按钮压着。
            if self._reward_overlay_present(screen):
                return self.STATE_POPUP
            return self.STATE_MAIN

        # 2. 任务详情弹窗（检测任务状态图标区域）
        rx, ry, rw, rh = self.REGION_STATUS_TITLE
        if ry + rh <= h and rx + rw <= w:
            status_icons = ['status_stand.png', 'status_takeoff.png', 'status_taxiing.png',
                           'status_approach.png', 'status_ice.png', 'status_doing.png']
            status_roi = screen[ry:ry+rh, rx:rx+rw]
            for icon in status_icons:
                if self.adb.locate_image(self.icon_path + icon, confidence=0.7, screen_image=status_roi):
                    return self.STATE_TASK_DETAIL

        # 3. 塔台菜单（检测 tower_1.png）
        tower_roi_y, tower_roi_h = 271, 56
        tower_roi_x, tower_roi_w = 32, 58
        if tower_roi_y + tower_roi_h <= h and tower_roi_x + tower_roi_w <= w:
            tower_roi = screen[tower_roi_y:tower_roi_y+tower_roi_h, tower_roi_x:tower_roi_x+tower_roi_w]
            if self.adb.locate_image(self.icon_path + 'tower_1.png', confidence=0.78, screen_image=tower_roi):
                return self.STATE_TOWER_MENU

        # 4. 弹窗检测（error_ok, yes, delay 等）
        popup_icons = ['error_ok.png', 'yes.png', 'delay.png', 'delay_1.png',
                       'get_award_1.png', 'get_award_2.png', 'get_award_3.png', 'get_award_4.png']
        for icon in popup_icons:
            if self.adb.locate_image(self.icon_path + icon, confidence=0.65, screen_image=screen):
                return self.STATE_POPUP

        return self.STATE_UNKNOWN

    def _handle_popup_state(self, screen):
        """智能弹窗处理：根据弹窗类型自动选择合适的关闭方式。"""
        # 错误弹窗
        if self._locate_on_screen('error_ok.png', screen, confidence=0.75):
            self.log("⚡ [秒处理] 检测到错误弹窗，自动关闭")
            self.adb.click(715, 546, random_offset=8)
            self.sleep(0.1)
            return True
        # 确认弹窗
        if self._locate_on_screen('yes.png', screen, confidence=0.72):
            self.log("⚡ [秒处理] 检测到确认弹窗，自动点击")
            self.adb.click(715, 546, random_offset=8)
            self.sleep(0.1)
            return True
        # 延时弹窗
        for btn in ('delay.png', 'delay_1.png'):
            pos = self._locate_on_screen(btn, screen, confidence=0.7)
            if pos:
                self.log(f"⚡ [秒处理] 检测到延时弹窗({btn})，自动确认")
                self.adb.click(pos[0], pos[1], random_offset=5)
                self.sleep(0.1)
                return True
        # 领奖弹窗
        rx, ry, rw, rh = self.REGION_REWARD_RECOVERY
        if ry + rh <= screen.shape[0] and rx + rw <= screen.shape[1]:
            reward_roi = screen[ry:ry+rh, rx:rx+rw]
            for btn in ('get_award_1.png', 'get_award_2.png', 'get_award_3.png', 'get_award_4.png'):
                pos = self.adb.locate_image(self.icon_path + btn, confidence=0.6, screen_image=reward_roi)
                if pos:
                    self.log(f"⚡ [秒处理] 检测到领奖弹窗({btn})，自动领取")
                    self.adb.click(pos[0] + rx, pos[1] + ry, random_offset=8)
                    self.sleep(0.15)
                    return True
        return False

    def _match_unassigned_slot(self, screen, match_center_y):
        """在卡片右栏匹配未分配负样本，返回 (模板名, 分值)；未命中返回 (None, 0.0)。

        未分配航班的卡片右上是红色 "--"（已分配为三字码）、右下是固定徽标（已分配为各国国旗），
        两者都不依赖机型/机位字母，因此可作稳定判据。
        """
        x0, x1 = self.UNASSIGNED_SLOT_X
        top = int(match_center_y) - self.UNASSIGNED_CARD_TOP_DY
        if top < 0 or screen.shape[1] < x1 or not self.unassigned_templates:
            return None, 0.0
        best_name, best_score = None, 0.0
        for name, tmpl in self.unassigned_templates.items():
            if tmpl is None:
                continue
            dy0, dy1 = self.UNASSIGNED_SLOT_DY.get(name, (-2, 62))
            y0, y1 = top + dy0, top + dy1
            if y0 < 0 or y1 > screen.shape[0] or y1 - y0 <= tmpl.shape[0]:
                continue
            try:
                roi = cv2.cvtColor(screen[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
                res = cv2.matchTemplate(roi, cv2.cvtColor(tmpl, cv2.COLOR_BGR2GRAY), cv2.TM_CCOEFF_NORMED)
                score = float(res.max())
            except Exception:
                continue
            if score > best_score:
                best_name, best_score = name, score
        return best_name, best_score

    def _log_unassigned_skip(self, match_info, name, score):
        now = time.time()
        if now - self._unassigned_skip_log_ts < 10.0:
            return
        self._unassigned_skip_log_ts = now
        self.log(f"⏭ [跳过] 列表中存在未分配航班（需人工处理），已忽略 {match_info['name']} 分值{score:.2f} 命中{name}")

    def _log_unassigned_pass(self, best, name, score):
        """预筛「放行」分支的诊断：命中了任务图标、但负样本分低于阈值没跳过时，
        记一行真实分值。**只记账、不改判定**（改判定是等这数字出来之后的事）。

        为什么单独补这条：_log_unassigned_skip 只在 score>=阈值（真跳过）时打日志，
        放行时整条路径静默 —— 于是"预筛一次没命中"到底是①阈值偏高（分卡在 0.7 上下）
        还是②ROI/top 偏移错（负样本根本没落在 1440-1512，分只有 0.2 甚至 None），
        光看日志分不出来。这条把放行时的 负样本模板名+分值+该行任务图标+center_y
        打出来，对着未分配的 A388 读一屏就能判死。
        用 🔬 不用 ⚠️：带 ⚠️/『超时』的行会喂防卡死、真打设备。独立时间戳节流。
        """
        now = time.time()
        if now - self._unassigned_pass_log_ts < 15.0:
            return
        self._unassigned_pass_log_ts = now
        self.log("🔬 [预筛放行] 任务图标=%s center_y=%d｜负样本=%s 分=%.2f（阈值%.2f，未跳过）"
                 % (best['name'], best['center'][1], name, score, self.UNASSIGNED_MATCH_CONF))

    def _scan_tasks_ultra_fast(self, screen):
        """超快速任务检测：单帧内并行匹配所有任务类型，返回匹配列表。
        
        优化要点：
        1. 复用截图缓存，不重复抓取
        2. 单次遍历所有模板，避免多次 matchTemplate 调用
        3. 仅扫描任务列表 ROI 列（60px 宽），大幅减少计算量
        """
        lx, ly, lw, lh = self.LIST_ROI_X, 0, self.LIST_ROI_W, self.LIST_ROI_H
        if screen.shape[1] < lx + lw or screen.shape[0] < lh:
            return []
        list_roi = screen[ly:ly+lh, lx:lx+lw]

        all_matches = []
        for name, tmpl in self.task_templates.items():
            if tmpl is None:
                continue
            try:
                res = cv2.matchTemplate(list_roi, tmpl, cv2.TM_CCOEFF_NORMED)
            except Exception:
                continue

            # 动态阈值：根据图标类型微调
            base_conf = 0.70
            if 'doing' in name:
                base_conf = 0.76
            elif 'approach' in name:
                base_conf = 0.68
            elif 'stand' in name:
                base_conf = 0.72

            ys, xs = np.where(res >= base_conf)
            if len(xs) == 0:
                # 宽松回退
                fallback = max(base_conf - 0.06, 0.62)
                ys, xs = np.where(res >= fallback)

            bucket = {}
            for x, y in zip(xs, ys):
                key = (int(x) // 8, int(y) // 8)
                score = float(res[y, x])
                old = bucket.get(key)
                if old is None or score > old['score']:
                    bucket[key] = {
                        'center': (int(x) + tmpl.shape[1] // 2 + lx, int(y) + tmpl.shape[0] // 2),
                        'score': score,
                        'name': name,
                    }
            all_matches.extend(bucket.values())

        if not all_matches:
            return []

        # 按行分组取最高分
        all_matches.sort(key=lambda d: d['center'][1])
        final = []
        i = 0
        while i < len(all_matches):
            row = [all_matches[i]]
            anchor_y = all_matches[i]['center'][1]
            j = i + 1
            while j < len(all_matches) and abs(all_matches[j]['center'][1] - anchor_y) <= 24:
                row.append(all_matches[j])
                j += 1
            best = max(row, key=lambda d: d['score'])
            if self.enable_skip_unassigned:
                name, score = self._match_unassigned_slot(screen, best['center'][1])
                if score >= self.UNASSIGNED_MATCH_CONF:
                    self._log_unassigned_skip(best, name, score)
                    i = j
                    continue
                # 放行：负样本分低于阈值，这一行仍要进 final —— 补一行真实分值供判死
                self._log_unassigned_pass(best, name, score)
            final.append(best)
            i = j
        return final

    def _map_task_to_handler(self, match_info):
        """将匹配结果映射到处理函数和任务类型。"""
        name = match_info['name']
        mapping = {
            'pending_ice.png':     ('ice',     self.handle_ice_task,         'task_ice'),
            'pending_repair.png':  ('repair',  self.handle_repair_task,      'task_repair'),
            'pending_doing.png':   ('doing',   self.handle_vehicle_check_task, 'task_doing'),
            'pending_approach.png':('approach',self.handle_approach_task,    'task_approach'),
            'pending_taxiing.png': ('taxiing', self.handle_taxiing_task,     'task_taxiing'),
            'pending_takeoff.png': ('takeoff', self.handle_takeoff_task,     'task_takeoff'),
            'pending_stand.png':   ('stand',   self.handle_stand_task,       'task_stand'),
        }
        t_type, handler, module = mapping.get(name, ('other', None, None))
        if module and not self._is_module_enabled(module):
            return None
        return {
            'type': t_type,
            'handler': handler,
            'score': match_info['score'],
            'name': name,
            'center': match_info['center'],
        }

    def scan_and_process(self):
        """智能秒级扫描：状态机驱动 + 截图缓存 + 超快速任务检测。
        
        流程：
        1. 获取截图（缓存复用）
        2. 快速状态检测 → 弹窗/过渡态立即处理
        3. 仅在主界面执行任务扫描
        4. 匹配到任务即刻执行
        """
        # 使用缓存截图，同一帧内所有检测共享
        screen = self.adb.get_screenshot_cached(max_age_ms=30)
        if screen is None:
            self._scan_screenshot_fails += 1
            if self._scan_screenshot_fails >= 5:
                self.log(f"⚠️ [连接] 截图连续{self._scan_screenshot_fails}次失败，尝试重建...")
                self._scan_screenshot_fails = 0
                try:
                    self.adb.connect()
                    self.adb._start_persistent_shell()
                except Exception as e:
                    self.log(f"⚠️ [连接] ADB 重连异常: {e}")
                self.sleep(1.0)
            return False
        self._scan_screenshot_fails = 0

        # ── 阶段 0：快速状态检测 ──
        state = self._quick_detect_state(screen)

        # 弹窗 → 秒处理
        if state == self.STATE_POPUP:
            self._handle_popup_state(screen)
            self.sleep(0.03)
            return True

        # 非主界面（过渡/未知/塔台菜单）→ 尝试关窗回归主界面
        if state == self.STATE_TOWER_MENU:
            self.log("⚡ [状态] 检测到塔台菜单，关闭回归主界面")
            self._close_tower_menu(fast=True)
            return True

        if state == self.STATE_TASK_DETAIL:
            # 已在任务详情中，由各 handler 内部处理，此处仅做界面恢复
            self._check_and_recover_interface(current_screen=screen)
            return False

        if state != self.STATE_MAIN:
            # 过渡态或未知态 → 周期性检查 + 尝试关窗
            self._periodic_15s_check(screen=screen)
            if self._check_and_perform_auto_delay(screen):
                return True
            return False

        # ── 阶段 1：主界面常规维护 ──
        self._check_and_recover_interface(current_screen=screen)
        self._periodic_15s_check(screen=screen)
        self._cleanup_task_cooldown()

        # ── 阶段 2：红灯最高优先级 ──
        if self._check_and_perform_auto_delay(screen):
            return True

        # ── 阶段 3：实时地勤检测（绿点快速预检 + OCR）──
        now = time.time()
        staff_check_interval = 0.6 if (self.in_staff_shortage_mode or self.stand_skip_index > 0) else 1.2
        if now - self.last_staff_check_time > staff_check_interval:
            fast_staff_ok = (self._locate_on_screen('green_dot.png', screen,
                              region=self.REGION_GREEN_DOT) is not None)
            if fast_staff_ok and not self.in_staff_shortage_mode and self.stand_skip_index == 0:
                self.last_staff_check_time = now
            else:
                staff_val = self.check_global_staff(screen_image=screen)
                self._update_staff_tracker(staff_val)
                self.last_staff_check_time = now
                # 短缺恢复检测：地勤恢复到充足水平自动退出短缺模式
                if self.in_staff_shortage_mode or self.stand_skip_index > 0:
                    prev = self.last_checked_avail_staff
                    if staff_val is not None:
                        should_recover = False
                        if prev != -1 and staff_val != prev:
                            self.log(f"✅ [实时] 地勤变化 ({prev}→{staff_val})，恢复执行")
                            should_recover = True
                        elif staff_val >= 15:
                            self.log(f"✅ [实时] 地勤充足 ({staff_val})，恢复执行")
                            should_recover = True
                        else:
                            req = self._stat_last_required_cost
                            if req is not None and staff_val >= (req + 1):
                                self.log(f"✅ [实时] 地勤满足需求 ({staff_val}>={req+1})，恢复执行")
                                should_recover = True
                        if should_recover:
                            self.in_staff_shortage_mode = False
                            self.stand_skip_index = 0
                            self._next_staff_recovery_probe_time = 0.0
                        self.last_checked_avail_staff = staff_val

        # ── 阶段 4：超快速任务扫描 ──
        raw_matches = self._scan_tasks_ultra_fast(screen)
        tasks = []
        for m in raw_matches:
            mapped = self._map_task_to_handler(m)
            if mapped:
                tasks.append(mapped)

        if not tasks:
            if not self._no_candidate_closed:
                self._no_candidate_closed = True
                self.close_window()
            return False

        self._no_candidate_closed = False

        # 分离 Doing 任务（高优先级）
        doing_tasks = [t for t in tasks if t['type'] == 'doing']
        other_tasks = [t for t in tasks if t['type'] != 'doing']

        # Doing 任务优先秒处理
        if not self.enable_no_takeoff_mode:
            for dt in doing_tasks:
                if self.paused:  # 架次边界响应暂停（暂停检查只在主循环顶部，批处理循环内须自查）
                    return False
                if time.time() <= self.doing_task_forbidden_until:
                    continue
                if self._is_task_on_cooldown(dt):
                    continue
                self.log(f"⚡ [秒处理] Doing 任务 (分数:{dt['score']:.2f})")
                if self._execute_task(dt, screen):
                    return True

        # 构建有效候选
        valid = []
        skips = self.stand_skip_index
        for t in other_tasks:
            if self.enable_no_takeoff_mode:
                # 不起飞模式下所有非 Doing 任务都有效
                if t['type'] == 'stand':
                    if self.in_staff_shortage_mode:
                        if time.time() < self._next_staff_recovery_probe_time:
                            continue
                        self._next_staff_recovery_probe_time = time.time() + self._staff_recovery_probe_interval
                    elif skips > 0:
                        skips -= 1
                        continue
            if self._is_task_on_cooldown(t):
                continue
            valid.append(t)

        if not valid:
            if self.enable_no_takeoff_mode:
                strat = self._get_no_takeoff_strategy()
                if strat == 'landing_stand_cycle':
                    self._toggle_no_takeoff_cycle_side(reason="当前分组无任务")
                    self._periodic_15s_check(force_initial_filter_check=True)
            if not self._no_candidate_closed:
                self._no_candidate_closed = True
                self.close_window()
            return False

        self._no_candidate_closed = False

        # 随机排序（可选）
        if self.enable_random_task and len(valid) > 1:
            if random.random() < 0.8:
                first = random.choice(valid[:min(3, len(valid))])
            else:
                rest = valid[min(3, len(valid)):]
                first = random.choice(rest if rest else valid[:1])
            ordered = [first] + [t for t in valid if t is not first]
        else:
            ordered = valid

        # 列表刷新冷却
        if 0 < self.next_list_refresh_time - time.time() < 0.6:
            self.sleep(self.next_list_refresh_time - time.time() + 0.3)
            return False

        # 执行任务
        for task in ordered:
            # 架次边界必须自查暂停，和上面 Doing 循环是同一件事：暂停检查只在主循环
            # 顶部（_do_main_loop 开头的 _check_paused），而这里一列候选可能有十几架。
            # 短缺模式下最明显 —— handle_stand_task 人力不足时走的是
            # 「stand_skip_index += 1；return False」（跳过这架试下一架），
            # 于是按了暂停它还要把整列走完才停手。
            if self.paused:
                return False
            if self._execute_task(task, screen):
                return True
        return False
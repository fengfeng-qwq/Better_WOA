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
                   REF_WIDTH, REF_HEIGHT, paths, OFFICIAL_REPO_NAME,
                   vision, tower_text, tasks)
from core.stability import FrameStability, thumbnail as _thumb, similarity as _sim
from core.framevote import diff_matrix as _fdiff, outlier_index as _foutlier, usable as _fusabler
from core.textocr import TextOcr, context_crop
from core.staff_decider import choose_staff, CONF_THRESHOLD, parse_staff_val
from core.slotfamily import SlotFamily
from core.airport_id import (AIRPORT_CHECK_SEC, REGION_AIRPORT_CODE, read_airport,
                             read_list_codes, find_list_row, read_left_card,
                             LIST_TAP_X, SCROLL_FORWARD, SCROLL_BACK,
                             AIRPORT_BACK_TPL, AIRPORT_TITLE_START_ROI)
from core.schedule import RotationPlan






from mixins.init_core import BotInitCoreMixin
from mixins.init_templates import BotInitTemplatesMixin
from mixins.run_loop import BotRunLoopMixin
from mixins.run_shell import BotRunShellMixin
from mixins.config_setters import BotConfigSettersMixin
from mixins.vision_primitives import BotVisionPrimitivesMixin
from mixins.filter_menu import BotFilterMenuMixin
from mixins.tower_state import BotTowerStateMixin
from mixins.no_takeoff import BotNoTakeoffMixin
from mixins.category_nav import BotCategoryNavMixin
from mixins.airport_switch import BotAirportSwitchMixin
from mixins.airport_list import BotAirportListMixin
from mixins.periodic_checks import BotPeriodicChecksMixin
from mixins.tower_time_read import BotTowerTimeReadMixin
from mixins.tower_countdown import BotTowerCountdownMixin
from mixins.tower_schedule import BotTowerScheduleMixin
from mixins.delay_slider import BotDelaySliderMixin
from mixins.delay_async import BotDelayAsyncMixin
from mixins.staff_read import BotStaffReadMixin
from mixins.cost_read import BotCostReadMixin
from mixins.frame_stability import BotFrameStabilityMixin
from mixins.anti_stuck import BotAntiStuckMixin
from mixins.vehicle import BotVehicleMixin
from mixins.landing_judge import BotLandingJudgeMixin
from mixins.takeoff_taxi import BotTakeoffTaxiMixin
from mixins.stand_tasks import BotStandTasksMixin
from mixins.task_scan import BotTaskScanMixin
from mixins.popup_state import BotPopupStateMixin
from mixins.stats_debug import BotStatsDebugMixin
from mixins.gold_shop import BotGoldShopMixin

# 向后兼容别名
WOA_FEATURE_GUARD_TOKEN = FEATURE_GUARD_TOKEN


class WoaBot(BotInitCoreMixin, BotInitTemplatesMixin, BotRunLoopMixin, BotRunShellMixin, BotConfigSettersMixin, BotVisionPrimitivesMixin, BotFilterMenuMixin, BotTowerStateMixin, BotNoTakeoffMixin, BotCategoryNavMixin, BotAirportSwitchMixin, BotAirportListMixin, BotPeriodicChecksMixin, BotTowerTimeReadMixin, BotTowerCountdownMixin, BotTowerScheduleMixin, BotDelaySliderMixin, BotDelayAsyncMixin, BotStaffReadMixin, BotCostReadMixin, BotFrameStabilityMixin, BotAntiStuckMixin, BotVehicleMixin, BotLandingJudgeMixin, BotTakeoffTaxiMixin, BotStandTasksMixin, BotTaskScanMixin, BotPopupStateMixin, BotStatsDebugMixin, BotGoldShopMixin):














    def __init__(self, log_callback=None, config_callback=None, instance_id=1):
        # 三段透传 __init__ 的形参：原 __init__ 里这些属性就取自它们，顺序与拆前一致
        self._init_core_state(log_callback, config_callback, instance_id)
        self._init_tower_delay(log_callback, config_callback, instance_id)
        self._init_no_takeoff_errors(log_callback, config_callback, instance_id)
        self._init_scan_templates(log_callback, config_callback, instance_id)
        self._init_gold_shop(log_callback, config_callback, instance_id)























    # ─── 筛选按钮识图引擎 ────────────────────────────────














    # ── 不起飞模式策略（带稳定性保护） ──











    # ─── 右侧类别栏切换（先点后验：保证至少点击一次，再像素验证重试）──────














    # 游戏在某个版本把这条菜单从「更改机场」改成了「切换机场」。只认老文案时实测最高分
    # 0.606（只对上「机场」两个字），过不了 0.75 阈值，于是轮转与小退都点不动这条菜单
    # —— 2026-11-01 真机实测。两种都留：新文案在前，老客户端仍然认得出来。
    AIRPORT_MENU_BUTTONS = ("change_airport_v2.png", "change_airport.png")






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
        self._tower_detection_state = "unknown"
        self._tower_was_active = False
        self._tower_off_force_mode1 = False
        self._tower_delay_deadline = 0.0
        self._tower_active_slots = [False, False, False, False]
        self._tower_last_remaining = None
        self._tower_last_remaining_ts = 0.0
        self._tower_async = None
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























































    # ========== 塔台延时：全部激活策略 ==========

    # 「全部激活」面板底部动作按钮所在的带（逻辑坐标 x, y, w, h）
    TOWER_ACTION_BAND = (400, 760, 700, 100)
    TOWER_ACTION_MIN_AREA = 800


























    FAMILY_SLOT_NAMES = ['landing_permitted', 'push_back', 'takeoff', 'takeoff_by_gliding',
                         'cross_runway', 'wait', 'start_ground_support', 'start_ice',
                         'start_repair', 'ground_support_done', 'assign_route']
    FAMILY_SHADOW_EVERY = 8




    CARD_ID_X = (1355, 1512)   # 卡片正面：机型 + 机场三字码 + 国旗；避开左侧共用的任务图标列
    CARD_ID_H = 64



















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









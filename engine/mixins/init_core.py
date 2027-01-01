# -*- coding: utf-8 -*-
"""WoaBot.__init__ 的前半/后半（mixin 物理拆分，行为零变化）。

每段都是原 `__init__` 里的一段连续语句，属性赋值的先后顺序逐字照搬；
门面的 `__init__` 按 `_init_core_state → _init_tower_delay →
_init_no_takeoff_errors → _init_scan_templates` 依次调用，跑完的效果与
拆前一趟 `__init__` 相同。本文件不 import main_adb（否则成环）。
"""

from core import get_resource_path
import os
import time
class BotInitCoreMixin:
    def _init_core_state(self, log_callback=None, config_callback=None, instance_id=1):
        """_init_core_state 的属性初始化（原 __init__ 片段，顺序照搬）。"""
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
        # 顶栏地勤数：WoA 3.9.0 起右移（新主区），旧版(≤3.7.x)的区作为回退 ——
        # 两个版本几何不兼容，read 走「新→旧」阶梯。
        self.REGION_GLOBAL_STAFF = (590, 87, 66, 30)
        self.REGION_GLOBAL_STAFF_LEGACY = (565, 87, 80, 30)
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
        self.confirm_guard_ms = 250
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
        self.ROUTE_DOCK_ROI = (503, 769, 560, 112)
        self.ROUTE_DOCK_THRESHOLD = 0.85
        self.ROUTE_BACK_X = 59
        self.ROUTE_BACK_Y = 55
        self.REGION_TOP_LEFT_BACK = (20, 20, 100, 100)
        self.NON_MAIN_RECOVERY_ATTEMPTS = 50
        self.NON_MAIN_RECOVERY_INTERVAL = 10.0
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

    def _init_tower_delay(self, log_callback=None, config_callback=None, instance_id=1):
        """_init_tower_delay 的属性初始化（原 __init__ 片段，顺序照搬）。"""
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
        # 塔台四个控制器的状态检测点：WoA 3.9.0 起底部 dock 整体左移 38px。
        # 两套并存，_tower_layout 由 _is_tower_icon_visible 探测得到。
        self.TOWER_CHECK_POINTS = [(618, 809), (596, 831), (596, 809), (618, 830)]
        self.TOWER_CHECK_POINTS_LEGACY = [(656, 809), (634, 831), (634, 809), (656, 830)]
        self.TOWER_LAYOUT = 'new'
        # 塔台按钮点击坐标（打开塔台菜单）：新版左移，旧版原值
        self.TOWER_BTN_POS = (537, 820)
        self.TOWER_BTN_POS_LEGACY = (577, 822)
        # 塔台图标 ROI：新版 dock 第一格（503..572） → 旧版（549..602）
        self.TOWER_ICON_ROI_LEGACY = (549, 794, 53, 55)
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
        # 暂停起点（0 = 没在暂停）：恢复时按暂停时长顺延塔台 deadline
        self._tower_paused_at = 0.0
        # 四个延时按钮坐标（对应控制器1-4）
        self.TOWER_DELAY_BUTTONS = [(362, 376), (362, 479), (362, 583), (362, 688)]
        # 全部延时按钮
        self.TOWER_DELAY_ALL_BTN = (362, 785)
        # 记录哪些控制器是活跃的（启动时确定）
        self._tower_active_slots = [False, False, False, False]
        # 塔台是否已确认关闭（全部未开启）
        self._tower_disabled = False
        # 给界面的独立检测结论；_tower_disabled 还兼有筛选兜底语义，不能直接当状态。
        self._tower_detection_state = "unknown"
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
        # 塔台图标 ROI 区域 (x, y, w, h)：新版 dock 第一格（WoA 3.9.0 左移 38px）
        self.TOWER_ICON_ROI = (503, 794, 69, 55)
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
        # 塔台账要重读时先让画面落定的时间。用在三处同一道题：不在主界面、刚换完机场、
        # 续延一个数字都没读到。切机场刚落地那一秒画面还在 3D→2D 的过渡里，就地读会把
        # 过渡帧当塔台状态（2026-11-15 04:32 SXM→NGO 现场）。
        self.TOWER_DEFER_SEC = 8.0
        # 下一次塔台进场只为补槽位账（续延后一个数字都没读到），读到了就不许再续延
        self._tower_ledger_verify = False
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
        self._filter_pending_pos = None  # 感叹号(pending)最近一次在右栏找到的真实中心坐标
        self.FILTER_MODE_STATES = {
            'mode1': {'arrival': False, 'ground': False, 'departure': False, 'pending': True},
            'mode2': {'arrival': False, 'ground': True,  'departure': False, 'pending': True},
        }
        self.enable_no_takeoff_mode = False
        self.enable_standalone_logout = False
        self.enable_cancel_stand_filter = False
        self.enable_filter_stand_only_when_tower_open = False

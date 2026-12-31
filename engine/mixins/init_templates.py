# -*- coding: utf-8 -*-
"""WoaBot.__init__ 的前半/后半（mixin 物理拆分，行为零变化）。

每段都是原 `__init__` 里的一段连续语句，属性赋值的先后顺序逐字照搬；
门面的 `__init__` 按 `_init_core_state → _init_tower_delay →
_init_no_takeoff_errors → _init_scan_templates` 依次调用，跑完的效果与
拆前一趟 `__init__` 相同。本文件不 import main_adb（否则成环）。
"""

from adb_controller import read_image_safe
from core import SIDEBAR_CATEGORIES
from core.airport_id import AIRPORT_CHECK_SEC
from core.airport_id import AIRPORT_CODE_ROIS
from core.airport_id import REGION_AIRPORT_CODE
from core.schedule import RotationPlan
from core.textocr import TextOcr
import os
import time
class BotInitTemplatesMixin:
    def _init_no_takeoff_errors(self, log_callback=None, config_callback=None, instance_id=1):
        """_init_no_takeoff_errors 的属性初始化（原 __init__ 片段，顺序照搬）。"""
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
        # 连续多少次「处理进场」跑完却一次降落都没点到（只用于诊断行的节流计数）
        self._approach_click_miss_streak = 0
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
        # 默认改为 on（2026-12-31）：ONNX 已足够成熟，高置信直过、低置信回退模板；
        # 仍可用 WOA_COST_DECIDER=off/shadow 退回去。
        self.cost_decider_mode = (os.environ.get("WOA_COST_DECIDER") or "on").strip().lower()
        if self.cost_decider_mode not in ("off", "shadow", "on"):
            self.cost_decider_mode = "on"
        self._cost_direct = 0
        # 判定器：off=完全不碰现网；shadow=只记“本来会选谁”；on=用地勤判定结果。
        # 2026-10-24 的 150 张失败偏置金标上，高置信 ONNX 149/150、模板 9/150；
        # 低置信回退模板后 150/150。默认改为 on（2026-12-31）：ONNX 高置信直过、
        # 低置信仍落模板；可用 WOA_STAFF_DECIDER=off/shadow 退回。
        self.staff_decider_mode = (os.environ.get("WOA_STAFF_DECIDER") or "on").strip().lower()
        if self.staff_decider_mode not in ("off", "shadow", "on"):
            self.staff_decider_mode = "on"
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

    def _init_scan_templates(self, log_callback=None, config_callback=None, instance_id=1):
        """_init_scan_templates 的属性初始化（原 __init__ 片段，顺序照搬）。"""
        self.REGION_AIRPORT_CODE = REGION_AIRPORT_CODE
        # 新版 3.9.0 的码位置在前、旧版徽章兜底 —— 传整个阶梯给 read_airport
        self.AIRPORT_CODE_ROIS = AIRPORT_CODE_ROIS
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

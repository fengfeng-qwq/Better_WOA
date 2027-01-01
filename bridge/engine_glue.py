"""把 Tk 版 gui_launcher 的启动流程在桥里补齐。

原程序 start_bot() 在 bot.start() 之前做了六件事（gui_launcher.py:5468 起）：
  1. 设备非空校验
  2. save_config
  3. _connect_public_adb_targets   公网 adb 目标先连上
  4. apply_adb_path_config / _try_use_mumu_adb_for_device  显式 ADB 优先，否则用 MuMu 自带 adb
  5. set_device
  6. sync_all_configs_to_bot       31 个 setter + 6 条钳制，把配置真正灌进引擎

桥原先只做了 5 和 start，于是用户改的配置在引擎里完全不生效 —— 这是审计里最重的一条。
下面的 setter 表与钳制值逐条照抄 sync_all_configs_to_bot，不自己发明。
"""
import os

from adb_controller import AdbController, set_custom_adb_path
from core.constants import MUMU_PORTS


def clamp(v, lo, hi, default):
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return default


def apply_config_to_bot(bot, cfg):
    """对应 gui_launcher.sync_all_configs_to_bot。cfg 是配置 dict。"""
    g = cfg.get

    def b(key, default=False):
        """缺键时的默认值**必须逐条对上 Tk**（gui_launcher.py 的 config.get(k, True)）。

        这里以前一律按 False 兜底，于是 skip_unassigned / anti_stuck_enabled /
        cancel_stand_filter 三个「Tk 缺键=开」的键被启动时推成 False —— 共用的
        config.json 里没有这几个键，用户从没碰过，功能就静默没了。
        对照表钉在 bridge/test_apply.py 的 TK_TRUE_DEFAULTS，改这里先看那边。
        """
        return bool(g(key, default))

    delay_units = int(clamp(g("auto_delay_units", 3), 1, 12, 3))
    anti_stuck_threshold = int(clamp(g("anti_stuck_threshold", 6), 3, 20, 6))
    route_back = int(clamp(g("route_back_minutes", 5), 0, 120, 5))
    err_th = int(clamp(g("error_restart_threshold", 10), 2, 30, 10))
    err_win = int(clamp(g("error_restart_window_min", 5), 1, 60, 5))

    bot.set_bonus_staff_feature(b("bonus_staff"))
    bot.set_vehicle_buy_feature(b("vehicle_buy"))
    bot.set_speed_mode(b("speed_mode"))
    bot.set_skip_staff_verify(b("skip_staff"))
    bot.set_delay_bribe(b("delay_bribe"))
    bot.set_auto_delay_enabled(b("auto_delay_enabled"))
    bot.set_auto_delay_units(delay_units)
    bot.set_random_task_mode(b("random_task_order", True), log_change=False)
    bot.set_slide_duration_range(
        int(clamp(g("slide_min", 250), 1, 2000, 250)),
        int(clamp(g("slide_max", 600), 1, 3000, 600)), log_change=False)
    bot.set_thinking_time_mode(int(clamp(g("thinking_mode", 0), 0, 3, 0)), log_change=False)
    bot.set_confirm_guard_ms(int(clamp(g("confirm_guard_ms", 250), 50, 1000, 250)))
    bot.set_no_takeoff_mode(b("no_takeoff_mode"))
    bot.set_no_takeoff_switch_interval(g("no_takeoff_switch_interval", 15))
    bot.set_no_takeoff_auto_logout_interval(g("no_takeoff_auto_logout_interval", 30))
    bot.set_standalone_logout_interval(g("standalone_logout_interval", 30))
    bot.set_airport_rotation(b("airport_rotation_enabled"),
                             segments=g("airport_rotation"), log_change=False)
    bot.set_standalone_logout_enabled(b("no_takeoff_logout_enabled"))
    bot.set_cancel_stand_filter_when_tower_off(b("cancel_stand_filter", True))
    bot.set_filter_stand_only_when_tower_open(b("tower_open_stand_only"))
    bot.set_2d_mode(b("2d_mode", True))
    sel = g("category_selection") or {}
    bot.set_category_processing(b("category_processing_enabled"),
                                selection=sel if isinstance(sel, dict) else None)
    bot.set_anti_stuck_config(b("anti_stuck_enabled", True), threshold=anti_stuck_threshold,
                              log_change=False)
    bot.set_leave_auto_pause(b("leave_auto_pause"))
    bot.set_route_pause(b("route_auto_pause"))
    bot.set_skip_unassigned(b("skip_unassigned", True))
    bot.set_route_back_minutes(route_back)
    bot.set_error_restart(b("error_restart_enabled"), threshold=err_th, window_min=err_win)
    # 自动领取金币：账号级的独立开关，不进机场档（OVERRIDE_KEYS 没这个键），
    # 默认必须关，所以缺键走 b() 的 False 兜底。
    bot.set_gold_shop_enabled(b("gold_shop_enabled"))
    bot.set_control_method(g("control_method", "adb"))
    bot.set_screenshot_method(g("screenshot_method", "nemu_ipc"))
    bot.set_mumu_path(g("mumu_path", ""))
    bot.set_active_branch(g("active_branch", "full"), log_change=False)
    # modules 不再重放：三项模块开关（lifecycle / scanner / idle_recovery）恒为引擎默认的
    # True，界面上也没有对应控件了。留着这条重放就等于留一条"手改 config.json 就能让
    # 引擎整轮空转且一行日志不打"的门（docs/FUNCTIONAL_DIFF.md 记过那个现场）。
    cj = int(clamp(g("click_jitter", 6), 1, 30, 6))
    sj = int(clamp(g("swipe_jitter", 8), 1, 40, 8))
    bot.set_click_jitter(cj, sj)
    # 只读观察在 AdbController 构造时读取环境变量，必须随本次启动重放。
    # 缺键时保留手动 WOA_DRY_RUN，不破坏既有调试入口。
    if "developer_dry_run_enabled" in cfg:
        if b("developer_dry_run_enabled"):
            os.environ["WOA_DRY_RUN"] = "1"
        else:
            os.environ.pop("WOA_DRY_RUN", None)
    return {"delay_units": delay_units, "anti_stuck_threshold": anti_stuck_threshold,
            "route_back_minutes": route_back,
            "error_restart": [err_th, err_win]}


# ─── 运行中改配置 ──────────────────────────────────────
# 审计依据（逐个看过 main_adb.py 里 WoaBot 的实现；`class WoaBot:` 没有基类，
# 生效的就是这一份。仓库里那份 bot/config.py 的 ConfigMixin 死拷贝已于 2026-11-01 删除）：
#   - 31 个 setter 全部不持锁、不起线程、不 join 线程；
#   - 值相同的都 early-return，重复调用安全；
#   - 碰 self.adb 的一律写成 `if self.adb:`，没连上时是 no-op，不会炸；
#   - 排程类（auto_delay / no_takeoff / category_processing）会重置 deadline 或
#     _next_*_time，本来就是照"运行时可调用"写的。
# 所以大部分键可以直接打到活对象上。少数不行，理由各不相同，见 NEEDS_RESTART。

#: 运行中改了不生效、必须重启引擎的键，值 = 为什么（各键理由见对应注释）
NEEDS_RESTART = {
    # 只读观察在 AdbController.__init__ 冻结，运行中的 click/run_cmd 读实例属性。
    "developer_dry_run_enabled": "只读观察在 controller 构造时读取，需重启引擎后生效",
    # AdbController.__init__ 把全局值抄进实例（adb_controller.py:226
    # `self.adb_path = CURRENT_ADB_PATH or "adb"`），而真正跑循环的四处调用
    # （:529/:940/:1315/:1611）用的都是这个**冻结的实例属性**；
    # set_custom_adb_path 只动全局，活对象看不见。只有下次 scan 才生效。
    "adb_path": "活 controller 在构造时冻结了 adb_path，运行中的截图/指令仍走旧二进制",
    # start 时 connect_public_targets 一次性把目标 adb connect 上，运行中没有重连入口
    "public_adb_targets": "start 时一次性 connect，运行中不重连",
    # nemu_ipc.py:393 把 DLL 缓存在 self._lib，而路径解析 find_folder_and_id 只在
    # `if self._lib is None` 分支里调用 —— 已经加载过就永不换路径。
    # set_mumu_path 本身能透到 self.adb（main_adb.py:1810），但透过去也没用。
    "mumu_path": "nemu 的 DLL 已缓存在 _nemu_ipc._lib，路径解析只在 _lib is None 时做",
    # 不放 last_manual_adb_target：它是真键（gui_launcher.py:4603/4608 存手动 IP 历史），
    # 但只有 Tk 的输入框读它，引擎从不读。归 unknown_key 才对 —— 前端会说
    # "引擎不读这些，只写进配置"；说成 needs_restart 等于许诺"重启就生效"，那是假的。
}


def _ci(c, key, lo, hi, dflt):
    """钳制取值，与 apply_config_to_bot 用的是同一条 clamp 规则。"""
    return int(clamp(c.get(key, dflt), lo, hi, dflt))


# 成对的键（slide_min/max、click/swipe jitter、error_restart 三件套）单独改一个时，
# 另一端从**合并后的配置**里取，所以每个 lambda 拿的是整份 cfg 而不是单个值。
RUNTIME_KEYS = {
    "bonus_staff": lambda b, c: b.set_bonus_staff_feature(bool(c.get("bonus_staff"))),
    "vehicle_buy": lambda b, c: b.set_vehicle_buy_feature(bool(c.get("vehicle_buy"))),
    "speed_mode": lambda b, c: b.set_speed_mode(bool(c.get("speed_mode"))),
    "skip_staff": lambda b, c: b.set_skip_staff_verify(bool(c.get("skip_staff"))),
    "delay_bribe": lambda b, c: b.set_delay_bribe(bool(c.get("delay_bribe"))),
    "random_task_order": lambda b, c: b.set_random_task_mode(
        bool(c.get("random_task_order", True)), log_change=False),
    "auto_delay_enabled": lambda b, c: b.set_auto_delay_enabled(
        bool(c.get("auto_delay_enabled"))),
    "auto_delay_units": lambda b, c: b.set_auto_delay_units(_ci(c, "auto_delay_units", 1, 12, 3)),
    "slide_min": lambda b, c: b.set_slide_duration_range(
        _ci(c, "slide_min", 1, 2000, 250), _ci(c, "slide_max", 1, 3000, 600),
        log_change=False),
    "slide_max": lambda b, c: b.set_slide_duration_range(
        _ci(c, "slide_min", 1, 2000, 250), _ci(c, "slide_max", 1, 3000, 600),
        log_change=False),
    "thinking_mode": lambda b, c: b.set_thinking_time_mode(
        _ci(c, "thinking_mode", 0, 3, 0), log_change=False),
    "confirm_guard_ms": lambda b, c: b.set_confirm_guard_ms(
        _ci(c, "confirm_guard_ms", 50, 1000, 250)),
    "click_jitter": lambda b, c: b.set_click_jitter(
        _ci(c, "click_jitter", 1, 30, 6), _ci(c, "swipe_jitter", 1, 40, 8)),
    "swipe_jitter": lambda b, c: b.set_click_jitter(
        _ci(c, "click_jitter", 1, 30, 6), _ci(c, "swipe_jitter", 1, 40, 8)),
    "no_takeoff_mode": lambda b, c: b.set_no_takeoff_mode(bool(c.get("no_takeoff_mode"))),
    "gold_shop_enabled": lambda b, c: b.set_gold_shop_enabled(bool(c.get("gold_shop_enabled"))),
    "no_takeoff_switch_interval": lambda b, c: b.set_no_takeoff_switch_interval(
        c.get("no_takeoff_switch_interval", 15)),
    "no_takeoff_auto_logout_interval": lambda b, c: b.set_no_takeoff_auto_logout_interval(
        c.get("no_takeoff_auto_logout_interval", 30)),
    "standalone_logout_interval": lambda b, c: b.set_standalone_logout_interval(
        c.get("standalone_logout_interval", 30)),
    # 轮转的两个键是一对：改表要连着开关一起看，所以两边都整份重建计划。
    # 分类是实测出来的 applied（不是"大概需要重启"）：set_airport_rotation 换的是
    # bot 上的一个普通属性，主循环下一圈就读到新计划，没有线程/句柄要重建。
    # 反证在 bridge/test_airport_switch.py 第 5 段：把两键塞进 apply_one，
    # 它们必须真的改变活对象的 plan，而不是只写进 config.json。
    "airport_rotation_enabled": lambda b, c: b.set_airport_rotation(
        bool(c.get("airport_rotation_enabled")),
        segments=c.get("airport_rotation")),
    "airport_rotation": lambda b, c: b.set_airport_rotation(
        bool(c.get("airport_rotation_enabled")),
        segments=c.get("airport_rotation")),
    "no_takeoff_logout_enabled": lambda b, c: b.set_standalone_logout_enabled(
        bool(c.get("no_takeoff_logout_enabled"))),
    # 不放 no_takeoff_logout_min/max：原程序把它们当遗留键 pop 掉
    # （gui_launcher.py:5187-5188），设置页里也没有它们
    "cancel_stand_filter": lambda b, c: b.set_cancel_stand_filter_when_tower_off(
        # 兜底值必须和 apply_config_to_bot 里那句 `b(k, True)` 一模一样：Tk 把这三个
        # 键当"缺键=开"处理（见该函数注释与 test_apply.py 的 TK_TRUE_DEFAULTS），
        # 而 config.json 是三方共用的、用户从没写过它们。热更这条路上漏了兜底，
        # 症状是"某次改配置把用户从没关过的功能静默关了"。
        bool(c.get("cancel_stand_filter", True))),
    "tower_open_stand_only": lambda b, c: b.set_filter_stand_only_when_tower_open(
        bool(c.get("tower_open_stand_only"))),
    "2d_mode": lambda b, c: b.set_2d_mode(bool(c.get("2d_mode", True))),
    "category_processing_enabled": lambda b, c: b.set_category_processing(
        bool(c.get("category_processing_enabled")),
        selection=c.get("category_selection") if isinstance(c.get("category_selection"), dict) else None),
    "category_selection": lambda b, c: b.set_category_processing(
        bool(c.get("category_processing_enabled")),
        selection=c.get("category_selection") if isinstance(c.get("category_selection"), dict) else None),
    "anti_stuck_enabled": lambda b, c: b.set_anti_stuck_config(
        bool(c.get("anti_stuck_enabled", True)),
        threshold=_ci(c, "anti_stuck_threshold", 3, 20, 6), log_change=False),
    "anti_stuck_threshold": lambda b, c: b.set_anti_stuck_config(
        bool(c.get("anti_stuck_enabled", True)),
        threshold=_ci(c, "anti_stuck_threshold", 3, 20, 6), log_change=False),
    "leave_auto_pause": lambda b, c: b.set_leave_auto_pause(bool(c.get("leave_auto_pause"))),
    "route_auto_pause": lambda b, c: b.set_route_pause(bool(c.get("route_auto_pause"))),
    "skip_unassigned": lambda b, c: b.set_skip_unassigned(
        bool(c.get("skip_unassigned", True))),
    "route_back_minutes": lambda b, c: b.set_route_back_minutes(
        _ci(c, "route_back_minutes", 0, 120, 5)),
    "error_restart_enabled": lambda b, c: b.set_error_restart(
        bool(c.get("error_restart_enabled")),
        threshold=_ci(c, "error_restart_threshold", 2, 30, 10),
        window_min=_ci(c, "error_restart_window_min", 1, 60, 5)),
    "error_restart_threshold": lambda b, c: b.set_error_restart(
        bool(c.get("error_restart_enabled")),
        threshold=_ci(c, "error_restart_threshold", 2, 30, 10),
        window_min=_ci(c, "error_restart_window_min", 1, 60, 5)),
    "error_restart_window_min": lambda b, c: b.set_error_restart(
        bool(c.get("error_restart_enabled")),
        threshold=_ci(c, "error_restart_threshold", 2, 30, 10),
        window_min=_ci(c, "error_restart_window_min", 1, 60, 5)),
    "control_method": lambda b, c: b.set_control_method(c.get("control_method", "adb")),
    "screenshot_method": lambda b, c: b.set_screenshot_method(
        c.get("screenshot_method", "nemu_ipc")),
    "active_branch": lambda b, c: b.set_active_branch(
        c.get("active_branch", "full"), log_change=False),
}


def apply_one(bot, key, cfg):
    """把一个键打到活的 bot 上。返回 applied / needs_restart / unknown_key。

    unknown_key 不是错误：手机通知、外观、金币提醒这些键引擎压根不读（推送是 GUI 侧
    自己发的），所以运行中没有"应用"这回事 —— 前端要照实说"只写进配置"，
    不能假装生效。
    """
    if key in NEEDS_RESTART:
        return "needs_restart"
    fn = RUNTIME_KEYS.get(key)
    if fn is None:
        return "unknown_key"
    try:
        fn(bot, cfg)
    except Exception as e:
        return "error:%s:%s" % (type(e).__name__, str(e)[:160])
    return "applied"


def parse_public_targets(raw):
    """对应 gui_launcher._parse_public_adb_targets 的分隔规则。"""
    items = []
    for line in str(raw or "").replace(";", "\n").replace("，", "\n").splitlines():
        t = line.strip()
        if not t:
            continue
        if t.lower().startswith("adb://"):
            t = t[6:]
        if ":" not in t or t in items:
            continue
        items.append(t)
    return items


def connect_public_targets(targets):
    connected, failed = [], []
    if not targets:
        return connected, failed
    import adbutils
    client = adbutils.AdbClient(host="127.0.0.1", port=5037)
    for t in targets:
        try:
            client.connect(t, timeout=5)
            connected.append(t)
        except Exception as e:
            failed.append((t, "%s: %s" % (type(e).__name__, e)))
    return connected, failed


def apply_adb_path_config(cfg):
    """应用显式 ADB 路径；无效或留空时清掉旧选择，交给后续自动发现。"""
    custom = str(cfg.get("adb_path") or "").strip()
    if custom and os.path.isfile(custom):
        set_custom_adb_path(custom)
        return custom
    if custom:
        print(">>> [系统] 配置的 ADB 路径无效，已回退到自动发现")
    set_custom_adb_path("")
    return None


def try_mumu_adb(serial, cfg):
    """对应 gui_launcher._try_use_mumu_adb_for_device。

    显式配置的 adb_path 优先；只有没配时才按 MuMu 端口换模拟器自带 adb，
    否则会出现"能截图但点不动"。
    """
    if apply_adb_path_config(cfg):
        return None
    if "127.0.0.1:" not in str(serial):
        return None
    try:
        port = int(str(serial).split(":")[-1])
    except (ValueError, IndexError):
        return None
    if port not in MUMU_PORTS:
        return None
    mumu = AdbController._find_mumu_adb()
    if mumu and os.path.isfile(mumu):
        set_custom_adb_path(mumu)
        return mumu
    return None


def scan_devices(cfg):
    """对应 _scan_devices_with_public_targets：先连公网目标，再扫本地。"""
    apply_adb_path_config(cfg)
    connected, failed = connect_public_targets(
        parse_public_targets(cfg.get("public_adb_targets")))
    devs = []
    try:
        devs = AdbController.scan_devices(debug=False)
    except Exception as e:
        failed.append(("scan", "%s: %s" % (type(e).__name__, e)))
    return {"devices": devs, "public_connected": connected, "public_failed": failed}

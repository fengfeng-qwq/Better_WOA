"""config.apply 的分类与映射测试（不需要设备、不需要 Flutter，也不 import numpy）。

要钉住的四件事：
 1) 每个 RUNTIME_KEYS 里引用的 setter **真的存在于 WoaBot 上** —— 名字打错就是
    运行时 AttributeError，症状恰好是"改了没反应"，绝不能靠手点发现；
 2) 分类正确：塔台/延迟/手感这类必须归 applied，adb_path 这类归 needs_restart，
    引擎压根不读的归 unknown_key；
 3) 成对的键（slide_min/max）单独改一个时，另一端从**合并后的配置**取；
 4) 设置页里"会改变引擎行为"的键不允许漏出 RUNTIME_KEYS —— 漏了就又是"关不掉"。

用静态解析而不是 import main_adb：后者会连带导入 numpy/cv2，冷启动要 32 秒，
而这里只关心类里定义了哪些方法。
"""
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
# engine_glue 顶部就 import adb_controller，那个模块在 engine/ 下 —— 平时是桥
# 负责把 engine 加进 sys.path，单独跑这个测试得自己加
sys.path.insert(0, os.path.join(ROOT, "engine"))
import engine_source as ES  # noqa: E402  源码闸的引擎代码读取器
sys.path.insert(0, HERE)
import engine_glue as glue  # noqa: E402

MAIN_ADB = os.path.join(ROOT, "engine", "main_adb.py")
DESIGN = os.path.join(ROOT, "app", "lib", "design.dart")

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def woa_bot_methods():
    """WoaBot 及其全部 mixin 的方法名并集。

    2026-11-14 起 WoaBot 的方法按 mixin 散在 engine/mixins/ 里，只 grep main_adb.py
    会读不到 = 少一批 setter，那条"RUNTIME_KEYS 每个键都有对应方法"的闸会假绿。
    """
    return ES.woa_bot_method_names()


def setter_names():
    """RUNTIME_KEYS 那些 lambda 里实际调用的方法名。"""
    src = io.open(os.path.join(HERE, "engine_glue.py"), encoding="utf-8").read()
    start = src.index("RUNTIME_KEYS = {")
    end = src.index("def apply_one(")
    return set(re.findall(r"\bb\.(\w+)\(", src[start:end]))


class FakeBot:
    """记录调用；没定义的属性一律 AttributeError，模拟真对象。"""

    def __init__(self, names):
        self.calls = []
        self._names = set(names)

    def __getattr__(self, name):
        if name.startswith("_") or name not in self._names:
            raise AttributeError(name)

        def call(*a, **k):
            self.calls.append((name, a, k))
            return None
        return call


def page_keys():
    """设置页 design.dart 里出现过的 config 键（含 rangepair 的右端）。"""
    src = io.open(DESIGN, encoding="utf-8").read()
    return set(re.findall(r"CfgField\('([a-z0-9_]+)'", src)) \
        | set(re.findall(r"maxKey:\s*'([a-z0-9_]+)'", src))


def main():
    methods = woa_bot_methods()
    used = setter_names()
    print("=== 1) RUNTIME_KEYS 引用的 setter 必须真实存在 ===")
    missing = sorted(used - methods)
    check(not missing, "全部 %d 个 setter 都在 WoaBot 上（缺: %s）" % (len(used), missing or "无"))

    print("=== 2) 分类 ===")
    for k in ["auto_delay_enabled", "auto_delay_units", "slide_min", "thinking_mode",
              "anti_stuck_threshold", "no_takeoff_mode", "category_selection",
              "error_restart_threshold", "click_jitter", "route_back_minutes"]:
        check(k in glue.RUNTIME_KEYS, "%s 必须可运行时应用" % k)
    for k in ["adb_path", "public_adb_targets", "mumu_path"]:
        check(k in glue.NEEDS_RESTART, "%s 归 needs_restart" % k)
        check(k not in glue.RUNTIME_KEYS, "%s 不能同时在两张表里" % k)
    for k in ["mobile_notify_webhook", "ui_seed", "theme_mode", "gold_remind_enabled"]:
        check(k not in glue.RUNTIME_KEYS and k not in glue.NEEDS_RESTART,
              "%s 引擎不读 → 应落 unknown_key" % k)
    # 钉住这条纠正：last_manual_adb_target 是真键（gui_launcher.py:4603/4608）但只有
    # Tk 的输入框读它。曾把它放进 NEEDS_RESTART，那等于对许诺"重启就生效"——假的。
    check(glue.apply_one(FakeBot(methods), "last_manual_adb_target", {}) == "unknown_key",
          "last_manual_adb_target 是 GUI 侧记忆键 → unknown_key，不许谎称重启生效")

    print("=== 3) 调用与合并配置 ===")
    bot = FakeBot(methods)
    r = glue.apply_one(bot, "auto_delay_enabled", {"auto_delay_enabled": False})
    check(r == "applied", "关塔台自动续延返回 applied（实得 %s）" % r)
    check(bot.calls and bot.calls[0][0] == "set_auto_delay_enabled"
          and bot.calls[0][1] == (False,), "真的调到了 set_auto_delay_enabled(False)")

    bot2 = FakeBot(methods)
    glue.apply_one(bot2, "slide_min", {"slide_min": 246, "slide_max": 600})
    a = bot2.calls[0]
    check(a[0] == "set_slide_duration_range" and a[1] == (246, 600),
          "只改 slide_min 时另一端从合并配置取到 600（实得 %r）" % (a[1],))

    check(glue.apply_one(FakeBot(methods), "adb_path", {"adb_path": "x"}) == "needs_restart",
          "adb_path 返回 needs_restart")
    check(glue.apply_one(FakeBot(methods), "theme_mode", {"theme_mode": "dark"}) == "unknown_key",
          "theme_mode 返回 unknown_key")

    print("=== 4) 钳制与 apply_config_to_bot 一致 ===")
    bot3 = FakeBot(methods)
    glue.apply_one(bot3, "auto_delay_units", {"auto_delay_units": 99})
    check(bot3.calls[0][1] == (12,), "档位 99 钳到 12（实得 %r）" % (bot3.calls[0][1],))

    print("=== 4b) modules 已退役：桥不再把它推给引擎 ===")
    # 三项模块开关恒为引擎默认的 True（界面已删「模块」分组）。留着任何一条通道
    # 都等于留"手改 config.json 就能让引擎整轮空转且零日志"的门
    # （docs/FUNCTIONAL_DIFF.md 记过那个现场）。所以两条都要钉：
    # 热更这条不许有它，启动重放那条也不许碰 set_module_flags。
    check("modules" not in glue.RUNTIME_KEYS, "modules 不在 RUNTIME_KEYS 里")
    check("modules" not in glue.NEEDS_RESTART, "modules 也不许赖在 NEEDS_RESTART 里")
    check(glue.apply_one(FakeBot(methods), "modules", {"modules": {"scanner": False}})
          == "unknown_key", "运行中改 modules → unknown_key（引擎不读）")
    bot4 = FakeBot(methods)
    glue.apply_config_to_bot(bot4, {"modules": {"scanner": False, "lifecycle": False}})
    check(not [c for c in bot4.calls if c[0] == "set_module_flags"],
          "启动重放不许再调 set_module_flags（实得 %r）"
          % [c[0] for c in bot4.calls if c[0] == "set_module_flags"])
    # 反向门：这道闸不能是"表里恰好没有"的空转 —— 换成一个真在表里的键必须报出来
    check("category_selection" in glue.RUNTIME_KEYS,
          "反向门：同类子映射 category_selection 仍在热更路径上（闸没被整张表搬空）")

    print("=== 5) 设置页里改变引擎行为的键不许漏 ===")
    # 这些键一旦漏出 RUNTIME_KEYS / NEEDS_RESTART，就是"改了没反应"的回归
    behavioral = [k for k in page_keys() if k in {
        "bonus_staff", "vehicle_buy", "speed_mode", "skip_staff", "delay_bribe",
        "random_task_order", "skip_unassigned", "route_auto_pause", "route_back_minutes",
        "auto_delay_enabled", "auto_delay_units", "category_processing_enabled",
        "2d_mode", "tower_open_stand_only", "cancel_stand_filter", "category_selection",
        "slide_min", "slide_max", "click_jitter", "swipe_jitter", "thinking_mode",
        "no_takeoff_mode", "no_takeoff_switch_interval", "no_takeoff_auto_logout_interval",
        "standalone_logout_interval", "no_takeoff_logout_enabled",
        "anti_stuck_enabled", "anti_stuck_threshold", "leave_auto_pause",
        "error_restart_enabled", "error_restart_threshold", "error_restart_window_min",
        "control_method", "screenshot_method"}]
    uncovered = sorted(k for k in behavioral
                       if k not in glue.RUNTIME_KEYS and k not in glue.NEEDS_RESTART)
    check(not uncovered, "%d 个行为类键全部有归属（漏: %s）" % (len(behavioral), uncovered or "无"))
    # 门槛从 35 降到 34：modules 已随配置页分组一起退役（界面上不再有那个 CfgField，
    # page_keys() 扫不到它），不是弱化闸门 —— 它已经不在设置页里了，闸对它本来也无从检查。
    check(len(behavioral) >= 34, "行为类键数量合理（实得 %d）" % len(behavioral))

    print("=== 6) 缺键时的默认值必须对上 Tk ===")
    # Tk 那边这些键是 config.get(k, True)（gui_launcher.py:954 等三处）。
    # 桥以前一律按 False 兜底，config.json 又是三方共用、用户从没写过这几个键，
    # 于是"跳过未分配航班"这类功能在启动那一刻被静默关掉 —— 症状是"我明明做过
    # 这个功能，怎么又不生效了"。
    TK_TRUE_DEFAULTS = {"skip_unassigned", "anti_stuck_enabled",
                        "cancel_stand_filter", "2d_mode", "random_task_order"}
    dsrc = io.open(DESIGN, encoding="utf-8").read()
    block = dsrc[dsrc.index("const configDefaults"):]
    block = block[:block.index("\n};")]
    dart_defaults = dict(re.findall(r"'([a-z0-9_]+)':\s*(true|false)", block))
    for k in sorted(TK_TRUE_DEFAULTS):
        check(dart_defaults.get(k) == "true",
              "design.dart 里 %s 的默认值要是 true（实得 %r）" % (k, dart_defaults.get(k)))
        check('b("%s", True)' % k in io.open(
            os.path.join(HERE, "engine_glue.py"), encoding="utf-8").read(),
            "engine_glue 里 %s 要显式带 True 兜底" % k)
    # 真跑一遍空配置：不看正则，看实际推给引擎的是什么
    bot4 = FakeBot(methods)
    glue.apply_config_to_bot(bot4, {})
    got = {}
    for name, a, k in bot4.calls:
        got[name] = a
    for fn, key in (("set_skip_unassigned", "skip_unassigned"),
                    ("set_cancel_stand_filter_when_tower_off", "cancel_stand_filter"),
                    ("set_2d_mode", "2d_mode")):
        check(got.get(fn, (None,))[0] is True,
              "空配置下 %s 应收到 True（实得 %r）" % (fn, got.get(fn)))
    an = got.get("set_anti_stuck_config")
    check(an and an[0] is True, "空配置下防卡死应默认开（实得 %r）" % (an,))
    rn = got.get("set_random_task_mode")
    check(rn and rn[0] is True, "空配置下随机任务应默认开（实得 %r）" % (rn,))
    # 反向：显式写了 false 就必须是 false，别把兜底做成硬编码
    bot5 = FakeBot(methods)
    glue.apply_config_to_bot(bot5, {"skip_unassigned": False})
    sk = [a for n, a, k in bot5.calls if n == "set_skip_unassigned"]
    check(sk and sk[0][0] is False, "显式 false 要压过兜底（实得 %r）" % (sk,))

    print("\n%s" % ("全部通过" if not fails
                    else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())

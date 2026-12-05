# -*- coding: utf-8 -*-
"""只读观察模式 WOA_DRY_RUN（不碰设备）：抑制一切改动设备/游戏的动作，放行只读。

动机：想开第二个窗口连**同一台**模拟器做观察/对账，但绝不能干扰正在跑的实例。
只挡"点击"不够 —— 防卡死的 `am force-stop`/`monkey` 会重启游戏，那才是真正会砸掉
另一个实例会话的动作。所以 click/swipe 顶部直接空转，run_cmd 用破坏性动词黑名单挡，
只读命令（screencap/dumpsys）放行。

每条都配反向断言（非 dry-run 时同样的调用必须放行），否则测试可能在空转。

跑法：python bridge/test_dry_run.py（非零退出码 = 用例失败）
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
os.environ["WOA_DATA_DIR"] = ""
os.environ["WOA_DRY_RUN"] = "1"
import adb_controller  # noqa: E402
from adb_controller import AdbController  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def make():
    c = AdbController(target_device="127.0.0.1:16384", control_method="adb",
                      screenshot_method="adb", instance_id=0)
    # 只留"是否走到真正发命令的那一步"作信号，其余前置全 stub 掉，不碰设备
    c.invalidate_screenshot_cache = lambda: None
    c._do_think = lambda: None
    c._apply_coordinate_jitter = lambda x, y, j: (x, y)
    c._logical_to_device_point = lambda x, y: (x, y)
    c._write_shell_cmd = lambda s: True
    return c


print("=== 1) dry_run 开关从环境变量读到")
c = make()
check(c.dry_run is True, "WOA_DRY_RUN=1 应让 dry_run=True（实得 %r）" % c.dry_run)

print("=== 2) click：dry-run 抑制，非 dry-run 放行（反向）")
calls = []
c._adb_click_fallback = lambda x, y: calls.append((x, y))
c.click(100, 200)
check(calls == [], "dry-run 下 click 不该走到 adb 兜底（实到 %r）" % calls)
c.dry_run = False
c.click(100, 200)
check(calls == [(100, 200)], "关掉 dry-run 后同样的 click 必须放行（实到 %r）" % calls)

print("=== 3) swipe：dry-run 抑制，非 dry-run 放行（反向）")
ran3 = []
adb_controller.safe_subprocess_run = lambda cmd, **k: ran3.append(" ".join(map(str, cmd)))
c3 = make()
# swipe 的 adb 路径走持久 shell（_write_shell_cmd），把它也接进同一个探针
c3._write_shell_cmd = lambda s: (ran3.append(s), True)[1]
c3.dry_run = True
c3.swipe(10, 20, 30, 40)
check(ran3 == [], "dry-run 下 swipe 不该发出命令（实到 %r）" % ran3)
c3.dry_run = False
c3.swipe(10, 20, 30, 40)
check(len(ran3) == 1 and "input" in ran3[0], "关掉后 swipe 必须发 input（实到 %r）" % ran3)

print("=== 4) run_cmd 黑名单：破坏性挡、只读放行（反向）")
c.dry_run = True
ran = []
adb_controller.safe_subprocess_run = lambda cmd, **k: ran.append(" ".join(map(str, cmd)))
check(c.run_cmd(["shell", "am", "force-stop", "com.haugland.woa"]) is None
      and ran == [], "force-stop 必须被挡（游戏重启是最大风险）")
check(c.run_cmd(["shell", "monkey", "-p", "com.haugland.woa", "1"]) is None
      and ran == [], "monkey 启动必须被挡")
check(c.run_cmd(["shell", "input", "tap", "5", "5"]) is None
      and ran == [], "直连 input tap 必须被挡（绕过 click 的那条）")
c.run_cmd(["exec-out", "screencap", "-p"])
check(len(ran) == 1 and "screencap" in ran[0], "只读 screencap 必须放行（实到 %r）" % ran)
c.run_cmd(["shell", "dumpsys", "window"])
check(len(ran) == 2, "只读 dumpsys 必须放行")
ran.clear()
c.dry_run = False
c.run_cmd(["shell", "am", "force-stop", "com.haugland.woa"])
check(len(ran) == 1, "关掉 dry-run 后 force-stop 应放行（证明黑名单确实在起作用）")

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

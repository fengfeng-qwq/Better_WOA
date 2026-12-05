"""通宵挂 WOA Flutter 前端的实机测试，并在早上给出可回看的记录。

为什么需要它：白天的实测都是"点一下、看 20 秒、关掉"。塔台续延 30 分钟一次、
异常恢复、内存增长、Dart 会不会又关 stdin —— 这些只有跑一整晚才看得见。

它做四件事：
 1) 带 WOA_LOG_FILE 启动前端（引擎日志同时落盘），等预热完，真点击「启动」；
 2) 用 SetThreadExecutionState 顶住系统休眠（不顶显示器，让屏幕正常熄）；
 3) 每 60 秒记一次心跳：前端/桥在不在、日志行数、stats.csv、最后一条引擎日志；
 4) 到点（默认 8 小时）真点击「停止」和关闭，并核对有没有残留进程。

前端或桥中途死了就记一笔并重启（最多 5 次）—— 死本身就是要抓的东西，
但别让它一死就把剩下 7 小时的样本全丢掉。

用法： python tools/overnight_ui_test.py [--hours 8]
"""
from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
EXE = ROOT / "app/build/windows/x64/runner/Release/woa_better.exe"
PY = ROOT / ".venv/Scripts/python.exe"
DEVICE = "127.0.0.1:7555"
OUT = Path(os.environ.get("WOA_TMP_DIR", str(ROOT.parent / "tmp"))) / "overnight"
STATS = ROOT / "engine/woa_stats.csv"
DIARY = Path(os.environ.get("APPDATA", "")) / "Better_WOA/engine_exit.log"

# 分数坐标来自 app/test/geom_probe_test.dart（窗口 1180x780 逻辑 / DPR 1.25）
FRAC = {"start": (0.1237, 0.2974), "stop": (0.2103, 0.2974),
        "close": (0.9712, 0.0269)}

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001

log_lines = []
ALARMS: list[str] = []

# 抬窗逻辑和真点击验收器共用同一份实现，不复制一遍（复制过的那份会各自漂移）。
sys.path.insert(0, str(TOOLS))
from verify_config_apply import raise_own  # noqa: E402


def say(msg: str) -> None:
    line = "%s %s" % (dt.datetime.now().strftime("%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    log_lines.append(line)
    try:
        with open(OUT / "overnight.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def sh(args, timeout=60):
    try:
        p = subprocess.run(args, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
        return ((p.stdout or "") + (p.stderr or "")).strip()
    except Exception as e:
        return "ERR %r" % (e,)


def pids_of(name_like: str) -> list[int]:
    """按命令行找 python 桥的 pid。刻意不靠父子关系：跳板那一层随时可能先退。"""
    ps = r"""
Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'python' } |
  ForEach-Object { if ($_.CommandLine -match 'bridge') { $_.ProcessId } }
"""
    f = OUT / "_q.ps1"
    f.write_text(ps, encoding="ascii")
    out = sh(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
              "-File", str(f)])
    return [int(x) for x in out.split() if x.isdigit()]


def alive(pid: int) -> bool:
    f = OUT / "_a.ps1"
    f.write_text("param([int]$Id)"
                 "if(Get-Process -Id $Id -ErrorAction SilentlyContinue){'yes'}else{'no'}",
                 encoding="ascii")
    return sh(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
               "-File", str(f), "-Id", str(pid)]) == "yes"


def click(pid: int, key: str, tries: int = 3) -> str:
    """真点击，带"先把窗口置前"的重试。

    上一版收尾时 `close` 被守卫 ABORT 了却只记一行就继续，结果前端不是干净退出：
    bot 没走 stop()，而 `_save_stats_to_csv` 只在停止时落盘（main_adb.py:2259），
    于是 stats.csv 一夜没动 —— 看起来像"没产出"，其实是"收尾没点到"。
    现在：置前 → 点 → 不行再来；三次都不行就返回以 ALARM 开头的串，调用方必须声张。
    只抬普通 Z 序，**绝不 HWND_TOPMOST**（用户在同一个桌面上玩游戏）。
    """
    fx, fy = FRAC[key]
    args = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(TOOLS / "safe_click.ps1"), "-Pid_", str(pid),
            "-Fx", str(fx), "-Fy", str(fy), "-Label", key]
    last = ""
    for i in range(tries):
        last = sh(args)
        if last.startswith("CLICKED"):
            return last if i == 0 else "%s (第%d次，置前后成功)" % (last, i + 1)
        try:
            raise_own(pid)
        except Exception as e:
            last += "  !!抬窗失败 %r" % (e,)
        time.sleep(0.7)
    return "ALARM %s: 重试 %d 次仍点不到 -> %s" % (key, tries, last)


def alarm(text: str) -> None:
    """收尾点击失败不能只记一行就算完 —— 那正是上一轮把 stats.csv 拖没的形式。

    写一个独立的 alarm.txt 并让进程退出码非 0，这样"跑完了"和"跑完但收尾没落地"
    在外部看是两件事。
    """
    say("!! ALARM " + text)
    try:
        with open(OUT / "alarm.txt", "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (dt.datetime.now().strftime("%m-%d %H:%M:%S"), text))
    except Exception:
        pass
    globals()["ALARMS"].append(text)


def launch():
    """带 WOA_LOG_FILE 起前端：引擎日志由桥的 sink 同时写一份到盘。"""
    env = dict(os.environ, WOA_LOG_FILE=str(OUT / "engine_run.log"),
               PYTHONIOENCODING="utf-8")
    p = subprocess.Popen([str(EXE), "--device=" + DEVICE], env=env)
    return p


def tail_engine_log(n: int = 1) -> str:
    f = OUT / "engine_run.log"
    if not f.exists():
        return "<还没有引擎日志>"
    try:
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception as e:
        return "<读日志失败 %r>" % (e,)
    return " | ".join(lines[-n:])


def log_line_count() -> int:
    f = OUT / "engine_run.log"
    try:
        return sum(1 for _ in open(f, encoding="utf-8", errors="replace"))
    except Exception:
        return 0


def diary_since(mark: int) -> str:
    """桥的临终记录：它自己退出时会往这里写原因，是区分"引擎死了"与"UI 卡了"的关键。"""
    if not DIARY.exists():
        return ""
    try:
        data = DIARY.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return ""
    new = data[mark:]
    return "\n".join(new)


def diary_len() -> int:
    try:
        return len(DIARY.read_text(encoding="utf-8", errors="replace").splitlines())
    except Exception:
        return 0


def stats_snapshot() -> str:
    if not STATS.exists():
        return "stats.csv 不存在"
    try:
        txt = STATS.read_text(encoding="utf-8-sig", errors="replace").strip()
        age = int(time.time() - STATS.stat().st_mtime)
    except Exception as e:
        return "读 stats 失败 %r" % (e,)
    return "stats(%ds前) %s" % (age, txt.replace("\n", " / "))


def keep_awake(on: bool) -> None:
    try:
        k = ctypes.windll.kernel32
        k.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))
    except Exception as e:
        say("顶休眠失败（不影响测试本身）：%r" % (e,))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=8.0)
    ap.add_argument("--boot-wait", type=int, default=50,
                    help="等预热 + 扫描 + 自动连设备（冷启动 import 要 30 秒+）")
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "overnight.log").write_text("", encoding="utf-8")
    say("=== 通宵实测开始，计划跑 %.1f 小时 ===" % args.hours)

    keep_awake(True)
    restarts = 0
    app = None
    pid = 0
    dmark = diary_len()

    def start_app(why: str) -> None:
        nonlocal app, pid, dmark
        if why:
            say("!! %s —— 重新起前端（第 %d 次重启）" % (why, restarts))
        app = launch()
        pid = app.pid
        say("前端已启动 pid=%d，等 %ds 预热+扫描+连设备" % (pid, args.boot_wait))
        time.sleep(args.boot_wait)
        r = click(pid, "start")
        say("点「启动」：%s" % r)
        time.sleep(25)
        say("启动后 25 秒：引擎日志 %d 行；%s" % (log_line_count(), tail_engine_log()))
        dmark = diary_len()

    start_app("")

    end = time.time() + args.hours * 3600
    tick = 0
    while time.time() < end:
        time.sleep(60)
        tick += 1
        ok_app = alive(pid)
        bridges = pids_of("bridge")
        new_diary = diary_since(dmark)
        if new_diary:
            say("桥的临终记录：\n%s" % new_diary)
            dmark = diary_len()
        if tick % 5 == 1 or not ok_app or not bridges:
            say("[心跳 %d] 前端=%s 桥=%s 引擎日志=%d 行 最后一条：%s"
                % (tick, "活" if ok_app else "死", bridges or "无",
                   log_line_count(), tail_engine_log()))
        if tick % 15 == 0:
            say("[阶段] %s" % stats_snapshot())
        if not ok_app or not bridges:
            if restarts >= 5:
                say("重启次数用完，剩下的时间不再重启，只记录")
                if not ok_app:
                    break
            restarts += 1
            reason = "前端进程没了" if not ok_app else "桥进程没了"
            try:
                if ok_app:
                    # 前端还活着但桥死了：先把窗口关掉再重开，避免叠一堆实例。
                    # 关不掉就不能接着起 —— 叠起来的实例正是上一轮把 15 次测量
                    # 全污染掉的那个原因。
                    r = click(pid, "close")
                    if r.startswith("ALARM"):
                        alarm("重启前要关旧实例但没点到，先不重开，避免叠实例：%s" % r)
                        say("    放弃本轮重启，等下一个检查点")
                        continue
                    time.sleep(3)
            except Exception:
                pass
            start_app(reason)

    say("=== 到点收尾 ===")
    if alive(pid):
        m0 = STATS.stat().st_mtime if STATS.exists() else 0.0
        r = click(pid, "stop")
        say("点「停止」：%s" % r)
        if r.startswith("ALARM"):
            alarm("停止没点到 —— bot 没走 stop()，当日统计不会落 CSV")
        time.sleep(8)
        say("停止后：%s" % stats_snapshot())
        r = click(pid, "close")
        say("点「关闭」：%s" % r)
        if r.startswith("ALARM"):
            alarm("关闭没点到，前端不是干净退出（桥由 Job Object 兜底，但 stop 钩子已经跳过）")
        t0 = time.time()
        while time.time() - t0 < 20 and alive(pid):
            time.sleep(1)
        say("前端已退出：%s" % (not alive(pid)))
        # stats.csv 动没动是"停止真的执行了"的客观凭据：写它的是引擎的
        # _save_stats_to_csv（只在 stop 时落一次盘），不是界面。上一轮就是这里
        # 一夜没变，当时误读成"没产出"，实际是收尾那一下没点到。
        m1 = STATS.stat().st_mtime if STATS.exists() else 0.0
        if m1 <= m0:
            alarm("停止之后 stats.csv 的 mtime 没变（%.0f → %.0f）：当日统计没落盘"
                  % (m0, m1))
        else:
            say("stats.csv 已更新（mtime %s → %s）"
                % (dt.datetime.fromtimestamp(m0).strftime("%H:%M:%S"),
                   dt.datetime.fromtimestamp(m1).strftime("%H:%M:%S")))
    time.sleep(4)
    say("收尾后残留的桥：%s" % (pids_of("bridge") or "无"))
    say("最终 %s" % stats_snapshot())
    keep_awake(False)
    say("=== 结束。引擎日志 %d 行在 %s ===" % (log_line_count(), OUT / "engine_run.log"))
    if ALARMS:
        say("!! 本轮有 %d 条 ALARM，详见 %s：" % (len(ALARMS), OUT / "alarm.txt"))
        for a in ALARMS:
            say("   " + a)
        return 5
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())

"""config.apply 的真机验收 —— 改配置必须当场打到**正在运行**的引擎上。

用户给的验收标准（不达标就不许说"修好了"）：
 1) 启动 bot → 等它跑起来 → 在配置页关掉「塔台自动续延」
    → 引擎日志必须出现 `>>> [配置] 塔台自动续延: 已关闭`，
      且后续不再出现续延排程行；
 2) 档位 3 → 6 → 日志里的间隔数字跟着变（30 分钟 → 60 分钟）；
 3) needs_restart 名单里的键：改了以后界面提示与 config.json 内容一致。

证据来源是引擎侧日志（`WOA_LOG_FILE` 落盘的那份），不是界面截图上的字 ——
因为「生效」这件事只有引擎自己能证明。界面截图只用来证明点中了、提示出现了。

可观测的排程行成对（main_adb.py:3084/3092 与 3086/3087）：
  开：`自动续延已启用，活跃: [...]` + `最短剩余 …，将在 Ns 后触发续延检查`
  关：`自动延时未开启，活跃控制器: [...]` + `最长剩余 …，后重新确认塔台状态`
  到期行：`🗼 [塔台] 延时续延到期，打开菜单...` ↔ `状态监控到期，打开菜单...`

坐标来自 app/test/geom_probe_test.dart 在同一逻辑尺寸（1180x780，DPR 1.25）下
渲染出来的真机分数坐标；窗口尺寸没摆对就硬停，因为分数坐标会全部作废。

进程纪律（硬要求）：只杀自己记下的 PID。禁止 Stop-Process -Name python/pythonw ——
这个会话已经用那种方式误杀过用户自己的实机挂机进程。
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
TMP = Path(os.environ.get("WOA_TMP_DIR", str(ROOT.parent / "tmp")))
EXE = ROOT / "app/build/windows/x64/runner/Release/woa_better.exe"
LOG = TMP / "ca_engine.log"
CFG = Path(os.path.expandvars(r"%APPDATA%\Better_WOA\config.json"))
PS = "powershell.exe"
ADB = str(ROOT / "engine/adb_tools/adb.exe")

DPR = 1.25
PHYS = (int(1180 * DPR), int(780 * DPR))
DEVICE = "127.0.0.1:16384"

FRAC = {
    "nav_overview": (0.0339, 0.0846),
    "nav_config": (0.0339, 0.1667),
    "nav_logs": (0.0339, 0.2487),
    "start": (0.1237, 0.2974),
    "stop": (0.2103, 0.2974),
    "tower_switch": (0.9441, 0.3333),
    "units_plus": (0.9186, 0.3949),
    "close": (0.9712, 0.0269),
}

OFF_LINE = ">>> [配置] 塔台自动续延: 已关闭"
ON_LINE = ">>> [配置] 塔台自动续延: 已开启"
INTERVAL_RE = re.compile(r"塔台自动续延: 每 (\d+) 分钟延长")
# 「还在按续延节奏干活」的行；关掉以后这些必须消失
SCHED_PAT = re.compile(r"触发续延检查|延时续延到期|下一次续延排在|自动续延已启用")
MONITOR_PAT = re.compile(r"重新确认塔台状态|状态监控到期|自动延时未开启")


def sh(args: list[str], timeout: int = 90) -> str:
    p = subprocess.run(args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    return (p.stdout or "") + (p.stderr or "")


def ps(script: str, tag: str, *args: str) -> str:
    f = TMP / f"ca_{tag}.ps1"
    f.write_text(script, encoding="ascii")
    return sh([PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(f),
               *args]).strip()


SNAP_PS = (
    "$names = @('python.exe','pythonw.exe','adb.exe','woa_better.exe')\n"
    "Get-CimInstance Win32_Process |\n"
    "  Where-Object { $names -contains $_.Name } |\n"
    "  ForEach-Object { '{0}|{1}|{2}' -f $_.ProcessId, $_.ParentProcessId, $_.Name }\n")


def snapshot() -> set[int]:
    out = ps(SNAP_PS, "snap")
    return {int(l.split("|")[0]) for l in out.splitlines() if l.strip()}


def shoot(pid: int, out: str) -> str:
    f = TMP / "ca_rect.ps1"
    f.write_text(
        "param([int]$Id,[string]$Out)"
        "Add-Type -AssemblyName System.Drawing\n"
        "$sig=@'\n"
        "using System;using System.Runtime.InteropServices;\n"
        "public struct R3 { public int L,T,R,B; }\n"
        "public static class Q {\n"
        " [DllImport(\"user32.dll\")] public static extern bool SetProcessDPIAware();\n"
        " [DllImport(\"user32.dll\")] public static extern bool GetWindowRect(IntPtr h, out R3 r);\n"
        "}\n'@\n"
        "Add-Type -TypeDefinition $sig\n"
        "[void][Q]::SetProcessDPIAware()\n"
        "$p=Get-Process -Id $Id\n"
        "$r=New-Object R3\n"
        "[void][Q]::GetWindowRect($p.MainWindowHandle,[ref]$r)\n"
        "$w=$r.R-$r.L;$h=$r.B-$r.T\n"
        "$bmp=New-Object System.Drawing.Bitmap($w,$h)\n"
        "$g=[System.Drawing.Graphics]::FromImage($bmp)\n"
        "$g.CopyFromScreen($r.L,$r.T,0,0,(New-Object System.Drawing.Size($w,$h)))\n"
        "$g.Dispose()\n"
        "$bmp.Save($Out,[System.Drawing.Imaging.ImageFormat]::Png);$bmp.Dispose()\n"
        "\"shot $Out ${w}x${h}\"", encoding="ascii")
    return sh([PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(f),
               "-Id", str(pid), "-Out", out]).strip()


def log_end() -> int:
    return LOG.stat().st_size if LOG.exists() else 0


def log_lines(from_byte: int) -> tuple[list[str], int]:
    """读日志里 from_byte 之后新增的行，并返回新的末尾字节位置。

    游标一律用字节偏移而不是行数：引擎写盘是追加，行可能被 sink 分片，
    数行数会漏。文件不存在返回空而不是炸。
    """
    size = log_end()
    if size <= from_byte:
        return [], size
    with open(LOG, "rb") as f:
        f.seek(from_byte)
        data = f.read()
    lines = data.decode("utf-8", errors="replace").splitlines()
    return [l for l in lines if l.strip()], from_byte + len(data)


def wait_for(pattern: re.Pattern | str, timeout: float,
             from_byte: int = 0) -> tuple[list[str], int, float]:
    """轮询日志直到出现 pattern。返回 (命中行, 新游标, 耗时)。

    超时也返回**当前**游标 —— 调用方要继续往下采样，返回旧值会把中间的行吃掉。
    """
    t0 = time.time()
    cur = from_byte
    while time.time() - t0 < timeout:
        lines, cur = log_lines(from_byte)
        hits = [l for l in lines
                if (pattern.search(l) if isinstance(pattern, re.Pattern)
                    else pattern in l)]
        if hits:
            return hits, cur, time.time() - t0
        time.sleep(1.0)
    return [], cur, time.time() - t0


CLOSE_PS = (
    "param([int]$Id)\n"
    "$p = Get-CimInstance Win32_Process -Filter \"ProcessId=$Id\"\n"
    "if (-not $p) { 'gone'; exit 0 }\n"
    "$want = 'E:\\Better_WOA\\Better_WOA\\app\\build\\windows\\x64\\runner\\Release\\woa_better.exe'\n"
    "if ($p.ExecutablePath -ne $want) {\n"
    "  ('ABORT notmine exe={0}' -f $p.ExecutablePath); exit 2 }\n"
    "$sig = @'\n"
    "using System;using System.Runtime.InteropServices;\n"
    "public static class C {\n"
    " [DllImport(\"user32.dll\")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);\n"
    "}\n'@\n"
    "Add-Type -TypeDefinition $sig\n"
    "$h = (Get-Process -Id $Id).MainWindowHandle\n"
    "if ($h -eq [IntPtr]::Zero) { 'ABORT nohwnd'; exit 3 }\n"
    "[void][C]::PostMessage($h, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero)\n"
    "('CLOSED id={0}' -f $Id)\n")


def close_own(pid: int) -> str:
    """收掉**自己起的**前端：先核对 ExecutablePath 再发 WM_CLOSE。

    绝不按镜像名批量杀，也绝不对来路不明的 PID 强杀 —— 这个会话已经用
    Stop-Process -Name 误杀过用户自己的实机挂机进程。前端一死，桥由
    Job Object 的 KILL_ON_JOB_CLOSE 连带收掉，不用另外找。
    """
    return ps(CLOSE_PS, "close", "-Id", str(pid))


def wait_window_handle(pid: int, secs: float = 30.0) -> str:
    """MainWindowHandle 起进程后要若干秒才非零，必须轮询而不是读一次。"""
    f = TMP / "ca_hwnd.ps1"
    f.write_text("param([int]$Id)"
                 "$p=Get-Process -Id $Id -ErrorAction SilentlyContinue;"
                 "if(-not $p){'noproc'}elseif($p.MainWindowHandle -eq [IntPtr]::Zero){'nohwnd'}"
                 "else{$p.MainWindowHandle}", encoding="ascii")
    t0 = time.time()
    while time.time() - t0 < secs:
        out = sh([PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                  str(f), "-Id", str(pid)]).strip()
        if out and out not in ("noproc", "nohwnd"):
            return out
        time.sleep(0.5)
    return ""


RAISE_PS = (
    "param([int]$Id)\n"
    "$p = Get-CimInstance Win32_Process -Filter \"ProcessId=$Id\"\n"
    "if (-not $p) { 'ABORT noproc'; exit 1 }\n"
    "$want = 'E:\\Better_WOA\\Better_WOA\\app\\build\\windows\\x64\\runner\\Release\\woa_better.exe'\n"
    "if ($p.ExecutablePath -ne $want) {\n"
    "  ('ABORT notmine exe={0}' -f $p.ExecutablePath); exit 2 }\n"
    "$sig = @'\n"
    "using System;using System.Runtime.InteropServices;\n"
    "public static class Z {\n"
    " [DllImport(\"user32.dll\")] public static extern bool SetForegroundWindow(IntPtr h);\n"
    " [DllImport(\"user32.dll\")] public static extern bool BringWindowToTop(IntPtr h);\n"
    " [DllImport(\"user32.dll\")] public static extern bool ShowWindow(IntPtr h, int n);\n"
    " [DllImport(\"user32.dll\")] public static extern IntPtr SetWindowPos(IntPtr h, IntPtr after,\n"
    "   int x,int y,int cx,int cy,uint flags);\n"
    " [DllImport(\"user32.dll\")] public static extern uint GetWindowLong(IntPtr h,int i);\n"
    "}\n'@\n"
    "Add-Type -TypeDefinition $sig\n"
    "$h = (Get-Process -Id $Id).MainWindowHandle\n"
    "if ($h -eq [IntPtr]::Zero) { 'ABORT nohwnd'; exit 3 }\n"
    "# SW_RESTORE=9, HWND_TOP=0, flags = NOMOVE|NOSIZE|NOACTIVATION.\n"
    "# Deliberately NOT HWND_TOPMOST: the user plays games on this same desktop,\n"
    "# and topmost would sit on top of them permanently. Raising our own window in\n"
    "# the normal z-order without stealing activation is enough for WindowFromPoint.\n"
    "[void][Z]::ShowWindow($h, 9)\n"
    "[void][Z]::BringWindowToTop($h)\n"
    "[void][Z]::SetWindowPos($h, [IntPtr]::Zero, 0,0,0,0, 0x0001 -bor 0x0002 -bor 0x0010)\n"
    "[void][Z]::SetForegroundWindow($h)\n"
    "$ex = [int][Z]::GetWindowLong($h, -20)\n"
    "'RAISED id={0} exstyle={1} topmost_bit={2}' -f $Id, $ex, (($ex -band 0x00000008) -ne 0)\n")


def raise_own(pid: int) -> str:
    """把**我们自己的**窗口抬到普通 Z 序最前。

    为什么必须抬：safe_click 是按绝对坐标投递的，屏幕上只要有别的应用（这次是
    eurotrucks2.exe）盖在测试窗口上面，守卫就会 ABORT —— 所有点击全部落空，
    于是"改了没生效"其实是"根本没点到"。抬自己窗口的 Z 序不等于置顶：
    绝不使用 HWND_TOPMOST（用户在同一个桌面上玩游戏）。
    """
    return ps(RAISE_PS, "raise", "-Id", str(pid))


MISSED_CLICKS: list[str] = []


def click(pid: int, key: str, tries: int = 3) -> str:
    """真点击；ABORT 就先抬窗口再重试，重试完还不行就记进 MISSED_CLICKS。

    "点击没落地"和"功能没生效"是两种结论，必须分开 —— 混在一起会把
    测量装置自己的故障写成被测功能的失败（上一轮就是这么把整轮验收作废的）。
    """
    fx, fy = FRAC[key]
    args = [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
            str(TOOLS / "safe_click.ps1"), "-Pid_", str(pid),
            "-Fx", str(fx), "-Fy", str(fy), "-Label", key]
    last = ""
    for attempt in range(tries):
        last = sh(args).strip()
        if last.startswith("CLICKED"):
            return last if attempt == 0 else f"{last} (第{attempt + 1}次，抬窗后成功)"
        raise_own(pid)
        time.sleep(0.7)
    MISSED_CLICKS.append(f"{key}: {last}")
    return f"{last}  !!重试 {tries} 次仍失败"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep-running", action="store_true",
                    help="验收完不关 UI，让 bot 继续挂着")
    ap.add_argument("--observe", type=float, default=240.0,
                    help="关掉续延之后观察多久找排程行（秒）")
    args = ap.parse_args()

    report: list[str] = []
    verdict: dict[str, bool] = {}

    def say(s: str) -> None:
        print(s, flush=True)
        report.append(s)

    # ── 0. 前置条件 ─────────────────────────────────
    devs = sh([ADB, "devices"]).strip().splitlines()
    if DEVICE not in "\n".join(devs):
        say(f"!! {DEVICE} 不在 adb devices 里，真机验收没法做。现有: {devs[1:]}")
        return 1
    say(f"[0] 设备在线: {DEVICE}；日志落盘 → {LOG}")
    if LOG.exists():
        LOG.unlink()          # 旧的验收记录会污染"这条是这次打的"判定

    # ── 1. 起前端 ───────────────────────────────────
    before = snapshot()
    env = dict(os.environ, WOA_LOG_FILE=str(LOG))
    app = subprocess.Popen(
        [str(EXE), "--page=1", "--expand=1", f"--device={DEVICE}"], env=env)
    pid = app.pid
    say(f"[1] 已起前端 pid={pid}（--page=1 --expand=1 --device={DEVICE}）")

    hwnd = wait_window_handle(pid)
    if not hwnd:
        say("!! 30s 内窗口没出现，收掉自己起的实例后终止")
        say(f"    {close_own(pid)}")
        return 1
    out = sh([PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
              str(TOOLS / "move_window.ps1"), "-Pid_", str(pid),
              "-W", str(PHYS[0]), "-H", str(PHYS[1])]).strip()
    say(f"[2] 摆窗: {out}")
    if f"size={PHYS[0]}x{PHYS[1]}" not in out:
        say(f"!! 窗口没摆成 {PHYS[0]}x{PHYS[1]}，分数坐标作废 —— 终止")
        say(f"    {close_own(pid)}   （只收自己 pid={pid}，不动别的进程）")
        return 2
    say(f"[2b] 抬自己窗口到 Z 序最前: {raise_own(pid)}")

    say("[3] 等引擎预热（冷启动 import main_adb 实测 ~32s，等足 50s）")
    time.sleep(50)
    say("    " + shoot(pid, str(TMP / "ca_0_config.png")))

    # ── 2. 真的启动 bot ─────────────────────────────
    say(f"[4] 真点击 总览 @ {FRAC['nav_overview']} → {click(pid, 'nav_overview')}")
    time.sleep(1.5)
    say(f"    真点击 启动 @ {FRAC['start']} → {click(pid, 'start')}")
    say("[5] 等引擎进入运行态（最多 120s 找『塔台』相关行，找不到也继续：开关的"
        " setter 日志是即时的）")
    hits, cur, dt = wait_for(re.compile(r"塔台|开始主循环|机器人已启动"), 120)
    say(f"    {dt:.1f}s 内命中 {len(hits)} 行运行态证据："
        f"{[h[:60] for h in hits[:3]]}")
    say("    " + shoot(pid, str(TMP / "ca_1_running.png")))

    # ── 3. 观察「开着」时的排程行为（基线） ──────────
    say(f"[6] 基线：开着自动续延，观察 {min(args.observe, 150):.0f}s 找续延排程行")
    base_hits, cur, dt = wait_for(SCHED_PAT, min(args.observe, 150), cur)
    verdict["baseline_sched_seen"] = bool(base_hits)
    say(f"    {dt:.1f}s 命中 {len(base_hits)} 行 → {[h[:70] for h in base_hits[:3]] or '无'}")
    if not base_hits:
        say("    （基线没等到排程行：多半是还没进主界面/塔台可读，"
            "下面『关掉以后不再出现』这一条的说服力会打折，报告里要如实标注）")

    # ── 4. 验收 1：运行中关掉开关 ────────────────────
    say(f"[7] 切配置页 → {click(pid, 'nav_config')}")
    time.sleep(2)
    marker = log_end()
    say(f"    真点击 塔台自动续延开关 @ {FRAC['tower_switch']} → {click(pid, 'tower_switch')}")
    say("    （前端 800ms 防抖落盘 + config.apply RPC，给 6s）")
    time.sleep(6)
    lines, cur2 = log_lines(marker)
    got_off = [l for l in lines if OFF_LINE in l]
    verdict["1_off_log"] = bool(got_off)
    say(f"    改动后新增 {len(lines)} 行日志；命中『已关闭』: {got_off or '✗ 没有'}")
    say(f"    回读 config.json: auto_delay_enabled={_cfg('auto_delay_enabled')}"
        f"（界面刚关掉，期望 False）")
    say("    " + shoot(pid, str(TMP / "ca_2_after_off.png")))

    # ── 5. 验收 1 的后半：后续不再出现续延排程行 ──────
    say(f"[8] 关掉以后观察 {args.observe:.0f}s：续延排程行必须不再出现")
    t0 = time.time()
    sched_after: list[str] = []
    mon_after: list[str] = []
    while time.time() - t0 < args.observe:
        time.sleep(5)
        new, cur2 = log_lines(cur2)
        sched_after += [l for l in new if SCHED_PAT.search(l)]
        mon_after += [l for l in new if MONITOR_PAT.search(l)]
    verdict["1_no_sched_after"] = not sched_after
    say(f"    续延排程行 {len(sched_after)} 条（要求 0）"
        f"；状态监控行 {len(mon_after)} 条（关掉以后应该走监控）")
    for l in sched_after[:4]:
        say(f"      ✗ {l[:90]}")
    for l in mon_after[:3]:
        say(f"      ✓ {l[:90]}")

    # ── 6. 验收 2：档位 3 → 6，间隔数字跟着变 ─────────
    # 先把开关点回来：档位 setter 只有在上次采样之前就记游标才不会漏掉它的日志，
    # 所以 marker 必须在点击之前取，不能点完再取（那样正好跳过要看的那行）。
    say(f"[9] 先把开关点回来 → {click(pid, 'tower_switch')}")
    m_on = log_end()
    time.sleep(5)
    on = [l for l in log_lines(m_on)[0] if ON_LINE in l]
    verdict["1_on_log_again"] = bool(on)
    say(f"    『已开启』: {on or '✗ 没有'}")

    m2 = log_end()
    say(f"[10] 连点档位『+』3 次 @ {FRAC['units_plus']}（3 → 6）")
    for i in range(3):
        r = click(pid, "units_plus")
        say(f"      第 {i + 1} 次 → {r}")
        time.sleep(1.2)
    time.sleep(6)
    lines, _ = log_lines(m2)
    iv_vals = [m.group(1) for l in lines if (m := INTERVAL_RE.search(l))]
    verdict["2_interval_changed"] = "60" in iv_vals
    say(f"    新增 {len(lines)} 行；日志里出现过的间隔数字: {iv_vals}"
        f"（3→6 期望末位是 60）")
    say(f"    回读 config.json: auto_delay_units={_cfg('auto_delay_units')}"
        f"（点了 3 次 +，期望 6）")
    say("    " + shoot(pid, str(TMP / "ca_3_units6.png")))

    # ── 7. 收尾 ─────────────────────────────────────
    if not args.keep_running:
        say(f"[11] 点 停止 → {click(pid, 'nav_overview')}")
        time.sleep(1.5)
        say(f"     {click(pid, 'stop')}")
        time.sleep(8)
        say(f"     关窗 → {click(pid, 'close')}")
        time.sleep(6)

    mine = sorted(p for p in snapshot() if p not in before)
    say(f"[12] 本次新增且仍存活的进程: {mine or '无'}")
    if not args.keep_running:
        say(f"     收掉自己起的前端 → {close_own(pid)}")
        time.sleep(5)
        still = sorted(p for p in snapshot() if p not in before)
        say(f"     收尾残留: {still or '无（干净）'}")
        verdict["cleanup_clean"] = not still
    verdict["clicks_all_landed"] = not MISSED_CLICKS
    say(f"[13] 验收结论: " + "  ".join(
        f"{k}={'PASS' if v else 'FAIL'}" for k, v in verdict.items()))
    if MISSED_CLICKS:
        # 有点击没落地时，上面那些 PASS/FAIL 全都不作数 —— 那是测量装置坏了，
        # 不是功能坏了。尤其 1_no_sched_after 在"什么都没点到"时必然"PASS"，
        # 那是最典型的假阳性。
        say(f"!! 本轮作废：{len(MISSED_CLICKS)} 次点击没能落在自己的窗口上")
        for m in MISSED_CLICKS:
            say(f"    {m}")
        (TMP / "ca_report.txt").write_text("\n".join(report), encoding="utf-8")
        return 4

    (TMP / "ca_report.txt").write_text("\n".join(report), encoding="utf-8")
    say(f"     报告: {TMP / 'ca_report.txt'}   日志: {LOG}")
    return 0 if all(verdict.values()) else 3


def _cfg(key):
    import json
    try:
        return json.loads(CFG.read_text(encoding="utf-8")).get(key)
    except Exception as e:
        return f"<读不到: {e}>"


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())

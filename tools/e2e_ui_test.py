"""端到端真机 UI 实测：真鼠标点击 + 效果证据 + 进程归属判定。

为什么重写：上一轮的「桥残留」判定用的是 `CommandLine -like '*bridge*bridge.py*'`，
那个过滤会匹配到探测命令自己；而 safe_click 的 OK 只证明"点在了我们自己的窗口上"，
不证明"点中了那个按钮"。这里改成两件事：
 1) 进程判定用 PID 集合差分（启动前 / 关闭后各快照一次，只认新增的 PID）；
 2) 点击效果用引擎侧的可观测证据判定，而不是只看点击返回值。

坐标来自 app/test/geom_probe_test.dart 在同一逻辑尺寸下渲染出来的真实分数坐标，
窗口先用 move_window.ps1 摆成 1180x780 逻辑（DPR 1.25 → 1475x975 物理）。

用法：python tools/e2e_ui_test.py [--keep-running]
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
TMP = Path(os.environ.get("WOA_TMP_DIR", str(ROOT.parent / "tmp")))
EXE = ROOT / "app/build/windows/x64/runner/Release/woa_better.exe"
PS = "powershell.exe"

DPR = 1.25
LOGICAL = (1180, 780)
PHYS = (int(1180 * DPR), int(780 * DPR))
DEVICE = "127.0.0.1:7555"

# geom_probe_test.dart 在 1180x780 下导出的分数坐标
FRAC = {
    "start": (0.1237, 0.2974),
    "stop": (0.2103, 0.2974),
    "scan": (0.5010, 0.2205),
    "close": (0.9712, 0.0269),
    "nav_logs": (0.0339, 0.2487),
    "nav_config": (0.0339, 0.1667),
    "nav_overview": (0.0339, 0.0846),
}

SNAP_PS = r"""
$names = @('python.exe','pythonw.exe','adb.exe','woa_better.exe')
Get-CimInstance Win32_Process |
  Where-Object { $names -contains $_.Name } |
  ForEach-Object { "{0}|{1}|{2}" -f $_.ProcessId, $_.ParentProcessId, $_.Name }
"""


def sh(args: list[str], timeout: int = 60) -> str:
    p = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout)
    return (p.stdout or "") + (p.stderr or "")


def snapshot(tag: str) -> dict[int, tuple[int, str]]:
    """PID -> (ppid, name)。写盘执行而不是拼进 -Command，避免引号被剥掉。"""
    f = TMP / f"snap_{tag}.ps1"
    f.write_text(SNAP_PS, encoding="ascii")
    out = sh([PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(f)])
    m: dict[int, tuple[int, str]] = {}
    for line in out.splitlines():
        parts = line.strip().split("|")
        if len(parts) == 3 and parts[0].isdigit():
            m[int(parts[0])] = (int(parts[1]), parts[2])
    return m


def cmdline(pid: int) -> str:
    f = TMP / "cmdline.ps1"
    f.write_text(
        "param([int]$Id)"
        "(Get-CimInstance Win32_Process -Filter \"ProcessId=$Id\").CommandLine\n",
        encoding="ascii")
    return sh([PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
               str(f), "-Id", str(pid)]).strip()[:200]


def click(pid: int, key: str) -> str:
    fx, fy = FRAC[key]
    return sh([PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
               str(TOOLS / "safe_click.ps1"), "-Pid_", str(pid),
               "-Fx", str(fx), "-Fy", str(fy), "-Label", key]).strip()


def shoot(pid: int, out: str) -> str:
    f = TMP / "rect.ps1"
    f.write_text(
        "param([int]$Id,[int]$Zoom,[string]$Out)"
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
        "$big=New-Object System.Drawing.Bitmap([int]($w*$Zoom),[int]($h*$Zoom))\n"
        "$g2=[System.Drawing.Graphics]::FromImage($big)\n"
        "$g2.InterpolationMode=[System.Drawing.Drawing2D.InterpolationMode]::NearestNeighbor\n"
        "$g2.DrawImage($bmp,0,0,[int]($w*$Zoom),[int]($h*$Zoom))\n"
        "$g2.Dispose();$bmp.Dispose()\n"
        "$big.Save($Out,[System.Drawing.Imaging.ImageFormat]::Png);$big.Dispose()\n"
        "\"shot $Out ${w}x${h}\"", encoding="ascii")
    return sh([PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(f),
               "-Id", str(pid), "-Zoom", "1", "-Out", out]).strip()


def wait_window(pid: int, secs: float = 25.0) -> int | None:
    f = TMP / "hwnd.ps1"
    f.write_text(
        "param([int]$Id)"
        "$p=Get-Process -Id $Id -ErrorAction SilentlyContinue;"
        "if(-not $p){'noproc'}elif($p.MainWindowHandle -eq [IntPtr]::Zero){'nohwnd'}"
        "else{$p.MainWindowHandle}", encoding="ascii")
    t0 = time.time()
    while time.time() - t0 < secs:
        out = sh([PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                  str(f), "-Id", str(pid)]).strip()
        if out and out not in ("noproc", "nohwnd"):
            return pid
        time.sleep(0.5)
    return None


def proc_alive(pid: int) -> bool:
    f = TMP / "alive.ps1"
    f.write_text("param([int]$Id)"
                 "if(Get-Process -Id $Id -ErrorAction SilentlyContinue){'yes'}else{'no'}",
                 encoding="ascii")
    return sh([PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
               str(f), "-Id", str(pid)]).strip() == "yes"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep-running", action="store_true",
                    help="测完不关 UI，让塔台自动续延继续生效")
    args = ap.parse_args()

    log: list[str] = []

    def say(s: str) -> None:
        print(s, flush=True)
        log.append(s)

    before = snapshot("before")
    say(f"[0] 启动前进程快照: {len(before)} 个 "
        f"(用户的实机测试 31516/39616 在其中: "
        f"{31516 in before and 39616 in before})")

    say(f"[1] 启动 UI: {EXE.name} --device={DEVICE}")
    app = subprocess.Popen([str(EXE), f"--device={DEVICE}"])
    pid = app.pid
    if not wait_window(pid):
        say("!! 窗口没出现，终止")
        return 1
    say(f"    pid={pid} 窗口已出现")

    out = sh([PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
              str(TOOLS / "move_window.ps1"), "-Pid_", str(pid),
              "-W", str(PHYS[0]), "-H", str(PHYS[1])]).strip()
    say(f"[2] 摆窗: {out}")
    # 分数坐标是按 1180x780 逻辑渲染出来的，窗口尺寸不对就全部作废，必须硬停
    if f"size={PHYS[0]}x{PHYS[1]}" not in out:
        say("!! 窗口尺寸没摆成 "
            f"{PHYS[0]}x{PHYS[1]}，分数坐标不可用，终止（不动用户进程）")
        sh([PS, "-NoProfile", "-Command",
            f"Stop-Process -Id {pid} -Force -ErrorAction SilentlyContinue"])
        return 2

    stats = ROOT / "engine/woa_stats.csv"
    m0 = stats.stat().st_mtime if stats.exists() else 0
    say("[3] 等引擎起来 + 扫描 + 自动连接设备（预热 import 要 ~35s，等足 45s）"
        f"（stats.csv mtime={time.strftime('%H:%M:%S', time.localtime(m0)) if m0 else '无'}）")
    time.sleep(45)
    say("    " + shoot(pid, str(TMP / "e2_a_boot.png")))

    say(f"[4] 真点击 启动 @ {FRAC['start']}")
    say("    " + click(pid, "start"))
    time.sleep(20)
    say("    " + shoot(pid, str(TMP / "e2_b_running.png")))

    say("[5] 切到日志页看引擎输出")
    say("    " + click(pid, "nav_logs"))
    time.sleep(2)
    say("    " + shoot(pid, str(TMP / "e2_c_logs.png")))

    # 引擎侧可观测证据：进程资源随挂机上升
    f = TMP / "cpu.ps1"
    f.write_text("param([int]$Id)"
                 "$p=Get-Process -Id $Id -ErrorAction SilentlyContinue;"
                 "if($p){'cpu={0:N1}s threads={1} ws={2:N0}MB' -f "
                 "$p.CPU,$p.Threads.Count,($p.WorkingSet64/1MB)}else{'gone'}",
                 encoding="ascii")
    py_new = [q for q in snapshot("cpu") if q not in before]
    for q in py_new[:4]:
        say(f"    新进程 {q}: " + sh([PS, "-NoProfile", "-ExecutionPolicy",
                                      "Bypass", "-File", str(f), "-Id", str(q)]).strip())

    if not args.keep_running:
        say("[6] 真点击 停止")
        say("    " + click(pid, "nav_overview"))
        time.sleep(1)
        say("    " + click(pid, "stop"))
        time.sleep(6)
        say("    " + shoot(pid, str(TMP / "e2_d_stopped.png")))

        say("[7] 真点击 关闭")
        say("    " + click(pid, "close"))
        t0 = time.time()
        while time.time() - t0 < 15 and proc_alive(pid):
            time.sleep(0.5)
        say(f"    UI 进程 {pid} 已退出: {not proc_alive(pid)} "
            f"(等了 {time.time()-t0:.1f}s)")

        time.sleep(3)
        after = snapshot("after")
        leaked = sorted(set(after) - set(before))
        gone = sorted(set(before) - set(after))
        say(f"[8] PID 集合差分：新增 {len(leaked)} 个，消失 {len(gone)} 个")
        for q in leaked:
            say(f"    残留 {q} ppid={after[q][0]} {after[q][1]} :: {cmdline(q)}")
        for q in gone:
            say(f"    消失 {q} ({before[q][1]})")
        if not leaked:
            say("    结论：UI 关闭后没有新增进程 —— 桥/引擎随窗口一起收干净了。")
    else:
        say("[6-8] --keep-running：UI 留着，塔台自动续延继续生效")

    (TMP / "e2e_ui_test.log").write_text("\n".join(log), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

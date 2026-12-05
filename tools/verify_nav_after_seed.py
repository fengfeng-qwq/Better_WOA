"""回归验证：换配色之后，左侧导航还能不能点。

这个 bug 用 widget 测试复现不了（DragToMoveArea 要真窗口 + 真指针），
所以只能真点。脚本用 safe_click.ps1，它每次点击前会用 WindowFromPoint
确认那个像素确实属于本进程，不属于就中止 —— 之前吃过盲点坐标打到别的窗口的亏。
"""
import subprocess, sys, time, os

HERE = os.path.dirname(os.path.abspath(__file__))
EXE = os.environ.get("WOA_EXE",
    os.path.join(ROOT, "app", "build", "windows", "x64", "runner", "Release", "woa_better.exe"))
SC = os.path.join(HERE, "safe_click.ps1")
REG = os.path.join(HERE, "region.ps1")


def ps(args):
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass"] + args,
                       capture_output=True)
    return r.stdout.decode("utf-8", "replace").strip()


def rect_of(pid):
    q = ("Add-Type -TypeDefinition 'using System;using System.Runtime.InteropServices;"
         "public struct RR{public int L,T,R,B;}"
         "public class QQ{[DllImport(\"user32.dll\")]public static extern bool SetProcessDPIAware();"
         "[DllImport(\"dwmapi.dll\")]public static extern int DwmGetWindowAttribute(IntPtr h,int a,out RR r,int s);}';"
         "[void][QQ]::SetProcessDPIAware();$pr=Get-Process -Id %d -ErrorAction SilentlyContinue;"
         "if(-not $pr){exit};$r=New-Object RR;"
         "[void][QQ]::DwmGetWindowAttribute($pr.MainWindowHandle,9,[ref]$r,16);"
         "'{0} {1} {2} {3}' -f $r.L,$r.T,($r.R-$r.L),($r.B-$r.T)" % pid)
    o = subprocess.run(["powershell", "-NoProfile", "-Command", q], capture_output=True)
    s = o.stdout.decode("utf-8", "replace").strip()
    parts = s.split()
    return [int(x) for x in parts] if len(parts) == 4 else None


def main():
    p = subprocess.Popen([EXE, "--page=0", "--theme=dark"])
    time.sleep(9)
    try:
        R = rect_of(p.pid)
        if not R:
            print("FAIL: 拿不到窗口矩形"); return 1
        L, T, W, H = R
        print("rect", R)

        def click(fx, fy, label):
            out = ps(["-File", SC, "-Pid_", str(p.pid), "-Fx", str(fx), "-Fy", str(fy),
                      "-Label", label])
            print("  ", out)
            return "CLICKED" in out

        def shot(name, fx, fy, fw, fh):
            out = os.path.join(HERE, name + ".png")
            ps(["-File", REG, "-X", str(int(L + fx * W)), "-Y", str(int(T + fy * H)),
                "-W", str(int(fw * W)), "-H", str(int(fh * H)), "-Out", out, "-Zoom", "1.0"])
            return out

        if not click(0.820, 0.029, "seed_popup"):
            print("FAIL: 配色菜单没点到"); return 1
        time.sleep(0.9)
        click(0.820, 0.095, "pick_teal"); time.sleep(1.4)
        shot("verify_2_after_seed", 0.0, 0.0, 1.0, 0.55)
        if not click(0.034, 0.171, "nav_config"):
            print("FAIL: 侧栏没点到"); return 1
        time.sleep(1.4)
        p3 = shot("verify_3_after_nav", 0.0, 0.0, 1.0, 0.60)
        print("截图:", p3)
        print("PASS 条件: verify_3_after_nav.png 应显示配置页（标题「配置」+ 开关列表），"
              "且右上角配色已是「青绿」")
        return 0
    finally:
        p.terminate()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()


if __name__ == "__main__":
    sys.exit(main())

"""逐页逐主题截图：起 app、等它把引擎拉起来、截窗口、关掉。"""
import os
import subprocess
import sys
import time

EXE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "build", "windows", "x64", "runner", "Release", "woa_better.exe")
CAP = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "workspace", "bench", "capture.ps1")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)))   # 就是 docs/


def shoot(name, extra, wait=9.0):
    p = subprocess.Popen([EXE] + extra)
    try:
        time.sleep(wait)
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                            "-File", CAP, "-Pid_", str(p.pid),
                            "-Out", os.path.join(OUT, name + ".png")],
                           capture_output=True, text=True, timeout=120)
        line = (r.stdout or "").strip().splitlines()
        print("%-26s %s" % (name, line[-1][:150] if line else (r.stderr or "")[:120]))
    finally:
        p.terminate()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
        time.sleep(1.0)


if __name__ == "__main__":
    shoot("ui_overview_dark", ["--page=0", "--theme=dark"])
    shoot("ui_config_dark", ["--page=1", "--theme=dark"])
    shoot("ui_logs_dark", ["--page=2", "--theme=dark"])
    shoot("ui_overview_light", ["--page=0", "--theme=light"])
    shoot("ui_config_amber", ["--page=1", "--theme=dark", "--seed=琥珀"])
    print("[wrote] %s" % OUT)

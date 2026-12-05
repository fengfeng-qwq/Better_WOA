# -*- coding: utf-8 -*-
r"""nemu_ipc 截图自检探针 —— 只用 Python 标准库，不需要 numpy / OpenCV，也不 import 本项目其它文件。

用途：在装了 MuMu 的机器上回答三个问题
  1) 能不能找到 external_renderer_ipc.dll（在哪个位置、几份）
  2) 找到的那份能不能 connect 上正在运行的实例（instance_id 对不对）
  3) connect 上了能不能真出图（分辨率、耗时、画面是不是黑的）

只读：不注入任何点击、不写注册表、不改模拟器设置。

跑法（PowerShell 7）：
    & "C:\\你的\\python.exe" nemu_ipc_probe.py
    & "C:\\你的\\python.exe" nemu_ipc_probe.py --serial 127.0.0.1:16416
    & "C:\\你的\\python.exe" nemu_ipc_probe.py --path "E:\\Program Files\\Netease\\MuMuPlayer-12.0"

把整段输出贴回来即可；成功时同目录会多一张 nemu_ipc_probe.bmp，那张图也一起给。
"""
import argparse
import ctypes
import os
import struct
import sys
import time

IS_WINDOWS = sys.platform == "win32"
DLL_NAME = "external_renderer_ipc.dll"
# 与 engine/nemu_ipc.py 的候选表保持一致（这里刻意抄一份，探针要能单独发出去）
SUFFIXES = [
    ("nx_main", "sdk"),                       # MuMu 6.x 主程序目录
    ("nx_device", "*", "shell", "sdk"),       # MuMu 5.x 起按 ROM 分目录（12.0 / 15.0）
    ("shell", "sdk"),                         # 更早的 MuMu12
]
SYMS = ["nemu_connect", "nemu_capture_display", "nemu_disconnect", "nemu_get_display_id",
        "nemu_input_text", "nemu_input_event_touch_down"]

bad_lines = []


def _safe_stdio():
    """控制台不认中文时（英文 Windows 的 cp1252、GitHub runner）不能直接崩。
    现有编码能表示中文就保持原样；否则换 UTF-8，换不了至少别抛 UnicodeEncodeError。"""
    for stream in (sys.stdout, sys.stderr):
        enc = (getattr(stream, "encoding", "") or "").lower()
        if enc:
            try:
                "中文".encode(enc)
                continue
            except (LookupError, UnicodeEncodeError):
                pass
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            try:
                stream.reconfigure(errors="replace")
            except Exception:
                pass


def say(kind, msg):
    print(("  [ok]   " if kind == "ok" else "  [FAIL] " if kind == "bad" else "  [信息] ") + msg)
    if kind == "bad":
        bad_lines.append(msg)


def _rom_key(name):
    nums = tuple(int(p) for p in name.split(".") if p.isdigit())
    return (1, nums) if nums else (0, ())


def find_dlls(folder):
    """返回 [(dll 绝对路径, 相对说明)]，新构建在前。"""
    out = []
    for parts in SUFFIXES:
        if parts[1] == "*":
            root = os.path.join(folder, parts[0])
            if not os.path.isdir(root):
                continue
            try:
                roms = sorted(os.listdir(root), key=_rom_key, reverse=True)
            except OSError:
                roms = []
            for rom in roms:
                fp = os.path.join(root, rom, "shell", "sdk", DLL_NAME)
                if os.path.isfile(fp):
                    out.append((fp, "%s/%s/shell/sdk/%s" % (parts[0], rom, DLL_NAME)))
        else:
            fp = os.path.join(folder, *parts, DLL_NAME)
            if os.path.isfile(fp):
                out.append((fp, "/".join(list(parts) + [DLL_NAME])))
    return out


def root_of(dll_path, label):
    """由 dll 路径反推安装根目录（nemu_connect 要的是根目录，不是 dll 所在目录）。"""
    depth = len(label.split("/"))
    p = dll_path
    for _ in range(depth):
        p = os.path.dirname(p)
    return p


def guess_installs():
    hits = []

    def add(p):
        if p and os.path.isdir(p):
            n = os.path.normpath(p)
            if n not in hits:
                hits.append(n)

    if IS_WINDOWS:
        import winreg
        base = r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"
        base2 = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
        for path in (base, base2):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as reg:
                    for i in range(512):
                        try:
                            sub = winreg.EnumKey(reg, i)
                        except OSError:
                            break
                        if "MuMu" not in sub and "Nemu" not in sub:
                            continue
                        try:
                            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path + "\\" + sub) as sk:
                                loc, _ = winreg.QueryValueEx(sk, "InstallLocation")
                        except Exception:
                            continue
                        add((loc or "").rstrip("\\/"))
            except Exception:
                pass
        for key in (r"SOFTWARE\Netease\MuMu", r"SOFTWARE\Netease\MuMuPlayer",
                    r"SOFTWARE\Netease\MuMuPlayer-12.0"):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as sk:
                    for val in ("InstallDir", "InstallLocation", "Path"):
                        try:
                            add((winreg.QueryValueEx(sk, val)[0] or "").rstrip("\\/"))
                        except Exception:
                            pass
            except Exception:
                pass
    for drive in "CDEFGHIJ":
        for pf in ("%s:\\Program Files\\Netease" % drive, "%s:\\Program Files (x86)\\Netease" % drive):
            if os.path.isdir(pf):
                add(pf)
                try:
                    for name in os.listdir(pf):
                        if "MuMu" in name or "Nemu" in name:
                            add(os.path.join(pf, name))
                except OSError:
                    pass
    return hits


def serial_to_id(serial):
    try:
        port = int(serial.split(":")[1])
    except (IndexError, ValueError, AttributeError):
        return None
    index, offset = divmod(port - 16384 + 16, 32)
    offset -= 16
    return index if 0 <= index < 33 and offset in (-2, -1, 0, 1, 2) else None


class Ipc:
    """手动 LoadLibrary + GetProcAddress，把命中的符号名如实报出来。"""

    def __init__(self, path):
        k32 = ctypes.windll.kernel32
        self._ga = k32.GetProcAddress
        self._ga.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        self._ga.restype = ctypes.c_void_p
        load = k32.LoadLibraryW
        load.argtypes = [ctypes.c_wchar_p]
        load.restype = ctypes.c_void_p
        os.environ.setdefault("PATH", "")
        self.dir = os.path.dirname(path)
        try:
            self._cookie = os.add_dll_directory(self.dir)
        except (AttributeError, OSError):
            self._cookie = None
        self.path = path
        self.handle = load(path) or 0
        self.hit = {}
        self.miss = []
        if self.handle:
            for name in SYMS:
                addr = self._ga(self.handle, name.encode("ascii"))
                if addr:
                    self.hit[name] = addr
                else:
                    self.miss.append(name)

    def call(self, name, restype, argtypes, *args):
        f = ctypes.CFUNCTYPE(restype, *argtypes)(self.hit[name])
        return f(*args)

    def close(self):
        if self.handle:
            free = ctypes.windll.kernel32.FreeLibrary
            free.argtypes = [ctypes.c_void_p]
            free.restype = ctypes.c_int
            free(self.handle)
        if self._cookie is not None:
            try:
                self._cookie.close()
            except Exception:
                pass


def capture(proc, connect_id, w, h):
    buf = (ctypes.c_ubyte * (w * h * 4))()
    wp, hp = ctypes.pointer(ctypes.c_int(w)), ctypes.pointer(ctypes.c_int(h))
    t0 = time.perf_counter()
    ret = proc.call("nemu_capture_display", ctypes.c_int,
                    [ctypes.c_int, ctypes.c_int, ctypes.c_int,
                     ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int), ctypes.c_void_p],
                    connect_id, 0, w * h * 4, wp, hp, ctypes.byref(buf))
    return ret, (time.perf_counter() - t0) * 1000, buf


def save_bmp(path, buf, w, h, flip_y=True):
    """RGBA 缓冲 -> 24 位 BMP（BGR）。BMP 默认自下而上存行，这里一并处理翻转。"""
    row = w * 3
    pad = (4 - row % 4) % 4
    stride = row + pad
    out = bytearray(stride * h)
    raw = bytes(buf)
    for y in range(h):
        src = (h - 1 - y) if flip_y else y
        px = raw[src * w * 4:(src + 1) * w * 4]
        line = bytearray(stride)
        line[0::3] = px[2::4]      # B
        line[1::3] = px[1::4]      # G
        line[2::3] = px[0::4]      # R
        off = (h - 1 - y) * stride      # BMP 行序自下而上
        out[off:off + stride] = line
    size = 54 + len(out)
    header = struct.pack("<2sIHHI IiiHHIIiiII", b"BM", size, 0, 0, 54,
                         40, w, h, 1, 24, 0, len(out), 0, 0, 0, 0)
    with open(path, "wb") as f:
        f.write(header + out)


def main():
    _safe_stdio()
    ap = argparse.ArgumentParser(description="nemu_ipc 截图自检（只读，不注入任何点击）")
    ap.add_argument("--serial", default="127.0.0.1:16384", help="adb serial，用来推 instance_id")
    ap.add_argument("--path", default="", help="MuMu 安装目录（留空则自动找）")
    ap.add_argument("--index", type=int, default=-1, help="强制指定 instance_id（默认由 serial 推）")
    ap.add_argument("--out", default="nemu_ipc_probe.bmp", help="成功时存一张 BMP")
    args = ap.parse_args()

    print("=" * 72)
    print("nemu_ipc 自检   Python %s   %s" % (sys.version.split()[0], sys.platform))
    print("=" * 72)
    if not IS_WINDOWS:
        say("bad", "nemu_ipc 依赖 MuMu 的 Windows dll，当前平台跑不了")
        return 2

    print("\n--- 1) 找安装目录与 dll")
    folders = [os.path.abspath(args.path)] if args.path else guess_installs()
    if not folders:
        say("bad", "没找到任何 MuMu 安装目录，请用 --path 指定（形如 X:\\Program Files\\Netease\\MuMuPlayer-12.0）")
        return 1
    dlls = []
    for f in folders:
        got = find_dlls(f)
        print("  [信息] %s -> %s" % (f, [g[1] for g in got] or "没有 dll"))
        dlls.extend(got)
    if not dlls:
        say("bad", "候选目录里都没有 %s，这是「IPC 不可用」的第一种原因" % DLL_NAME)
        print("  [信息] 已探过的相对位置：nx_main/sdk、nx_device/<每个ROM>/shell/sdk、shell/sdk")
        return 1
    say("ok", "找到 %d 份 dll，最优先的是 %s" % (len(dlls), dlls[0][1]))

    index = args.index if args.index >= 0 else serial_to_id(args.serial)
    print("\n--- 2) 实例号")
    print("  [信息] serial=%s -> instance_id=%s" % (args.serial, index))
    if index is None:
        say("bad", "端口推不出实例号（MuMu 一般是 16384 + 32*编号），已按 0 试；也可以 --index 手动给")
        index = 0

    print("\n--- 3) 逐份 dll 试 connect + 截图")
    for dll, label in dlls:
        root = root_of(dll, label)
        print("\n  ◆ %s   (%d 字节)" % (dll, os.path.getsize(dll)))
        proc = Ipc(dll)
        if not proc.handle:
            err = ctypes.windll.kernel32.GetLastError()
            say("bad", "LoadLibrary 失败（Win32 错误 %d）：多半是 32/64 位不匹配或缺同目录依赖" % err)
            continue
        say("ok", "符号命中 %d 个：%s" % (len(proc.hit), ", ".join(sorted(proc.hit)) or "无"))
        if proc.miss:
            print("  [信息] 这份里没有的符号：%s" % ", ".join(proc.miss))
        if "nemu_connect" not in proc.hit or "nemu_capture_display" not in proc.hit:
            say("bad", "缺 connect / capture_display，这份用不了")
            proc.close()
            continue
        tries = [root, os.path.join(root, "nx_main")]
        dev = os.path.join(root, "nx_device")
        if os.path.isdir(dev):
            tries += [os.path.join(dev, d) for d in sorted(os.listdir(dev), key=_rom_key, reverse=True)]
        connect_id = 0
        used = ""
        for folder in tries:
            if not os.path.isdir(folder):
                continue
            try:
                connect_id = proc.call("nemu_connect", ctypes.c_int, [ctypes.c_wchar_p, ctypes.c_int],
                                       folder, index)
            except Exception as e:
                say("bad", "nemu_connect 抛异常：%s" % e)
                connect_id = 0
            if connect_id > 0:
                used = folder
                break
        if connect_id <= 0:
            say("bad", "nemu_connect 返回 0：模拟器没开、实例号不对（试的是 index=%d），"
                       "或该实例的 adb 端口不是 %s" % (index, args.serial))
            proc.close()
            continue
        say("ok", "connect 成功 connect_id=%d（folder=%s）" % (connect_id, used))
        wp, hp = ctypes.pointer(ctypes.c_int(0)), ctypes.pointer(ctypes.c_int(0))
        try:
            r0 = proc.call("nemu_capture_display", ctypes.c_int,
                           [ctypes.c_int, ctypes.c_int, ctypes.c_int,
                            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int), ctypes.c_void_p],
                           connect_id, 0, 0, wp, hp, None)
        except Exception as e:
            say("bad", "取分辨率抛异常：%s" % e)
            proc.close()
            continue
        w, h = wp.contents.value, hp.contents.value
        print("  [信息] 上报分辨率 %dx%d（取分辨率返回 %d）" % (w, h, r0))
        if w <= 0 or h <= 0 or w > 7680 or h > 4320:
            say("bad", "分辨率非法，capture 用不了")
            proc.close()
            continue
        runs = [capture(proc, connect_id, w, h) for _ in range(5)]
        ret, _ms, buf = runs[-1]
        ms_list = ", ".join("%.1f" % r[1] for r in runs)
        if ret > 0:
            say("bad", "capture 返回 %d（>0 是失败），耗时 %s ms" % (ret, ms_list))
            proc.close()
            continue
        raw = bytes(buf)
        step = max(1, (w * h) // 4000)
        idx = range(0, w * h * 4, step * 4)
        nz = sum(1 for i in idx if raw[i] or raw[i + 1] or raw[i + 2])
        ratio = nz / max(1, len(list(idx)))
        say("ok", "capture 成功 ret=0  耗时 %s ms" % ms_list)
        if ratio < 0.02:
            say("bad", "画面几乎全黑（非黑采样点 %.1f%%）—— 连上了但拿不到内容" % (ratio * 100))
        else:
            say("ok", "画面有内容（非黑采样点 %.1f%%）" % (ratio * 100))
        try:
            save_bmp(args.out, buf, w, h)
            print("  [信息] 已存 %s（按 RGBA + 上下翻解释；若图倒着或红蓝互换请说明，这两处可调）" % args.out)
        except Exception as e:
            print("  [信息] 存图失败（不影响结论）：%s" % e)
        if "nemu_disconnect" in proc.hit:
            try:
                proc.call("nemu_disconnect", ctypes.c_int, [ctypes.c_int], connect_id)
                print("  [信息] 已 nemu_disconnect 归还句柄")
            except Exception as e:
                print("  [信息] nemu_disconnect 失败（不影响结论）：%s" % e)
        proc.close()
        print("\n" + "=" * 72)
        print("结论：这台机器的 nemu_ipc 可用。请把整段输出 + 那张 bmp 一起贴回来。")
        return 0

    print("\n" + "=" * 72)
    print("结论：nemu_ipc 不可用。失败行：%s" % ("；".join(bad_lines) or "见上方"))
    print("请把整段输出贴回来，别只截最后几行。")
    return 1


if __name__ == "__main__":
    sys.exit(main())

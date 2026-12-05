# MuMu12 nemu_ipc DLL 截图模块
# 从 adb_controller.py 提取的独立模块
# 注意：此模块仅在 Windows 上可用（依赖 MuMu 模拟器的 external_renderer_ipc.dll）

import ctypes
import json
import os
import re
import sys

from platform_utils import IS_WINDOWS
from core.debug import woa_debug_log, save_image_safe

# 写死为 0，长期关闭 nemu_ipc_debug 文件夹内截图保存；改为 1 可重新开启
NEMU_IPC_DEBUG = 0

IPC_DLL_NAME = "external_renderer_ipc.dll"

# external_renderer_ipc.dll 在各代 MuMu 里的落点，按新→旧排。2026-10-31 在 MuMu 6.8.8.0
# （安卓 12 与安卓 15 双实例）实测：nx_main/sdk 与 nx_device/15.0 是同一份新构建，
# nx_device/12.0 是上一代构建，三份抓出来的帧逐像素相同；老位置 shell/sdk 已被删掉。
IPC_DLL_MAIN_REL = ("nx_main", "sdk", IPC_DLL_NAME)
IPC_DLL_LEGACY_REL = ("shell", "sdk", IPC_DLL_NAME)
IPC_DLL_ROM_DIR = "nx_device"


def _rom_sort_key(name):
    """nx_device 下的 ROM 目录名排序键：版本号大的在前，读不出数字的垫底。"""
    parts = name.split(".")
    nums = tuple(int(p) for p in parts if p.isdigit())
    return (1, nums) if nums else (0, ())


def find_ipc_dlls(folder):
    """列出 folder 下所有存在的 external_renderer_ipc.dll 绝对路径，新构建在前。"""
    out = []
    for rel in (IPC_DLL_MAIN_REL,):
        fp = os.path.join(folder, *rel)
        if os.path.isfile(fp):
            out.append(fp)
    rom_root = os.path.join(folder, IPC_DLL_ROM_DIR)
    if os.path.isdir(rom_root):
        found = []
        try:
            roms = os.listdir(rom_root)
        except OSError:
            roms = []
        for rom in roms:
            fp = os.path.join(rom_root, rom, "shell", "sdk", IPC_DLL_NAME)
            if os.path.isfile(fp):
                found.append((rom, fp))
        found.sort(key=lambda kv: _rom_sort_key(kv[0]), reverse=True)
        out.extend(fp for _rom, fp in found)
    fp = os.path.join(folder, *IPC_DLL_LEGACY_REL)
    if os.path.isfile(fp):
        out.append(fp)
    return out


def find_ipc_rom_dirs(folder):
    """列出 nx_device 下的 ROM 目录绝对路径，新在前——nemu_connect 要按这些位置试。"""
    rom_root = os.path.join(folder, IPC_DLL_ROM_DIR)
    try:
        roms = os.listdir(rom_root) if os.path.isdir(rom_root) else []
    except OSError:
        return []
    roms.sort(key=_rom_sort_key, reverse=True)
    return [os.path.join(rom_root, r) for r in roms]


class _SafeDLLWrapper:
    """包装 DLL 句柄，手动通过 GetProcAddress 获取函数地址，绕过 Nuitka 的 ctypes 拦截逻辑
    仅在 Windows 上有效。"""
    def __init__(self, handle, path):
        if not IS_WINDOWS:
            raise OSError("nemu_ipc DLL 加载仅支持 Windows 平台")
        self._handle = handle
        self._path = path
        self._funcs = {}

        # 必须显式定义 GetProcAddress 的签名，否则 64位 下默认返回 c_int 会导致地址截断/溢出
        self._get_proc_addr = ctypes.windll.kernel32.GetProcAddress
        self._get_proc_addr.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        self._get_proc_addr.restype = ctypes.c_void_p

    def __getattr__(self, name):
        if name in self._funcs:
            return self._funcs[name]

        # 尝试多种可能的函数名变体
        camel_name = "".join(x.capitalize() for x in name.split("_"))
        parts = name.split("_")

        variants = [
            name.encode('ascii'),                             # nemu_connect
            f"{name}W".encode('ascii'),                        # nemu_connectW
            camel_name.encode('ascii'),                        # NemuConnect
            f"{camel_name}W".encode('ascii'),                  # NemuConnectW
            name.replace("nemu_", "nemu_ipc_").encode('ascii'),# nemu_ipc_connect
            # NemuIpcConnect
            (parts[0].capitalize() + "Ipc" + "".join(p.capitalize() for p in parts[1:])).encode('ascii'),
            name.replace("nemu_", "mumu_").encode('ascii'),   # mumu_connect
            name.replace("nemu_", "mumu_ipc_").encode('ascii'),# mumu_ipc_connect
            ("Renderer" + "".join(p.capitalize() for p in parts[1:])).encode('ascii'), # RendererConnect
            name.replace("nemu_", "").encode('ascii'),        # connect
            f"_{name}".encode('ascii'),                        # _nemu_connect
            f"_{name}@8".encode('ascii')                       # _nemu_connect@8
        ]

        addr = None
        for v in variants:
            addr = self._get_proc_addr(self._handle, v)
            if addr: break

        if not addr:
            raise AttributeError(f"function '{name}' (variants: {variants}) not found in {self._path}")

        class FuncWrapper:
            def __init__(self, addr, name):
                self._addr = addr
                self._name = name
                self.argtypes = None
                self.restype = ctypes.c_int
            def __call__(self, *args):
                types = self.argtypes if self.argtypes is not None else []
                try:
                    f = ctypes.CFUNCTYPE(self.restype, *types)(self._addr)
                    return f(*args)
                except ValueError:
                    f = ctypes.WINFUNCTYPE(self.restype, *types)(self._addr)
                    return f(*args)

        wrapped = FuncWrapper(addr, name)
        self._funcs[name] = wrapped
        return wrapped


def _load_dll_safe(dll_path):
    """从可能包含中文的路径加载 DLL，兼容 ctypes 在非 ASCII 路径下的问题。
    非 Windows 平台直接返回 None。"""
    if not IS_WINDOWS:
        return None
    dll_path = os.path.abspath(dll_path)
    if not os.path.exists(dll_path):
        return None

    handle = None

    # 策略1：直接尝试 ctypes.CDLL
    try:
        dll_dir = os.path.dirname(dll_path)
        if hasattr(os, 'add_dll_directory'):
            try:
                os.add_dll_directory(dll_dir)
            except Exception:
                pass

        lib = ctypes.CDLL(dll_path)
        handle = lib._handle
    except Exception:
        pass

    # 策略2：Nuitka 兼容模式 / 手动 LoadLibraryExW
    if not handle:
        try:
            load_lib = ctypes.windll.kernel32.LoadLibraryExW
            load_lib.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_uint32]
            load_lib.restype = ctypes.c_void_p
            handle = load_lib(dll_path, None, 0x00000008)
        except Exception:
            pass

    # 策略3：回退到 chdir + CDLL
    if not handle:
        dll_dir = os.path.dirname(dll_path)
        dll_name = os.path.basename(dll_path)
        old_cwd = os.getcwd()
        try:
            os.chdir(dll_dir)
            lib = ctypes.CDLL(dll_name)
            handle = lib._handle
        except Exception:
            pass
        finally:
            try:
                os.chdir(old_cwd)
            except OSError:
                pass

    if handle:
        return _SafeDLLWrapper(handle, dll_path)

    return None


class NemuIpcHelper:
    """封装 MuMu12 nemu_ipc 截图逻辑，从 AdbController 中提取。
    通过 self._ctrl 引用父 AdbController 实例以访问 device_serial、adb_path 等。"""

    def __init__(self, controller):
        self._ctrl = controller
        self._lib = None
        self._dll_path = None
        self._connect_id = 0
        self._folder = None
        self._instance_id = None
        self._logged = None  # "ok"/"fail"
        self._pixel_format = None
        self._keepalive_state = None  # "off"/"on"/"unknown"（没读到配置）
        self._diag_lines = []  # 失败时给用户看的排查线索
        self._fail_reason = ""
        self._executor = None
        self._debug_count = 0

    def _notify_folder(self, folder):
        """把识别到的安装目录回报给上层（界面用它回填 mumu_path）。"""
        try:
            if self._ctrl._nemu_folder_callback:
                self._ctrl._nemu_folder_callback(os.path.abspath(folder))
        except Exception:
            pass

    def _log_startup_failure(self, reason):
        """一次性说明为什么没启用 nemu_ipc。

        诊断行一律用 🔬：含 ⚠️/「超时」的日志会被算进防卡死计数（main_adb.py 的
        consecutive_timeout_count），启动期连打几条就可能误触发紧急找回领奖。"""
        if self._logged == "fail":
            return
        self._logged = "fail"
        print(">>> [nemu_ipc] 🔬 未启用 nemu_ipc，回退到 ADB 截图：%s" % reason)
        for line in self._diag_lines[:8]:
            print(">>> [nemu_ipc] 🔬   " + line)
        print(">>> [nemu_ipc] 🔬   探过的 DLL 位置：nx_main/sdk、nx_device/<ROM>/shell/sdk、shell/sdk")
        print(">>> [nemu_ipc] 🔬   MuMu 装在别的目录时，请在配置里填 mumu_path 后重启脚本")
        if self._keepalive_state:
            print(">>> [nemu_ipc] 🔬   保活设置：%s" % self._keepalive_state)

    def find_folder_and_id(self):
        """从 serial 解析 MuMu 安装路径和实例 ID（参考 ALAS NemuIpcImpl.serial_to_id）。
        失败时把探过哪里写进 self._diag_lines / self._fail_reason。仅在 Windows 上可用。"""
        self._diag_lines = []
        self._fail_reason = ""
        if not IS_WINDOWS:
            self._fail_reason = "当前平台不是 Windows"
            return None, None
        serial = self._ctrl.device_serial or ""
        if ":" not in serial:
            self._fail_reason = "设备 serial=%r 不是 ip:port 形式" % serial
            return None, None
        try:
            port = int(serial.split(":")[1])
        except (ValueError, IndexError):
            self._fail_reason = "设备 serial=%r 的端口读不出来" % serial
            return None, None
        index, offset = divmod(port - 16384 + 16, 32)
        offset -= 16
        if not (0 <= index < 33 and offset in (-2, -1, 0, 1, 2)):
            self._fail_reason = ("设备 serial=%s 的端口 %d 不在 MuMu 的 16384+32n 段内，推不出实例号"
                                 % (serial, port))
            return None, None
        self._diag_lines.append("设备 serial=%s → 实例号 %d" % (serial, index))

        # 优先使用手动指定的 MuMu 安装路径
        if self._ctrl.mumu_path:
            folder = os.path.abspath(self._ctrl.mumu_path)
            if not os.path.isdir(folder):
                self._diag_lines.append("配置里的 mumu_path=%s 不存在" % folder)
            elif "MuMuPlayerGlobal" in folder:
                self._diag_lines.append("mumu_path=%s 是国际版（MuMuPlayerGlobal），不做 nemu_ipc" % folder)
            elif find_ipc_dlls(folder):
                self._notify_folder(folder)
                return folder, index
            else:
                self._diag_lines.append("mumu_path=%s 下没有 %s" % (folder, IPC_DLL_NAME))

        try:
            from emulator_discovery import get_mumu_serials_from_vms
        except ImportError:
            get_mumu_serials_from_vms = None
        if get_mumu_serials_from_vms:
            insts = get_mumu_serials_from_vms()
            if insts:
                self._diag_lines.append("vms 里的实例：%s" % "，".join(
                    "%s→%s" % (name, ser) for ser, name, _d in insts[:6]))
            matched = False
            for serial_i, name, emu_dir in insts:
                if serial_i != serial:
                    continue
                matched = True
                if not emu_dir or not os.path.isdir(emu_dir):
                    self._diag_lines.append("实例 %s 的安装目录不存在：%r" % (name, emu_dir))
                    continue
                if "MuMuPlayerGlobal" in emu_dir:
                    self._diag_lines.append("实例 %s 在国际版（MuMuPlayerGlobal）目录，不做 nemu_ipc" % name)
                    continue
                cand_folders = [emu_dir]
                for sub in ("MuMu Player 12", "MuMuPlayer-12.0", "MuMuPlayer12", "MuMu"):
                    p = os.path.join(emu_dir, sub)
                    if os.path.isdir(p):
                        cand_folders.append(p)
                for folder in cand_folders:
                    if find_ipc_dlls(folder):
                        self._notify_folder(folder)
                        return folder, index
                self._diag_lines.append("实例 %s 的目录 %s 下没有 %s" % (name, emu_dir, IPC_DLL_NAME))
            if not matched:
                self._diag_lines.append("vms 里没有 serial=%s 的实例（按端口算应为实例号 %d）"
                                        % (serial, index))
        # 回退2：从当前 ADB 路径推断 MuMu 根目录
        adb_path = self._ctrl.adb_path if self._ctrl.adb_path and os.path.isfile(self._ctrl.adb_path) else None
        if adb_path and "nx_main" in adb_path.replace("\\", "/") and "Netease" in adb_path:
            mumu_root = os.path.dirname(os.path.dirname(os.path.abspath(adb_path)))
            if "MuMuPlayerGlobal" in mumu_root:
                self._diag_lines.append("adb 路径推断出的 %s 是国际版，不做 nemu_ipc" % mumu_root)
            elif os.path.isdir(mumu_root) and find_ipc_dlls(mumu_root):
                self._notify_folder(mumu_root)
                return mumu_root, index
            else:
                self._diag_lines.append("adb 路径推断出的根目录 %s 下没有 %s" % (mumu_root, IPC_DLL_NAME))
        elif adb_path:
            self._diag_lines.append("adb 路径不是 MuMu 自带的：%s" % adb_path)
        # 回退3：扫描 Netease 等目录
        try:
            from emulator_discovery import get_mumu_nemu_folders_for_serial
        except ImportError:
            get_mumu_nemu_folders_for_serial = None
        if get_mumu_nemu_folders_for_serial:
            found = get_mumu_nemu_folders_for_serial(serial)
            if found:
                self._diag_lines.append("按安装目录扫描找到：%s" % "，".join(f for f, _i in found[:4]))
            for folder, idx in found:
                if folder and os.path.isdir(folder) and idx == index:
                    self._notify_folder(folder)
                    return folder, idx
        self._fail_reason = "没有找到含 %s 的 MuMu 安装目录" % IPC_DLL_NAME
        return None, None

    def _capture_stderr(self, func, *args):
        """捕获 DLL 输出的 stderr（参考 ALAS CaptureNemuIpc）"""
        stderr_b = b''
        r = w = None
        try:
            fd_err = sys.stderr.fileno()
        except (ValueError, OSError):
            return stderr_b
        try:
            r, w = os.pipe()
            old_stderr = os.dup(fd_err)
            os.dup2(w, fd_err)
            sys.stderr.flush()
            try:
                func(*args)
            finally:
                os.dup2(old_stderr, fd_err)
                os.close(old_stderr)
                if w is not None:
                    os.close(w)
                    w = None
            chunks = []
            while r is not None:
                try:
                    chunk = os.read(r, 4096)
                    if not chunk:
                        break
                    chunks.append(chunk)
                except (OSError, BlockingIOError):
                    break
            stderr_b = b''.join(chunks)
        except Exception:
            pass
        if r is not None:
            try:
                os.close(r)
            except OSError:
                pass
        if w is not None:
            try:
                os.close(w)
            except OSError:
                pass
        return stderr_b

    def _auto_detect_format(self, arr, height, width):
        """通过与 ADB 截图比对，自动确定 RGBA 或 BGRA"""
        import cv2
        import numpy as np
        do_flip = os.environ.get("NEMU_IPC_FLIP", "1") != "0"
        img_rgba = cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)
        img_bgra = cv2.cvtColor(arr, cv2.COLOR_BGRA2BGR)
        if do_flip:
            img_rgba = cv2.flip(img_rgba, 0)
            img_bgra = cv2.flip(img_bgra, 0)
        adb_img = self._ctrl.get_screenshot(force_method="adb")
        if adb_img is None or adb_img.size == 0:
            self._pixel_format = "rgba"
            return "rgba"
        if adb_img.shape[:2] != (height, width):
            adb_img = cv2.resize(adb_img, (width, height), interpolation=cv2.INTER_LINEAR)
        mse_rgba = np.mean((img_rgba.astype(np.float32) - adb_img.astype(np.float32)) ** 2)
        mse_bgra = np.mean((img_bgra.astype(np.float32) - adb_img.astype(np.float32)) ** 2)
        chosen = "rgba" if mse_rgba <= mse_bgra else "bgra"
        self._pixel_format = chosen
        print(f">>> [nemu_ipc] 已自动检测像素格式: {chosen} (MSE rgba={mse_rgba:.0f} bgra={mse_bgra:.0f})")
        return chosen

    def _debug_save(self, img_bgr, arr_raw, width, height, pixel_fmt, do_flip):
        """调试：保存 nemu_ipc 截图及对比用 ADB 截图"""
        import datetime
        debug_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nemu_ipc_debug")
        try:
            os.makedirs(debug_dir, exist_ok=True)
        except OSError:
            return
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        if self._debug_count >= 5:
            return
        self._debug_count += 1
        try:
            p_nemu = os.path.join(debug_dir, f"nemu_{ts}_fmt{pixel_fmt}_flip{int(do_flip)}.png")
            save_image_safe(p_nemu, img_bgr)
            bgr_mean = img_bgr.mean(axis=(0, 1))
            print(f">>> [nemu_ipc DEBUG] 已保存: {p_nemu}  shape={img_bgr.shape} BGR_mean={bgr_mean.round(1).tolist()}")
            adb_img = self._ctrl.get_screenshot(force_method="adb")
            if adb_img is not None and adb_img.size > 0:
                p_adb = os.path.join(debug_dir, f"adb_{ts}.png")
                save_image_safe(p_adb, adb_img)
                adb_mean = adb_img.mean(axis=(0, 1))
                print(f">>> [nemu_ipc DEBUG] 已保存: {p_adb}  BGR_mean={adb_mean.round(1).tolist()}")
        except Exception as e:
            print(f">>> [nemu_ipc DEBUG] 保存失败: {e}")

    def _keepalive_config_files(self, mumu_root, instance_id):
        """按实例号找保活配置。各代 vms 目录名不同：MuMuPlayer-12.0-0、MuMuPlayer-15.0-1。"""
        vms_dir = os.path.join(mumu_root, "vms")
        out = []
        try:
            names = os.listdir(vms_dir)
        except OSError:
            return out
        for name in names:
            m = re.search(r"-(\d+)$", name)
            if not m or int(m.group(1)) != instance_id:
                continue
            if "MuMu" not in name and "YXArkNights" not in name:
                continue
            cfg = os.path.join(vms_dir, name, "configs", "customer_config.json")
            if os.path.isfile(cfg):
                out.append(cfg)
        # 更老的布局：配置直接挂在 vms 下
        for alt in (os.path.join(vms_dir, "MuMuPlayer-12.0", "configs", "customer_config.json"),
                    os.path.join(vms_dir, "MuMuPlayer-12.0-instance%d" % instance_id,
                                 "configs", "customer_config.json")):
            if os.path.isfile(alt) and alt not in out:
                out.append(alt)
        return out

    def _check_keep_alive(self, mumu_root, instance_id):
        """检查 MuMu 是否开了'后台挂机时保活运行'——开着会截不到图。

        self._keepalive_state 记录读到的情况：off / on / unknown（没读到配置）。"""
        self._keepalive_state = "unknown"
        try:
            for config_file in self._keepalive_config_files(mumu_root, instance_id):
                with open(config_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                keptlive = data.get("customer", {}).get("app_keptlive", False)
                if keptlive is True or str(keptlive).lower() == "true":
                    self._keepalive_state = "on"
                    print("❌ [nemu_ipc] 检测到模拟器开启了'后台挂机时保活运行'，这会导致截图失败。")
                    print(">>> 请在 MuMu 模拟器设置 -> 运行设置 中关闭该选项后重试。")
                    return False
                self._keepalive_state = "off"
                return True
        except Exception:
            pass
        return True

    def get_screenshot(self):
        """MuMu12 nemu_ipc 截图（参考 ALAS nemu_ipc.py）"""
        import cv2
        import numpy as np
        import concurrent.futures
        try:
            if self._lib is None:
                folder, instance_id = self.find_folder_and_id()
                if folder is None or instance_id is None:
                    self._log_startup_failure(self._fail_reason or "未知原因")
                    return None

                if not self._check_keep_alive(folder, instance_id):
                    self._logged = "fail"
                    return None

                dlls = find_ipc_dlls(folder)
                for dll_path in dlls:
                    lib = _load_dll_safe(dll_path)
                    if lib is None:
                        continue
                    try:
                        lib.nemu_connect.argtypes = [ctypes.c_wchar_p, ctypes.c_int]
                        lib.nemu_connect.restype = ctypes.c_int
                        lib.nemu_capture_display.argtypes = [
                            ctypes.c_int, ctypes.c_int, ctypes.c_int,
                            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
                            ctypes.c_void_p
                        ]
                        lib.nemu_capture_display.restype = ctypes.c_int
                    except AttributeError:
                        continue  # 这份 dll 里没有我们要的函数，换下一份
                    self._lib = lib
                    self._dll_path = dll_path
                    self._folder = folder
                    self._instance_id = instance_id
                    print(f">>> [nemu_ipc] 已加载 DLL，dll={os.path.relpath(dll_path, folder)!r}，"
                          f"folder={folder!r}，instance_id={instance_id}")
                    break
                if self._lib is None:
                    self._diag_lines.append(
                        "目录 %s 下发现了 dll，但没有一份能加载并绑定 nemu_connect/nemu_capture_display"
                        % folder)
                    self._log_startup_failure("DLL 加载失败")
                    return None
            if self._connect_id == 0:
                folders_to_try = [os.path.abspath(self._folder)]
                for alt in find_ipc_rom_dirs(self._folder) + [os.path.join(self._folder, "nx_main")]:
                    if os.path.isdir(alt):
                        folders_to_try.append(os.path.abspath(alt))
                connect_id = 0
                last_stderr = b""
                for folder_path in folders_to_try:
                    connect_id = self._lib.nemu_connect(folder_path, self._instance_id)
                    if connect_id > 0:
                        break
                    last_stderr = self._capture_stderr(
                        lambda f=folder_path: self._lib.nemu_connect(f, self._instance_id)
                    )
                if connect_id == 0:
                    err_msg = last_stderr.decode("utf-8", errors="replace").strip() if last_stderr else ""
                    hint = ""
                    if last_stderr:
                        sb = last_stderr
                        if b"error: 1783" in sb or b"error: 1745" in sb:
                            hint = " MuMu12 版本需 >= 3.8.13，请升级模拟器。"
                        elif b"error: 1722" in sb or b"error: 1726" in sb:
                            hint = " 模拟器进程可能已退出，请重启 MuMu。"
                        elif b"cannot find rpc connection" in sb:
                            hint = " 无法找到 RPC 连接，请确认模拟器已启动且保持前台。"
                    if self._logged != "fail":
                        self._logged = "fail"
                        reason = ">>> [nemu_ipc] nemu_connect 失败，回退到 ADB 截图。"
                        reason += hint or " MuMu 5.x 可能与 nemu_ipc 不兼容。"
                        if err_msg:
                            reason += f" stderr: {err_msg[:200]}"
                        print(reason)
                    return None
                self._connect_id = connect_id
                if self._logged != "ok":
                    self._logged = "ok"
                    print(">>> [nemu_ipc] 已启用，仅 MuMu 可用，速度极快")
            if self._executor is None:
                self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
            executor = self._executor
            # 1. 获取分辨率
            w_ptr = ctypes.pointer(ctypes.c_int(0))
            h_ptr = ctypes.pointer(ctypes.c_int(0))
            future = executor.submit(
                self._lib.nemu_capture_display,
                self._connect_id, 0, 0, w_ptr, h_ptr, None
            )
            try:
                ret = future.result(timeout=0.5)
            except concurrent.futures.TimeoutError:
                future.cancel()
                woa_debug_log("nemu_ipc get_resolution timeout")
                return None

            if ret > 0:
                self._connect_id = 0
                return None
            width, height = w_ptr.contents.value, h_ptr.contents.value
            if width <= 0 or height <= 0 or width > 7680 or height > 4320:
                self._connect_id = 0
                return None

            length = width * height * 4
            buf = (ctypes.c_ubyte * length)()
            future = executor.submit(
                self._lib.nemu_capture_display,
                self._connect_id, 0, length, w_ptr, h_ptr, ctypes.byref(buf)
            )
            try:
                ret = future.result(timeout=1.0)
            except concurrent.futures.TimeoutError:
                future.cancel()
                woa_debug_log("nemu_ipc screenshot timeout")
                self._connect_id = 0
                return None

            if ret > 0:
                self._connect_id = 0
                return None
            arr = np.ctypeslib.as_array(buf).reshape((height, width, 4)).copy()
            fmt_env = os.environ.get("NEMU_IPC_PIXEL_FORMAT", "auto").lower()
            if fmt_env in ("rgba", "bgra"):
                pixel_fmt = fmt_env
            elif fmt_env == "auto" and self._pixel_format is not None:
                pixel_fmt = self._pixel_format
            elif fmt_env == "auto":
                pixel_fmt = self._auto_detect_format(arr, height, width)
            else:
                pixel_fmt = "rgba"
            if pixel_fmt == "bgra":
                img = cv2.cvtColor(arr, cv2.COLOR_BGRA2BGR)
            else:
                img = cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)
            do_flip = os.environ.get("NEMU_IPC_FLIP", "1") != "0"
            if do_flip:
                img = cv2.flip(img, 0)
            if NEMU_IPC_DEBUG:
                self._debug_save(img, arr, width, height, pixel_fmt, do_flip)
            return img
        except Exception as e:
            if self._logged != "fail":
                self._logged = "fail"
                print(f">>> [nemu_ipc] 异常: {e}，回退到 ADB 截图")
            return None

    def close(self):
        """清理资源"""
        if self._executor is not None:
            try:
                self._executor.shutdown(wait=False)
            except Exception:
                pass
            self._executor = None
        self._connect_id = 0
        self._lib = None
        self._dll_path = None

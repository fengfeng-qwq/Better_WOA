# -*- coding: utf-8 -*-
"""
WOA AutoBot 调试/日志模块 (重构自 woa_debug.py)
提供调试开关、日志目录、截图保存等工具函数。
"""

import os
import sys
import time


def woa_debug_enabled():
    """WOA_DEBUG=1 时启用调试模式"""
    return os.environ.get("WOA_DEBUG", "").strip().lower() in ("1", "true", "yes")


_runtime_started = False


def woa_debug_set_runtime_started():
    """标记主循环已启动，此后不再输出运行时调试日志"""
    global _runtime_started
    _runtime_started = True


def woa_debug_log(msg):
    """仅在启动阶段输出调试日志，运行中不输出"""
    if not woa_debug_enabled():
        return
    if _runtime_started:
        return
    print(f">>> [WOA_DEBUG] {msg}")


def get_woa_debug_dir():
    """返回 woa_debug 目录路径（开发模式：项目目录；打包后：Application Support）"""
    if getattr(sys, "frozen", False):
        if sys.platform == "darwin":
            base = os.path.join(os.path.expanduser("~"), "Library", "Application Support", "Better_WOA")
        elif sys.platform == "win32":
            base = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Better_WOA")
        else:
            base = os.path.join(os.path.expanduser("~"), ".better_woa")
    else:
        base = os.path.dirname(os.path.abspath(__file__))
        base = os.path.dirname(base)  # 从 core/ 向上到项目根目录
    return os.path.join(base, "woa_debug")


# ─── 图像读写（支持中文路径） ──────────────────────────────
def read_image_safe(path):
    """支持中文路径的图片读取"""
    import cv2
    import numpy as np

    if not os.path.exists(path):
        return None
    try:
        img_array = np.fromfile(path, dtype=np.uint8)
        return cv2.imdecode(img_array, cv2.IMREAD_COLOR)
    except Exception:
        return None


def save_image_safe(path, img):
    """支持中文路径的图片保存"""
    if img is None:
        return False
    try:
        import cv2
        is_success, buffer = cv2.imencode(".png", img)
        if is_success:
            with open(path, "wb") as f:
                f.write(buffer)
            return True
        return False
    except Exception:
        return False


# ─── 调试截图保存 ─────────────────────────────────────────
def _make_debug_dir():
    d = os.path.join(get_woa_debug_dir(), "screenshots")
    os.makedirs(d, exist_ok=True)
    return d


def woa_debug_save_img(img, subdir, prefix):
    """保存调试截图（非运行阶段）"""
    if not woa_debug_enabled() or _runtime_started or img is None:
        return
    try:
        from core.platform import IS_WINDOWS
        d = os.path.join(_make_debug_dir(), subdir)
        os.makedirs(d, exist_ok=True)
        ts = time.time()
        # Windows 文件名不能包含冒号
        if IS_WINDOWS:
            ts_str = time.strftime("%H%M%S") + f"_{int((ts % 1) * 1000):03d}"
        else:
            ts_str = time.strftime("%H:%M:%S") + f".{int((ts % 1) * 1000):03d}"
        name = f"{prefix}_{ts_str}.png"
        save_image_safe(os.path.join(d, name), img)
    except Exception:
        pass


def woa_debug_save_screenshot(img, method):
    """保存截图调试文件"""
    woa_debug_save_img(img, "screenshots", f"sc_{method}")


def woa_debug_save_click_before(img, x, y, method):
    """保存点击前的调试截图"""
    woa_debug_save_img(img, "clicks", f"click_{int(x)}_{int(y)}_{method}")


def woa_debug_save_roi(img, roi_name):
    """保存 ROI 区域调试截图"""
    woa_debug_save_img(img, "roi", roi_name)


# ─── 运行期误判采样（与 WOA_DEBUG 那条启动期守卫互不影响）────────
# 为什么要单独一条：woa_debug_save_img 在 _runtime_started 之后一律不存图，
# 于是"跑动中判错了"的那一类证据一张都留不下来 —— 而恰恰是这类需要数据集。
# 采样只存裁片（273x55 ≈ 3KB，整帧 PNG ≈ 400KB），所以能长期开着。

_sample_lock = None
_sample_bytes_today = None
_sample_day = None
_last_saved_path = None


def runtime_sample_last_path():
    """最近一次 runtime_save_sample 落盘的完整路径（manifest 要记文件名）。"""
    return _last_saved_path


def runtime_sample_enabled():
    """WOA_SAMPLE=1 时启用运行期采样。和 WOA_DEBUG 彼此独立。"""
    return os.environ.get("WOA_SAMPLE", "").strip().lower() in ("1", "true", "yes")


def get_sample_root():
    """样本根目录。约定放在仓库旁边（见 core/paths.py），可用 WOA_SAMPLE_DIR 指到别处。

    刻意**不缓存**：测试会在同一个进程里换 WOA_SAMPLE_DIR 指向临时目录，
    缓存一次就会把第二个用例写到第一个用例的目录里。
    """
    from core import paths
    return paths.samples_dir()


def get_sample_day_dir():
    return os.path.join(get_sample_root(), time.strftime("%Y%m%d"))


def _sample_budget_bytes():
    try:
        mb = float(os.environ.get("WOA_SAMPLE_BUDGET_MB", "").strip() or 200.0)
    except ValueError:
        mb = 200.0
    return int(mb * 1024 * 1024)


def _sample_used_bytes(day_dir):
    """当天已经落盘的字节数。跨天时重新统计，等于自动按天滚动预算。"""
    total = 0
    for root, _dirs, files in os.walk(day_dir):
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(root, fn))
            except OSError:
                pass
    return total


def runtime_save_sample(img, kind, name, max_bytes_per_day=None, event_id=None):
    """存一张运行期样本。返回 'saved' / 'budget_full' / 'disabled' / 'error'。

    绝不静默丢：调用方要能分清"没触发"和"预算满了所以没存"，否则数据集会悄悄
    缺一段，而缺的那段恰好是最贵的高分/低分边界样本。
    """
    global _sample_lock, _sample_bytes_today, _sample_day, _last_saved_path
    if not runtime_sample_enabled() or img is None:
        return "disabled"
    if _sample_lock is None:
        import threading
        _sample_lock = threading.Lock()
    today = time.strftime("%Y%m%d")
    with _sample_lock:
        if _sample_day != today or _sample_bytes_today is None:
            day_dir = get_sample_day_dir()
            _sample_bytes_today = _sample_used_bytes(day_dir)
            _sample_day = today
        budget = (_sample_budget_bytes() if max_bytes_per_day is None
                  else int(max_bytes_per_day))
        if _sample_bytes_today >= budget:
            return "budget_full"
        try:
            d = os.path.join(get_sample_day_dir(), kind)
            os.makedirs(d, exist_ok=True)
            ts = time.time()
            stem = time.strftime("%H%M%S") + "_%03d" % int((ts % 1) * 1000)
            base = name if name.endswith(".png") else "%s_%s.png" % (name, stem)
            if event_id:
                head, _sep, tail = base.partition(".png")
                base = "%s__%s.png" % (head, event_id) + tail
            path = os.path.join(d, base)
            if not save_image_safe(path, img):
                return "error"
            _sample_bytes_today += os.path.getsize(path)
            _last_saved_path = path
            return "saved"
        except Exception:
            return "error"


def runtime_sample_reset():
    """清掉按天累计的预算计数。给测试和换日用。"""
    global _sample_bytes_today, _sample_day
    _sample_bytes_today = None
    _sample_day = None

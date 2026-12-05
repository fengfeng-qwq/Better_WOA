# -*- coding: utf-8 -*-
"""像素与坐标的纯计算件（不碰设备、不读配置，给定数组就算）。

来源：逻辑自 `engine/main_adb.py` 的 `_color_diff` / `_pixel_mean` / `_is_point_red` /
`_scale_to_*` 外提（`main_adb.py` 的 GPL-3 出处见 `THIRD_PARTY_NOTICES.md`）。
改动只有两处：① 把原先挂在 `self` 上的颜色常量改成入参；② `_scale_to_device` 的
设备分辨率由调用方取好再传进来，这里不去碰 adb。判定式与阈值逐字照抄，没改语义。

留在 `main_adb.py` 的那些方法仍然按老路径调 `self._pixel_mean`，所以测试里换掉某个
`self._xxx` 还能照样生效 —— 外提只搬算术，不搬调用缝。
"""


def color_diff(a, b):
    """两个 BGR 三元组的绝对差之和（0..765）。"""
    return sum(abs(int(a[i]) - int(b[i])) for i in range(3))


def within_tolerance(a, b, tol):
    """颜色是否落在容差内。`a`/`b` 任意为空就当不匹配。"""
    if a is None or b is None:
        return False
    return color_diff(a, b) < tol


def pixel_mean(screen, x, y, r=2):
    """取 (x,y) 周边 (2r+1)² 的均值 BGR。单像素会被图标笔画、红色徽标、
    抗锯齿边缘带偏 —— 判"深色=展开 / 亮色=收起"时这一下就够把状态读反。"""
    try:
        h, w = screen.shape[:2]
        if not (0 <= x < w and 0 <= y < h):
            return None
        patch = screen[max(0, y - r):min(h, y + r + 1),
                       max(0, x - r):min(w, x + r + 1)].reshape(-1, 3)
        if patch.size == 0:
            return None
        return tuple(int(v) for v in patch.mean(axis=0))
    except Exception:
        return None


def point_is_red(bgr, red_bgr, green_bgr, gray_bgr, tol=90):
    """检测点是否为红色（需延时）：R 主导，与绿/灰区分。

    三个参照色是调用方的常量（塔台像素判据用），容差 90 与"不比绿/灰更远"这两条
    都是原式照搬。"""
    b, g, r = bgr
    diff_red = color_diff((b, g, r), red_bgr)
    diff_green = color_diff((b, g, r), green_bgr)
    diff_gray = color_diff((b, g, r), gray_bgr)
    return diff_red < tol and diff_red <= diff_green and diff_red <= diff_gray


def scale_to_device(ref_x, ref_y, raw_w, raw_h, ref_w, ref_h):
    """将 1600×900 参考坐标映射到设备物理坐标（绕过 logical→device 二次缩放）。"""
    return int(ref_x * raw_w / ref_w), int(ref_y * raw_h / ref_h)


def scale_to_logical(ref_x, ref_y):
    """保持归一化空间坐标不变（截图已归一化为 1600×900）。"""
    return ref_x, ref_y

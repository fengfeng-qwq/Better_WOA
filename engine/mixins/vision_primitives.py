# -*- coding: utf-8 -*-
"""WoaBot 的 vision_primitives（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

from adb_controller import read_image_safe
from core import REF_HEIGHT
from core import REF_WIDTH
from core import vision
import cv2
import numpy as np
import os
import time


class BotVisionPrimitivesMixin:
    def _color_diff(self, a, b):
        return vision.color_diff(a, b)

    def _pixel_mean(self, screen, x, y, r=2):
        """取 (x,y) 周边 (2r+1)² 的均值 BGR，算术在 core.vision。"""
        return vision.pixel_mean(screen, x, y, r)

    def _is_pixel_light(self, screen, x, y):
        try:
            return vision.within_tolerance(self._pixel_mean(screen, x, y),
                                           self.COLOR_LIGHT, 80)
        except Exception:
            return False

    def _is_pixel_dark(self, screen, x, y):
        try:
            return vision.within_tolerance(self._pixel_mean(screen, x, y),
                                           self.COLOR_DARK, 80)
        except Exception:
            return False

    def _is_point_red(self, b, g, r):
        """检测点是否为红色（需延时），判据在 core.vision.point_is_red。"""
        return vision.point_is_red((b, g, r), self.TOWER_RED_BGR,
                                   self.TOWER_GREEN_BGR, self.TOWER_OFF_COLOR)

    def _validate_template_roi(self, template_name, roi, log_label=""):
        """校验模板尺寸是否适配 ROI，返回 (tpl, tpl_w, tpl_h) 或 (None, 0, 0)。
        模板超过 ROI 时记录警告日志，便于排查匹配失败。
        使用 read_image_safe（np.fromfile+imdecode）替代 cv2.imread，支持中文路径。"""
        tpl_path = self.icon_path + template_name
        if not os.path.exists(tpl_path):
            if log_label:
                self.log(f"🔍 [模板] {log_label}: 文件不存在 {template_name}")
            return None, 0, 0
        tpl = read_image_safe(tpl_path)
        if tpl is None:
            if log_label:
                self.log(f"🔍 [模板] {log_label}: 无法读取 {template_name}")
            return None, 0, 0
        th, tw = tpl.shape[:2]
        x, y, rw, rh = roi
        rw = int(rw); rh = int(rh)
        if rw < tw or rh < th:
            if log_label:
                self.log(f"🔍 [模板] {log_label}: ROI({rw}×{rh}) < 模板({tw}×{th})，将无法匹配！")
            return None, tw, th
        return tpl, tw, th

    def _match_template_score(self, screen, template_name, roi):
        import cv2
        tpl, tw, th = self._validate_template_roi(template_name, roi, log_label=template_name)
        if tpl is None:
            return None
        x, y, w, h = roi
        x = max(0, int(x)); y = max(0, int(y))
        if y + h > screen.shape[0] or x + w > screen.shape[1]:
            return None
        search = screen[y:y + h, x:x + w]
        if search.shape[0] < tpl.shape[0] or search.shape[1] < tpl.shape[1]:
            self.log(f"🔍 [模板] {template_name}: 截图ROI({search.shape[1]}×{search.shape[0]}) < 模板({tw}×{th})，边界裁剪导致无法匹配")
            return None
        try:
            res = cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, _ = cv2.minMaxLoc(res)
            return float(max_val)
        except Exception:
            return None

    def _probe_template_score(self, image_name):
        """截一帧新图，报某个模板的最高分与中心（不管过没过阈值）。

        存在的理由：切换失败原先只留一句"没点到"，是模板不认还是菜单没开，
        两者处置完全不同，光看文字分不出来。"""
        screen = self.adb.get_screenshot()
        if screen is None:
            return None, None
        path = self.icon_path + image_name
        roi = self.ICON_ROIS.get(image_name)
        if roi:
            x, y, w, h = roi
            if y + h <= screen.shape[0] and x + w <= screen.shape[1]:
                screen = screen[y:y + h, x:x + w]
        score, center = self.adb.locate_image_scored(path, confidence=0.0, screen_image=screen)
        if score is None or center is None:
            return None, None
        return float(score), center

    def _fast_locate_all(self, screen_roi, template_name, confidence=0.8):
        """快速多目标模板匹配，支持自适应阈值回退以应对低对比度场景。
        
        策略：
        1. 主阈值 = max(confidence - 0.03, 0.65)，略低于调用方置信度以容忍轻微形变
        2. 无匹配时使用回退阈值 = max(confidence - 0.08, 0.62) 二次尝试
        3. 8px 网格桶去重，避免相邻重复命中，兼顾分辨率与去重效果
        """
        if template_name not in self.task_templates:
            return []

        template = self.task_templates[template_name]
        if template is None:
            return []

        try:
            res = cv2.matchTemplate(screen_roi, template, cv2.TM_CCOEFF_NORMED)
        except Exception:
            return []

        h, w = template.shape[:2]

        # 主阈值：略微宽松以容忍游戏画面轻微变化
        primary_conf = max(confidence - 0.03, 0.65)
        ys, xs = np.where(res >= primary_conf)

        # 自适应回退：主阈值无结果时，放宽到更低阈值再试一次
        if len(xs) == 0:
            fallback_conf = max(confidence - 0.08, 0.62)
            if fallback_conf < primary_conf:
                ys, xs = np.where(res >= fallback_conf)

        if len(xs) == 0:
            return []

        # 8px 网格桶聚合重复命中，保留每个桶内最高分
        bucket_size = 8
        best_by_bucket = {}
        for x, y in zip(xs, ys):
            key = (int(x) // bucket_size, int(y) // bucket_size)
            score = float(res[y, x])
            old = best_by_bucket.get(key)
            if old is None or score > old['score']:
                best_by_bucket[key] = {
                    'box': (int(x), int(y), w, h),
                    'center': (int(x) + w // 2, int(y) + h // 2),
                    'score': score,
                }
        return list(best_by_bucket.values())

    def _locate_on_screen(self, image_name, screen, confidence=0.8, region=None):
        if screen is None:
            return None
        if region is None:
            return self.adb.locate_image(self.icon_path + image_name, confidence=confidence, screen_image=screen)
        x, y, w, h = region
        x = max(0, int(x))
        y = max(0, int(y))
        roi = screen[y:y + h, x:x + w]
        result = self.adb.locate_image(self.icon_path + image_name, confidence=confidence, screen_image=roi)
        if result:
            return result[0] + x, result[1] + y
        return None

    def _batch_locate_on_screen(self, screen, specs):
        """在同一帧内做多图匹配，降低重复截图与重复匹配开销。"""
        if screen is None:
            return {key: None for key, _, _, _ in specs}
        results = {}
        for key, image_name, confidence, region in specs:
            results[key] = self._locate_on_screen(image_name, screen, confidence=confidence, region=region)
        return results

    def safe_locate(self, image_name, confidence=0.8, region=None):
        self._check_running()
        if self.adb is None:
            return None
        if region is None:
            return self.adb.locate_image(self.icon_path + image_name, confidence=confidence)
        screen = self.adb.get_screenshot_cached(max_age_ms=40)
        if screen is None: return None
        x, y, w, h = region
        x = max(0, int(x))
        y = max(0, int(y))
        if y + h > screen.shape[0] or x + w > screen.shape[1]:
            return None
        search_img = screen[y:y + h, x:x + w]
        result = self.adb.locate_image(self.icon_path + image_name, confidence=confidence, screen_image=search_img)
        if result:
            return (result[0] + x, result[1] + y)
        return None

    def find_and_click(self, image_name, confidence=0.78, wait=0.35, random_offset=10,
                       screen=None):
        self._check_running()
        # screen 由调用方给的情况：一张帧要连着搜好几张模板（菜单文案有两种），
        # 不传进来就会每换一张模板多截一帧。
        if screen is None:
            screen = self.adb.get_screenshot_cached(max_age_ms=40)
        if screen is None: return False
        search_img = screen
        offset_x, offset_y = 0, 0
        if image_name in self.ICON_ROIS:
            roi = self.ICON_ROIS[image_name]
            x, y, w, h = roi
            if y + h <= screen.shape[0] and x + w <= screen.shape[1]:
                search_img = screen[y:y + h, x:x + w]
                offset_x, offset_y = x, y
        result = self.adb.locate_image(self.icon_path + image_name, confidence=confidence, screen_image=search_img)
        if result:
            self._check_running()
            real_x = result[0] + offset_x
            real_y = result[1] + offset_y
            self.adb.click(real_x, real_y, random_offset=random_offset)
            self.sleep(wait)
            return True
        return False

    def wait_and_click(self, image_name, timeout=3.0, click_wait=0.2, confidence=0.8, random_offset=5):
        self._check_running()
        start_time = time.time()
        use_roi = False
        roi_x, roi_y, roi_w, roi_h = 0, 0, 0, 0
        if image_name in self.ICON_ROIS:
            use_roi = True
            roi_x, roi_y, roi_w, roi_h = self.ICON_ROIS[image_name]

        # 实时识图：使用缓存截图 + 更快的轮询间隔 (60ms)
        poll_interval = 0.06
        while time.time() - start_time < timeout:
            self._check_running()
            screen = self.adb.get_screenshot_cached(max_age_ms=50)
            if screen is None:
                time.sleep(poll_interval)
                continue
            if use_roi:
                if roi_y + roi_h > screen.shape[0] or roi_x + roi_w > screen.shape[1]:
                    time.sleep(poll_interval)
                    continue
                search_img = screen[roi_y:roi_y + roi_h, roi_x:roi_x + roi_w]
                offset_x, offset_y = roi_x, roi_y
            else:
                search_img = screen
                offset_x, offset_y = 0, 0

            result = self.adb.locate_image(self.icon_path + image_name, confidence=confidence, screen_image=search_img)
            if result:
                self._check_running()
                real_x = result[0] + offset_x
                real_y = result[1] + offset_y
                self.adb.click(real_x, real_y, random_offset=random_offset)
                if click_wait > 0: self.sleep(click_wait)
                return True
            time.sleep(poll_interval)
        return False

    def _wait_for_template(self, template_name, region, timeout_sec, threshold=0.8):
        """轮询截图等待模板出现，返回命中位置 (x, y)；超时返回 None。"""
        t0 = time.time()
        while time.time() - t0 < timeout_sec:
            if not self.running or self.paused:
                return None
            screen = self.adb.get_screenshot_cached(max_age_ms=200)
            if screen is not None:
                pos = self._locate_on_screen(template_name, screen, confidence=threshold, region=region)
                if pos:
                    return pos
            time.sleep(1.0)
        return None

    def _click_and_wait_next(self, click_tpl, click_region, next_tpl, next_region,
                             next_threshold=0.8, max_clicks=5, per_wait=15, log_name=""):
        """点击按钮并等待下一页锚点出现；冷启动后游戏可能吞掉前几次点击，未出现则重点击。"""
        for attempt in range(1, max_clicks + 1):
            if not self.running or self.paused:
                return False
            screen = self.adb.get_screenshot_cached(max_age_ms=200)
            pos = None
            if screen is not None:
                pos = self._locate_on_screen(click_tpl, screen, confidence=0.8, region=click_region)
            if pos:
                if attempt > 1:
                    self.log(f"🔄 [自动重启] {log_name}第 {attempt} 次点击...")
                self.adb.click(pos[0], pos[1], random_offset=4)
            else:
                self.log(f"🚨 [自动重启] 未找到按钮 {click_tpl}（第 {attempt}/{max_clicks} 次）")
            t0 = time.time()
            while time.time() - t0 < per_wait:
                if not self.running or self.paused:
                    return False
                s = self.adb.get_screenshot_cached(max_age_ms=200)
                if s is not None and self._locate_on_screen(next_tpl, s, confidence=next_threshold, region=next_region):
                    return True
                time.sleep(1.0)
        self.log(f"🚨 [自动重启] {max_clicks} 次点击后仍未等到下一页锚点")
        return False

    def _reliable_click(self, x, y):
        """run_cmd 直连点击（逻辑坐标），绕开可能静默失效的长连接通道。"""
        dx, dy = self.adb._logical_to_device_point(int(x), int(y))
        self.adb.run_cmd(["shell", "input", "tap", str(dx), str(dy)], timeout=10)

    def _iter_region_fallbacks(self, region, pad_x=0, pad_y=0):
        x, y, w, h = region
        candidates = [region]
        if pad_x > 0 or pad_y > 0:
            candidates.extend([
                (x - pad_x, y - pad_y, w + pad_x * 2, h + pad_y * 2),
                (x - pad_x, y, w + pad_x * 2, h),
                (x, y - pad_y, w, h + pad_y * 2),
                (x + pad_x // 2, y, w, h),
                (x - pad_x // 2, y, w, h),
            ])
        unique = []
        for candidate in candidates:
            if candidate not in unique:
                unique.append(candidate)
        return unique

    # ─── 分辨率自适应工具 ────────────────────────────────
    def _get_raw_resolution(self):
        """获取设备实际分辨率 (宽, 高)，无数据时回退到 1600×900。"""
        if self.adb is None:
            return REF_WIDTH, REF_HEIGHT
        rw = int(getattr(self.adb, '_raw_screen_w', 0) or REF_WIDTH)
        rh = int(getattr(self.adb, '_raw_screen_h', 0) or REF_HEIGHT)
        return rw, rh

    def _scale_to_device(self, ref_x, ref_y):
        """将 1600×900 参考坐标映射到设备物理坐标（绕过 logical→device 二次缩放）。"""
        rw, rh = self._get_raw_resolution()
        return vision.scale_to_device(ref_x, ref_y, rw, rh, REF_WIDTH, REF_HEIGHT)

    def _scale_to_logical(self, ref_x, ref_y):
        """保持归一化空间坐标不变（截图已归一化为 1600×900）。"""
        return vision.scale_to_logical(ref_x, ref_y)

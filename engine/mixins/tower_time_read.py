# -*- coding: utf-8 -*-
"""WoaBot 的 tower_time_read（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

from core import tower_text
from core.staff_decider import CONF_THRESHOLD
import time


class BotTowerTimeReadMixin:
    def _tower_crop(self, screen, slot):
        """塔台某槽的 ONNX crop：主区外扩 x+8 / y+4。判定与对账共用同一块才比得公平。"""
        x, y, w, h = self.TOWER_TIME_REGIONS[slot]
        crop = screen[max(0, y - 4):y + h + 4, max(0, x - 8):x + w + 8]
        return crop if getattr(crop, "size", 0) else None

    def _tower_onnx_read(self, screen, slot):
        """塔台倒计时的 ONNX 单读。

        返回 (秒数, conf, 原始串, crop)；模型不在、裁片为空、串解析不出都交回
        (None, 0.0, "", None)。"""
        crop = self._tower_crop(screen, slot)
        if crop is None:
            return None, 0.0, "", None
        text, conf = self.textocr.read(crop)
        secs = self.ocr.parse_tower_time(text) if text else None
        return secs, conf, text or "", crop

    @staticmethod
    def _tower_time_marked(text):
        """串里有没有小时/分钟标记，判据在 core.tower_text。"""
        return tower_text.tower_time_marked(text)

    def _read_delay_duration(self, frame):
        """滑条上「持续时间」的读数：ONNX 高置信且带分钟位优先，模板兜底。

        与塔台倒计时同一套两道闸（conf≥0.85 + 串里有 h/m）：这一处判错的方向是
        "以为已经滑到位了"，比慢半拍贵得多，所以无分钟位的形状照旧让模板再读一遍。
        返回 (秒数, 采用的原始串)。每次续延只读一次，所以不另设缓存。"""
        if frame is not None and self.textocr.available() is not False:
            text, conf = self.textocr.read_text(frame, self.DELAY_DURATION_OCR_REGION, pad=6)
            secs = self.ocr.parse_tower_time(text) if text else None
            if secs is not None and conf >= CONF_THRESHOLD and self._tower_time_marked(text):
                return secs, text or ""
        text = self.ocr.recognize_number(self.DELAY_DURATION_OCR_REGION, mode='task',
                                         screen_image=frame)
        return (self.ocr.parse_tower_time(text) if text else None), (text or "")

    def _tower_ladder_read(self, region, fast, deadline, screen):
        """原来那套模板阶梯：候选逐个读，取更大值。返回 (秒数, 读到的原始串集合)。"""
        best_secs = None
        raws = set()
        candidates = list(self._iter_region_fallbacks(region, pad_x=(8 if fast else 12), pad_y=4))
        if fast:
            candidates = candidates[:2]
        for candidate in candidates:
            if deadline is not None and time.time() >= deadline:
                break
            text = self.ocr.recognize_number(candidate, mode='task', screen_image=screen)
            if text:
                raws.add(text)
            secs = self.ocr.parse_tower_time(text)
            if secs is None:
                continue
            # 取更大值可减少 OCR 漏位把 8m35s 误读成 35s 的情况。
            if best_secs is None or secs > best_secs:
                best_secs = secs
        return best_secs, raws

    def _tower_shadow(self, screen, slot, tmpl_secs, deadline=None, onnx=None):
        """兜底那一路的双读对账：ONNX 与模板同框比一次，**不参与判定**。

        2026-11-01 起只在阶梯兜底时被叫到（ONNX 直采那一路没有比较对象）。与地勤双跑
        同一套口径：不一致与单边读出都要留现场（存精确裁片 + 上下文图），不然"该不该
        切"就只能靠嘴。诊断行一律 🔬/📊 —— 告警符和"超"字样的词会喂防卡死计数。

        `onnx=(文本, conf, 秒数, crop)` 由调用方把刚读过的那份递进来：同一帧同一块
        crop，没有再读一遍的必要。不递就自己读一次（老调用方照旧）。
        """
        if screen is None or not getattr(screen, "shape", None) or len(screen.shape) < 2:
            return
        if deadline is not None and time.time() >= deadline:
            return
        if onnx is not None:
            text, conf, secs, crop = onnx
            ms = 0.0
            if crop is None:
                return
        else:
            if self.textocr.available() is False:
                return
            crop = self._tower_crop(screen, slot)
            if crop is None:
                return
            t0 = time.time()
            text, conf = self.textocr.read(crop)
            ms = (time.time() - t0) * 1000
            secs = self.ocr.parse_tower_time(text) if text else None
        s = self._tower_shadow_st
        s["n"] += 1
        s["ms"] += ms
        if tmpl_secs is not None and secs is not None:
            if tmpl_secs == secs:
                s["agree"] += 1
            else:
                s["diff"] += 1
                self.log("🔬 [塔台影子] 槽%d 模板=%ss onnx=%ss(文本%r conf%.2f) 不一致"
                         % (slot + 1, tmpl_secs, secs, text, conf))
                self._save_ocr_fail_crop("塔台", crop, text, conf, tmpl_secs,
                                         force=True, frame=screen,
                                         region=self.TOWER_TIME_REGIONS[slot])
        elif tmpl_secs is None and secs is not None:
            s["onnx_only"] += 1
            self.log("🔬 [塔台影子] 槽%d 模板没读出，onnx 读出 %ss（文本%r conf%.2f）"
                     % (slot + 1, secs, text, conf))
        elif tmpl_secs is not None:
            s["tmpl_only"] += 1
            self.log("🔬 [塔台影子] 槽%d onnx 没读出（模板=%ss 文本%r conf%.2f）"
                     % (slot + 1, tmpl_secs, text, conf))
            self._save_ocr_fail_crop("塔台", crop, text, conf, tmpl_secs,
                                     frame=screen, region=self.TOWER_TIME_REGIONS[slot])
        else:
            s["both_none"] += 1
        if s["n"] % 20 == 0:
            self.log("📊 [塔台影子] %d 槽：一致 %d 不一致 %d 只有模板 %d 只有onnx %d "
                     "都读不出 %d｜均耗时 %.0fms"
                     % (s["n"], s["agree"], s["diff"], s["tmpl_only"],
                        s["onnx_only"], s["both_none"], s["ms"] / s["n"]))

    def _read_tower_times(self, open_menu=True, fast=False, budget_start=None, budget_sec=None):
        """OCR 读取四个控制器的倒计时，返回 [秒数, ...] 列表（读取失败的为 None）
        open_menu=True 时智能判断是否需要关窗再打开塔台菜单；False 时假设菜单已打开。
        注意：此方法不关闭菜单，由调用方负责。"""
        def _budget_exhausted(guard=0.0):
            if budget_start is None or budget_sec is None:
                return False
            return (time.time() - budget_start) >= max(0.0, budget_sec - guard)

        if open_menu:
            # 快速模式下尽量避免关窗，优先直接尝试打开塔台菜单。
            if not fast:
                if self._is_tower_icon_visible():
                    self.log("🗼 [塔台] 塔台图标可见，直接打开菜单...")
                else:
                    self.log("🗼 [塔台] 塔台图标不可见，先关闭窗口...")
                    self.close_window()
                    self.sleep(0.25)
            if not self._open_tower_menu(fast=fast, budget_start=budget_start, budget_sec=budget_sec):
                return [None, None, None, None]
        else:
            if not fast:
                self.log("🗼 [塔台] 菜单已打开，直接读取...")
        times = [None, None, None, None]
        raw_by_slot = [set() for _ in range(4)]
        passes = 1 if fast else 2
        deadline = (budget_start + budget_sec - 0.15) \
            if (budget_start is not None and budget_sec is not None) else None
        # 这一步会独占主循环十几秒且中间没有输出，不报一声容易被当成卡死
        ocr_start = time.time()
        self.log("🗼 [塔台] 正在 OCR 识别 4 个控制器的倒计时，约需 5-15 秒，请稍候…")
        for _ in range(passes):
            if _budget_exhausted(guard=0.2):
                break
            screen = self.adb.get_screenshot()
            if screen is None:
                self.log("🗼 [塔台] ⚠️ 截图失败，无法读取控制器时间")
                continue
            new_times, new_raw = self._measure_tower_times(screen, fast=fast, deadline=deadline)
            for i in range(4):
                raw_by_slot[i] |= new_raw[i]
                if new_times[i] is not None and (times[i] is None or new_times[i] > times[i]):
                    times[i] = new_times[i]
            if all(v is not None for v in times):
                break
            if not fast:
                self.sleep(0.12)
            else:
                self.sleep(0.03)

        if not fast:
            for i in range(4):
                if times[i] is not None:
                    self.log(f"   塔台控制器 {i+1}: {times[i]}s")
                else:
                    raw_preview = ", ".join(sorted(raw_by_slot[i])) if raw_by_slot[i] else "无"
                    self.log(f"   塔台控制器 {i+1}: 无有效数字 (raw={raw_preview})")
        spent = time.time() - ocr_start
        got = [t for t in times if t is not None and t > 0]
        if got:
            # 记下这次实测值：红灯路径不再前读，靠它推算续延基线
            self._tower_last_remaining = min(got)
            self._tower_last_remaining_ts = time.time()
        self.log("🗼 [塔台] 倒计时 OCR 完成，读到 %d/4，用时 %.1fs"
                 % (len(got), spent))
        return times

    def _read_tower_times_fast(self):
        """读一次四个控制器的倒计时（菜单需已打开）。"""
        return self._read_tower_times(open_menu=False, fast=True,
                                      budget_start=time.time(),
                                      budget_sec=self.TOWER_READ_MAX_SEC)

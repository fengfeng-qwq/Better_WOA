# -*- coding: utf-8 -*-
"""WoaBot 的 delay_slider（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

import cv2
import numpy as np
import time


class BotDelaySliderMixin:
    def _find_tower_action_button(self, screen):
        """定位「全部激活」面板底部的黄色动作按钮，返回逻辑坐标 (x, y)；找不到返回 None。

        按钮文字随塔台状态变化（未激活时是「激活」，已激活时是「延长」），位置还会随档位
        左右移动（10 分钟档右侧多一个「观看广告」按钮会把动作按钮挤到左边），
        所以按黄色实心连通块来找，而不是模板或固定坐标。
        """
        if screen is None:
            return None
        x0, y0, w, h = self.TOWER_ACTION_BAND
        zone = screen[y0:y0 + h, x0:x0 + w]
        if zone.size == 0 or zone.ndim != 3:
            return None
        b = zone[:, :, 0].astype(int)
        g = zone[:, :, 1].astype(int)
        r = zone[:, :, 2].astype(int)
        mask = (((r > 170) & (g > 120) & (b < 120) & ((g - b) > 60))).astype(np.uint8)
        num, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
        best_area, best_box = 0, None
        for i in range(1, num):
            area = int(stats[i, cv2.CC_STAT_AREA])
            bw, bh = int(stats[i, cv2.CC_STAT_WIDTH]), int(stats[i, cv2.CC_STAT_HEIGHT])
            if area <= best_area or area < self.TOWER_ACTION_MIN_AREA or bh < 20:
                continue
            best_area = area
            best_box = (int(stats[i, cv2.CC_STAT_LEFT]), int(stats[i, cv2.CC_STAT_TOP]), bw, bh)
        if best_box is None:
            return None
        bx, by, bw, bh = best_box
        return x0 + bx + bw // 2, y0 + by + bh // 2

    def _find_slider_knob(self):
        """在持续时间滑条 ROI 内找绿色滑钮，返回逻辑坐标 (x, y)；找不到返回 (None, None)。"""
        import numpy as np
        screen = self.adb.get_screenshot()
        if screen is None:
            return None, None
        x0, y0, w, h = self.DELAY_SLIDER_KNOB_ROI
        zone = screen[y0:y0 + h, x0:x0 + w]
        g, r, b = zone[:, :, 1].astype(int), zone[:, :, 2].astype(int), zone[:, :, 0].astype(int)
        ys, xs = ((g > 140) & (g > r * 1.2) & (g > b * 1.2)).nonzero()
        if len(ys) < 20:
            return None, None
        return x0 + int(xs.mean()), y0 + int(ys.mean())

    def _set_delay_slider(self, minutes):
        """把持续时间滑条拖到 minutes 分钟（游戏物理上限 120 分钟，超过按上限处理）。

        慢拖 1200ms（快滑会被滑条弹回），OCR 读「持续时间」校验，
        偏差超一档自动微调一次；仍失败则按游戏滑条记忆档延长（仅日志提示）。
        返回 True 表示滑条已定位到目标档位。"""
        minutes = max(10, min(120, int(minutes)))
        x_left, x_right = self.DELAY_SLIDER_TRACK_X
        y = self.DELAY_SLIDER_Y
        target_x = int(x_left + (minutes - 10) / 110.0 * (x_right - x_left))
        tdx, tdy = self.adb._logical_to_device_point(target_x, y)
        for attempt in (1, 2):
            kx, ky = self._find_slider_knob()
            if kx is None:
                self.log("   🗼 ⚠️ 未找到持续时间滑条绿钮，按游戏记忆档延长")
                return False
            start = max(x_left, min(x_right, kx))
            sdx, sdy = self.adb._logical_to_device_point(start, ky)
            self.adb.run_cmd(["shell", "input", "swipe",
                              str(sdx), str(sdy), str(tdx), str(tdy), "1200"], timeout=10)
            self.sleep(0.8)
            secs, dtext = self._read_delay_duration(self.adb.get_screenshot())
            if secs is not None and abs(secs - minutes * 60) <= 300:
                self.log(f"   🗼 持续时间已设为 {minutes} 分钟")
                return True
            if attempt == 1:
                self.log("   🗼 滑条校验偏差 (期望 %dm, 实际 %ss 读到%r)，微调重试..."
                         % (minutes, secs, dtext))
            else:
                self.log(f"   🗼 ⚠️ 滑条未能定位到 {minutes}m，按游戏记忆档延长")
        return False

    def _do_delay_all(self, target_minutes=None):
        """点击「全部激活」按钮并确认延时弹窗。返回 True/False。
        流程：全部激活 → 一次确认(delay/delay_1「延长」) → 二次确认(yes.png「是」)。
        target_minutes：续延间隔（分钟），>0 时点「延长」前先把持续时间滑条拖到该档位。
        所有关键点击走 run_cmd 直连（长连接通道会静默吞点击），且「延长」点击带
        「校验是弹窗出现、未出现则重点」循环；二次确认必须看到过「是」并确认其消失
        才算成功，杜绝弹窗从未出现也误判成功的假阳性。"""
        self.log("   🗼 点击「全部激活」按钮")
        bx, by = self.TOWER_DELAY_ALL_BTN
        self._reliable_click(bx, by)
        self.sleep(0.5)

        # ── 第一阶段：等「延长」弹窗出现 → 拖滑条 → 点「延长」→ 等「是」弹窗出现 ──
        t0 = time.time()
        first_ok = False
        extend_clicks = 0
        while time.time() - t0 < 15.0 and extend_clicks < 3:
            self._check_running()
            screen = self.adb.get_screenshot()
            if screen is None:
                self.sleep(0.2)
                continue
            if self._locate_on_screen('yes.png', screen, confidence=0.75):
                first_ok = True  # 「是」弹窗已出现，直接进第二阶段
                break
            pos = None
            for btn in ('delay.png', 'delay_1.png'):
                pos = self._locate_on_screen(btn, screen, confidence=0.75)
                if pos:
                    break
            if not pos:
                # 塔台未激活时面板上没有「延长」按钮，只有一个黄色「激活」按钮
                pos = self._find_tower_action_button(screen)
                if pos:
                    self.log("   🗼 未找到「延长」按钮，改点黄色动作按钮（塔台应为未激活）")
            if pos:
                if target_minutes:
                    self._set_delay_slider(target_minutes)
                extend_clicks += 1
                self.log(f"   🗼 点击「延长」（第 {extend_clicks}/3 次）")
                self._reliable_click(pos[0], pos[1])
                wt = time.time()
                while time.time() - wt < 2.5:
                    self._check_running()
                    screen = self.adb.get_screenshot()
                    if screen is not None and self._locate_on_screen('yes.png', screen, confidence=0.75):
                        first_ok = True
                        break
                    self.sleep(0.2)
                if first_ok:
                    break
            self.sleep(0.2)
        if not first_ok:
            self.log("   🗼 ⚠️ 一次确认弹窗未出现/延长未生效")
            return False

        # ── 第二阶段：二次确认（yes.png「是」）——看到过并确认消失才算成功 ──
        self.sleep(0.4)
        t1 = time.time()
        second_ok = False
        yes_seen = False
        while time.time() - t1 < 6.0:
            self._check_running()
            screen = self.adb.get_screenshot()
            if screen is None:
                self.sleep(0.2)
                continue
            yes_pos = self._locate_on_screen('yes.png', screen, confidence=0.75)
            if yes_pos:
                yes_seen = True
                self.log("   🗼 点击二次确认 (yes.png)")
                self._reliable_click(yes_pos[0], yes_pos[1])
                self.sleep(0.5)
                verify = self.adb.get_screenshot()
                if verify is not None and not self._locate_on_screen('yes.png', verify, confidence=0.75):
                    second_ok = True
                    break
            self.sleep(0.25)

        if second_ok:
            self.log("   🗼 ✅ 二次确认完成")
            return True

        # ── 兜底：确实看到过「是」且所有弹窗已自行消失，才视为成功 ──
        screen = self.adb.get_screenshot()
        if yes_seen and screen is not None:
            has_popup = any(self._locate_on_screen(btn, screen, confidence=0.75)
                            for btn in ('delay.png', 'delay_1.png', 'yes.png'))
            if not has_popup:
                self.log("   🗼 ℹ️ 确认弹窗已自行消失，视为成功")
                return True

        self.log("   🗼 ⚠️ 二次确认超时")
        return False

    def _delay_grew(self, pre_times, post_times):
        """比较续延前后：任意控制器倒计时变长即 True，读得出且都没变长 False，
        两边都读不出 None（无法判断）。

        刻意不限定在"已知活跃槽位"上：误判成失败会触发重点「全部激活」，可能重复花
        银币；误判成成功只是少重试一次，下一轮还会按实测剩余重新排程。宁可宽松。"""
        comparable = False
        for i in range(4):
            before, after = pre_times[i], post_times[i]
            if after is None or after <= 0:
                continue
            if before is None or before <= 0:
                # 原本读不到数字（塔台未激活）：能读到正数就是开起来了
                self.log(f"🗼 OCR验证: 控制器{i+1} 无→{after}s ✅")
                return True
            comparable = True
            if after > before:
                self.log(f"🗼 OCR验证: 控制器{i+1} {before}s→{after}s ✅")
                return True
        return False if comparable else None

    def _read_and_check_delay(self, pre_times):
        """等一帧后读倒计时并与基线比较，返回 (是否已上账, 读到的时间列表)。"""
        self.sleep(0.6)
        post_times = self._read_tower_times_fast()
        return self._delay_grew(pre_times, post_times) is True, post_times

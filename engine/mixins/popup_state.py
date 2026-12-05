# -*- coding: utf-8 -*-
"""WoaBot 的 popup_state（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

import cv2
import time


class BotPopupStateMixin:
    def _reward_overlay_present(self, screen):
        """中间领奖区里是否压着领奖按钮 —— 用来把"盖住屏幕中央的结算弹窗"
        从"主界面"里分出来。

        只认 get_award_1..4 这四个领奖图标，不用 REWARD_FLOW_BUTTONS 全集：
        那里面 push_back / taxi_to_runway / start_general 是**飞机动作按钮**，
        正常主界面上也会出现，拿它们判弹窗会把正常界面误判成弹窗。
        实测分离度很干净：这张弹窗截图上四个图标 ROI 内 0.73~0.94，
        同一批图标在没有弹窗的实时画面 ROI 内只有 0.19~0.24。
        阈值取 0.65，与 _periodic_15s_check 的兜底扫描一致。
        """
        rx, ry, rw, rh = self.REGION_REWARD_RECOVERY
        h, w = screen.shape[:2]
        if ry + rh > h or rx + rw > w:
            return False
        roi = screen[ry:ry + rh, rx:rx + rw]
        for btn in ('get_award_1.png', 'get_award_2.png',
                    'get_award_3.png', 'get_award_4.png'):
            if self.adb.locate_image(self.icon_path + btn, confidence=0.65,
                                     screen_image=roi):
                return True
        return False

    def _quick_detect_state(self, screen):
        """毫秒级游戏界面状态识别（纯视觉，零 OCR）。
        
        检测顺序按出现频率排序，命中即返回，避免全量扫描。
        利用截图缓存，连续调用不会重复抓取。
        """
        if screen is None:
            return self.STATE_UNKNOWN

        h, w = screen.shape[:2]
        # 边界检查
        if h < 100 or w < 100:
            return self.STATE_UNKNOWN

        # 1. 主界面检测（最高频，优先检查主界面锚点图标）
        loc = self.adb.locate_image(
            self.icon_path + 'main_interface.png',
            confidence=0.75,
            screen_image=screen[self.REGION_MAIN_ANCHOR[1]:self.REGION_MAIN_ANCHOR[1]+self.REGION_MAIN_ANCHOR[3],
                                self.REGION_MAIN_ANCHOR[0]:self.REGION_MAIN_ANCHOR[0]+self.REGION_MAIN_ANCHOR[2]]
        )
        if loc is not None:
            # 主界面锚点在弹窗底下依然完好：结算弹窗只盖中间，左面板 / 底部 dock /
            # 右侧列表都露着，实测「领取奖励并续签航线」那张弹窗上 main_interface.png
            # 仍有 0.983 分。于是这里直接判 STATE_MAIN，唯一会处理领奖弹窗的
            # _handle_popup_state 根本没机会跑 —— 结果脚本对着被挡住的机位面板连做
            # 22 次「读取花费失败，盲做」+「验证失败」，卡了约 2.5 分钟才靠 anti_stuck
            # 兜回来。所以判主界面之前，先看中间领奖区有没有按钮压着。
            if self._reward_overlay_present(screen):
                return self.STATE_POPUP
            return self.STATE_MAIN

        # 2. 任务详情弹窗（检测任务状态图标区域）
        rx, ry, rw, rh = self.REGION_STATUS_TITLE
        if ry + rh <= h and rx + rw <= w:
            status_icons = ['status_stand.png', 'status_takeoff.png', 'status_taxiing.png',
                           'status_approach.png', 'status_ice.png', 'status_doing.png']
            status_roi = screen[ry:ry+rh, rx:rx+rw]
            for icon in status_icons:
                if self.adb.locate_image(self.icon_path + icon, confidence=0.7, screen_image=status_roi):
                    return self.STATE_TASK_DETAIL

        # 3. 塔台菜单（检测 tower_1.png）
        tower_roi_y, tower_roi_h = 271, 56
        tower_roi_x, tower_roi_w = 32, 58
        if tower_roi_y + tower_roi_h <= h and tower_roi_x + tower_roi_w <= w:
            tower_roi = screen[tower_roi_y:tower_roi_y+tower_roi_h, tower_roi_x:tower_roi_x+tower_roi_w]
            if self.adb.locate_image(self.icon_path + 'tower_1.png', confidence=0.78, screen_image=tower_roi):
                return self.STATE_TOWER_MENU

        # 4. 弹窗检测（error_ok, yes, delay 等）
        popup_icons = ['error_ok.png', 'yes.png', 'delay.png', 'delay_1.png',
                       'get_award_1.png', 'get_award_2.png', 'get_award_3.png', 'get_award_4.png']
        for icon in popup_icons:
            if self.adb.locate_image(self.icon_path + icon, confidence=0.65, screen_image=screen):
                return self.STATE_POPUP

        return self.STATE_UNKNOWN

    def _handle_popup_state(self, screen):
        """智能弹窗处理：根据弹窗类型自动选择合适的关闭方式。"""
        # 错误弹窗
        if self._locate_on_screen('error_ok.png', screen, confidence=0.75):
            self.log("⚡ [秒处理] 检测到错误弹窗，自动关闭")
            self.adb.click(715, 546, random_offset=8)
            self.sleep(0.1)
            return True
        # 确认弹窗
        if self._locate_on_screen('yes.png', screen, confidence=0.72):
            self.log("⚡ [秒处理] 检测到确认弹窗，自动点击")
            self.adb.click(715, 546, random_offset=8)
            self.sleep(0.1)
            return True
        # 延时弹窗
        for btn in ('delay.png', 'delay_1.png'):
            pos = self._locate_on_screen(btn, screen, confidence=0.7)
            if pos:
                self.log(f"⚡ [秒处理] 检测到延时弹窗({btn})，自动确认")
                self.adb.click(pos[0], pos[1], random_offset=5)
                self.sleep(0.1)
                return True
        # 领奖弹窗
        rx, ry, rw, rh = self.REGION_REWARD_RECOVERY
        if ry + rh <= screen.shape[0] and rx + rw <= screen.shape[1]:
            reward_roi = screen[ry:ry+rh, rx:rx+rw]
            for btn in ('get_award_1.png', 'get_award_2.png', 'get_award_3.png', 'get_award_4.png'):
                pos = self.adb.locate_image(self.icon_path + btn, confidence=0.6, screen_image=reward_roi)
                if pos:
                    self.log(f"⚡ [秒处理] 检测到领奖弹窗({btn})，自动领取")
                    self.adb.click(pos[0] + rx, pos[1] + ry, random_offset=8)
                    self.sleep(0.15)
                    return True
        return False

    def _match_unassigned_slot(self, screen, match_center_y):
        """在卡片右栏匹配未分配负样本，返回 (模板名, 分值)；未命中返回 (None, 0.0)。

        未分配航班的卡片右上是红色 "--"（已分配为三字码）、右下是固定徽标（已分配为各国国旗），
        两者都不依赖机型/机位字母，因此可作稳定判据。
        """
        x0, x1 = self.UNASSIGNED_SLOT_X
        top = int(match_center_y) - self.UNASSIGNED_CARD_TOP_DY
        if top < 0 or screen.shape[1] < x1 or not self.unassigned_templates:
            return None, 0.0
        best_name, best_score = None, 0.0
        for name, tmpl in self.unassigned_templates.items():
            if tmpl is None:
                continue
            dy0, dy1 = self.UNASSIGNED_SLOT_DY.get(name, (-2, 62))
            y0, y1 = top + dy0, top + dy1
            if y0 < 0 or y1 > screen.shape[0] or y1 - y0 <= tmpl.shape[0]:
                continue
            try:
                roi = cv2.cvtColor(screen[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
                res = cv2.matchTemplate(roi, cv2.cvtColor(tmpl, cv2.COLOR_BGR2GRAY), cv2.TM_CCOEFF_NORMED)
                score = float(res.max())
            except Exception:
                continue
            if score > best_score:
                best_name, best_score = name, score
        return best_name, best_score

    def _log_unassigned_skip(self, match_info, name, score):
        now = time.time()
        if now - self._unassigned_skip_log_ts < 10.0:
            return
        self._unassigned_skip_log_ts = now
        self.log(f"⏭ [跳过] 列表中存在未分配航班（需人工处理），已忽略 {match_info['name']} 分值{score:.2f} 命中{name}")

    def _log_unassigned_pass(self, best, name, score):
        """预筛「放行」分支的诊断：命中了任务图标、但负样本分低于阈值没跳过时，
        记一行真实分值。**只记账、不改判定**（改判定是等这数字出来之后的事）。

        为什么单独补这条：_log_unassigned_skip 只在 score>=阈值（真跳过）时打日志，
        放行时整条路径静默 —— 于是"预筛一次没命中"到底是①阈值偏高（分卡在 0.7 上下）
        还是②ROI/top 偏移错（负样本根本没落在 1440-1512，分只有 0.2 甚至 None），
        光看日志分不出来。这条把放行时的 负样本模板名+分值+该行任务图标+center_y
        打出来，对着未分配的 A388 读一屏就能判死。
        用 🔬 不用 ⚠️：带 ⚠️/『超时』的行会喂防卡死、真打设备。独立时间戳节流。
        """
        now = time.time()
        if now - self._unassigned_pass_log_ts < 15.0:
            return
        self._unassigned_pass_log_ts = now
        self.log("🔬 [预筛放行] 任务图标=%s center_y=%d｜负样本=%s 分=%.2f（阈值%.2f，未跳过）"
                 % (best['name'], best['center'][1], name, score, self.UNASSIGNED_MATCH_CONF))

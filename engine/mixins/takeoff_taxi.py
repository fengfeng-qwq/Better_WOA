# -*- coding: utf-8 -*-
"""WoaBot 的 takeoff_taxi（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

import random
import time


from mixins.approach_assist import BotApproachAssistMixin


class BotTakeoffTaxiMixin(BotApproachAssistMixin):
    def handle_approach_task(self, target_pos=None):
        # 不再进门固定 sleep 0.2s；直接用当前画面或截一帧做状态校验。
        # _verify_and_redirect 在画面不匹配时会自己等稳/纠错/关窗并返回 False。
        if not self._verify_and_redirect('status_approach.png', fast_first=True):
            return False
        self.log(">>> [任务] 处理进场...")
        self._resolve_landing_label()

        is_fast = getattr(self.adb, 'screenshot_method', 'adb') in ('nemu_ipc', 'uiautomator2')
        approach_deadline = time.time() + (4.0 if is_fast else 6.0)
        picked_stand_once = False
        confirmed_stand_once = False
        last_action_at = time.time()
        # 防连点：(上次点击左下按钮时刻, 点击时按钮区像素签名)
        last_btn_click = None
        ocr_ready = (getattr(self, 'textocr', None) is not None
                     and self.textocr.available() is not False)

        def _btn_sig(scr):
            # 只取按钮正中央文字条，避开背景飞机飞过造成的像素抖动
            return scr[814:828, 115:225:2].tobytes()

        def _rclick(x, y, r=6):
            self.adb.click(int(random.gauss(x, r / 3)), int(random.gauss(y, r / 3)))

        while time.time() < approach_deadline:
            self._check_running()
            screen = self.adb.get_screenshot()
            self._note_frame(screen)          # 只记账，不拦点击
            if screen is None:
                time.sleep(0.05)
                continue

            # ── 1. 模板直读「落地许可」：置信度够高立即点降落，不花 OCR 时间 ──
            c_score, lp = self._landing_match(screen, "C")
            if c_score >= self.LANDING_PERMITTED_CONF:
                self.log(f"   -> ✅ 点击降落 (C) @ ({lp[0]},{lp[1]}) 分={c_score:.3f}")
                _rclick(lp[0], lp[1])
                self._stat_approach += 1
                self._arm_landing_label("C", screen)
                self._stat_session_approach += 1
                return True

            # ── 2. 详情卡背景消失：窗口真的关了（非三横线锚点）──
            if not self._detail_card_open(screen):
                if confirmed_stand_once or (time.time() - last_action_at) > 0.6:
                    self.log("   -> ℹ️ 详情卡已关闭（机位流程已结束）")
                    return True

            # ── 3. OCR 读左下按钮文字，决定下一步（每轮一次 read_text ≈20ms）──
            btn_text, btn_conf = self._action_btn_text(screen) if ocr_ready else ("", 0.0)
            if ocr_ready and btn_text and btn_conf >= 0.85:
                if '确认' in btn_text and '许可' not in btn_text:
                    guard_s = getattr(self, 'confirm_guard_ms', 250) / 1000.0
                    if last_btn_click is not None:
                        dt = time.time() - last_btn_click[0]
                        # 间隔 + 帧变化：不满 guard_s 不点；满 guard_s 后按钮文字区仍没变化
                        # 则继续等新帧（超过 3 倍 guard_s 兜底放行，防永不刷新卡死）。
                        text_changed = _btn_sig(screen) != last_btn_click[1]
                        if dt < guard_s or (not text_changed and dt < max(0.8, guard_s * 3)):
                            time.sleep(min(0.03, max(0.01, guard_s - dt)))
                            continue
                    self.log(f"   -> 点击确认机位（OCR「{btn_text}」 {btn_conf:.2f}）")
                    _rclick(*self.ACTION_BTN_CENTER)
                    last_btn_click = (time.time(), _btn_sig(screen))
                    last_action_at = time.time()
                    confirmed_stand_once = True
                    picked_stand_once = True
                    approach_deadline = time.time() + (4.5 if is_fast else 6.0)
                    time.sleep(guard_s)
                    continue
                if '指定机位' in btn_text:
                    if self._stand_panel_open(screen):
                        self._pick_vacant_stand(screen)
                        self.log("   -> 在机位指派面板中点空闲机位")
                        last_action_at = time.time()
                        time.sleep(0.15)
                        continue
                    self.log(f"   -> 点击指定机位打开面板（OCR「{btn_text}」 {btn_conf:.2f}）")
                    _rclick(*self.ACTION_BTN_CENTER)
                    last_action_at = time.time()
                    time.sleep(0.25)
                    continue
                if '跑道净空' in btn_text or '禁止降落' in btn_text or '滑出' in btn_text or '滑行' in btn_text:
                    # 机位已分配好，飞机在排队等跑道净空：游戏会自动放行，立即离开去下一架！
                    self.log(f"   -> ✓ 机位已分配（「{btn_text}」排队降落），切换下一任务")
                    self.close_window()
                    return True
                if '许可' in btn_text and '落地' not in btn_text:
                    # 「推出许可 / 穿越跑道许可」等非本 handler 的按钮：交给别的状态处理
                    self.log(f"   -> ℹ️ 左下按钮为「{btn_text}」，本卡无需进场操作")
                    self.close_window()
                    return False
                if '落地' in btn_text:
                    # 模板因分辨率/字样微差没到 0.96，但 OCR 明确认出落地许可
                    self.log(f"   -> ✅ 点击降落（OCR「{btn_text}」 {btn_conf:.2f}）")
                    _rclick(*self.ACTION_BTN_CENTER)
                    self._stat_approach += 1
                    self._arm_landing_label("OCR", screen)
                    self._stat_session_approach += 1
                    return True

            # OCR 不可用时的模板回退
            if not ocr_ready:
                guard_s = getattr(self, 'confirm_guard_ms', 250) / 1000.0
                sc = self._locate_on_screen('stand_confirm.png', screen, confidence=0.7)
                if sc and (last_btn_click is None or time.time() - last_btn_click[0] >= guard_s):
                    self.log("   -> 点击确认机位（模板回退）")
                    _rclick(sc[0], sc[1])
                    last_btn_click = (time.time(), _btn_sig(screen))
                    last_action_at = time.time()
                    confirmed_stand_once = True
                    picked_stand_once = True
                    approach_deadline = time.time() + (4.5 if is_fast else 6.0)
                    time.sleep(0.2)
                    continue
                if not picked_stand_once:
                    has_off = self.adb.locate_image(self.icon_path + 'stand_vacant_off.png',
                                                    confidence=0.7, screen_image=screen)
                    if has_off:
                        self.log("   -> 分配机位 @ (490,770)（模板回退）")
                        _rclick(490, 770)
                        time.sleep(0.25)
                        picked_stand_once = True
                        last_action_at = time.time()
                        approach_deadline = time.time() + (4.5 if is_fast else 6.0)
                        continue

            lpro = self.adb.locate_image(self.icon_path + 'landing_prohibited.png',
                                         confidence=0.65, screen_image=screen)
            if lpro and lpro is not None:
                self.log("   -> 🚫 跑道被占用，关闭窗口转下一任务")
                self.close_window()
                return False

            time.sleep(max(0.04, 0.14 - 0.0))

        self._approach_click_miss_streak += 1
        self.log("⚠️ 进场超时")
        self._note_approach_blocked()
        self.close_window()
        self.sleep(0.2)
        return False

    def handle_taxiing_task(self, target_pos=None):
        self.sleep(0.2)
        if not self._verify_and_redirect('status_taxiing.png'): return True
        self.log(">>> [任务] 处理跑道穿越...")
        if self._route_blocked(self.adb.get_screenshot(), "（跑道穿越）"):
            return False
        taxi_timeout = 1.0 if getattr(self.adb, 'screenshot_method', 'adb') in ('nemu_ipc', 'uiautomator2') else 3.0
        if self.wait_and_click('cross_runway.png', timeout=taxi_timeout, click_wait=0): return True
        self.log("⚠️ 未找到按钮")
        self.close_window()
        return False

    def handle_takeoff_task(self, target_pos=None):
        self.sleep(0.2)
        if not self._verify_and_redirect('status_takeoff.png'): return True
        self.log(">>> [任务] 处理离场...")
        start_time = time.time()
        action_buttons = ['push_back.png', 'taxi_to_runway.png', 'wait.png', 'takeoff_by_gliding.png', 'takeoff.png',
                          'get_award_1.png', 'get_award_4.png', 'start_general.png']
        reward_buttons = ['get_award_1.png', 'get_award_4.png']
        sm = getattr(self.adb, 'screenshot_method', 'adb')
        scan_timeout = 1.5 if sm in ('nemu_ipc', 'uiautomator2') else 5.0
        while time.time() - start_time < scan_timeout:
            self._check_running()
            screen = self.adb.get_screenshot()
            self._note_frame(screen)          # 只记账，不拦点击
            if screen is None: continue
            # 兜底要在任何一次点击之前：底部 ROI 的 0.8 阈值挡不住「指派航线」
            if self._route_blocked(screen, "（离场）"):
                return False

            # ── 阶段0：领奖预扫描。领取奖励有两处落点，两处都得扫 ──
            # 结算弹窗压在屏幕中央（REGION_REWARD_RECOVERY），而左下面板上那张
            # 「领取奖励」在中央区只有 0.456 分、在底部动作区有 0.974 分（拿用户
            # 真截图量的）。原先只扫中央区，阶段1 又以"奖励键已在上方扫过"为由跳过
            # 奖励键，于是左下面板那张谁都不点，只能等 anti_stuck 的紧急全屏搜索兜底，
            # 中间是十几轮"扫描超时 + close_window"。
            # 命中后马上走"点第一张 → 立刻找第二张确认页"，不等周期检测回来。
            reward_scan = [(roi, b) for roi in (self.REGION_REWARD_RECOVERY,
                                                self.REGION_BOTTOM_ROI)
                           for b in reward_buttons]
            for (rx, ry, rw, rh), rbtn in reward_scan:
                reward_roi = screen[ry:ry + rh, rx:rx + rw]
                rres = self.adb.locate_image(self.icon_path + rbtn, confidence=0.65, screen_image=reward_roi)
                if rres:
                    reward_x = rres[0] + rx
                    reward_y = rres[1] + ry
                    self.log(f"   -> 🎁 [领奖] 发现 {rbtn}，进入领奖流程")
                    self.adb.click(reward_x, reward_y, random_offset=8)
                    self.sleep(0.3)
                    got_step2 = False
                    t2_start = time.time()
                    def _reward_step2_click(name):
                        return self.find_and_click(name, confidence=0.72, wait=0.5, random_offset=8)
                    while time.time() - t2_start < 15.0:
                        self._check_running()
                        if _reward_step2_click('get_award_2.png') or \
                                _reward_step2_click('get_award_3.png') or \
                                _reward_step2_click('get_award_4.png'):
                            got_step2 = True
                            break
                        time.sleep(0.1)
                    if not got_step2:
                        self.log("🛑 领奖流程卡死")
                        return False
                    self.log("   -> 领奖确认，等待开始检测下一步...")
                    self.sleep(1.4)
                    t3_timeout = 1.0 if sm in ('nemu_ipc', 'uiautomator2') else 2.0
                    t3_start = time.time()
                    bx, by, bw, bh = self.REGION_BOTTOM_ROI
                    while time.time() - t3_start < t3_timeout:
                        self._check_running()
                        s3_screen = self.adb.get_screenshot()
                        if s3_screen is None:
                            time.sleep(0.1)
                            continue
                        s3_roi = s3_screen[by:by + bh, bx:bx + bw]
                        for final_btn in ['push_back.png', 'taxi_to_runway.png', 'start_general.png']:
                            res_final = self.adb.locate_image(self.icon_path + final_btn, confidence=0.7,
                                                              screen_image=s3_roi)
                            if res_final:
                                if final_btn in ('push_back.png', 'taxi_to_runway.png'):
                                    self._stat_depart += 1
                                    self._stat_session_depart += 1
                                self.adb.click(res_final[0] + bx, res_final[1] + by, random_offset=8)
                                self.log("   -> ✅ 离场动作执行完毕")
                                return True
                        time.sleep(0.06)
                    if self.safe_locate('green_dot.png', region=self.REGION_GREEN_DOT):
                        self.log("   -> ⚠️ 检测到绿点，跳转至地勤分配...")
                        self.sleep(0.3)
                        return self.handle_stand_task()
                    self.log("   -> ℹ️ 未检测到绿点，判定为塔台已接管")
                    return True

            # ── 阶段1：底部ROI扫描常规操作按钮 ──
            bx, by, bw, bh = self.REGION_BOTTOM_ROI
            roi_img = screen[by:by + bh, bx:bx + bw]
            for btn in action_buttons:
                # 奖励键由上方阶段0 负责（它现在两处 ROI 都扫，包括这个底部区），
                # 这里跳过，省一次匹配也避免同帧里两处各点一次
                if btn in reward_buttons:
                    continue
                res = self.adb.locate_image(self.icon_path + btn, confidence=0.8, screen_image=roi_img)
                if res:
                    x = res[0] + bx
                    y = res[1] + by
                    if btn in ('push_back.png', 'taxi_to_runway.png'):
                        self._stat_depart += 1
                        self._stat_session_depart += 1
                    self.adb.click(x, y, random_offset=8)
                    self.sleep(0.25)
                    return True
            time.sleep(0.06)
        self.log("⚠️ 离场任务扫描超时")
        self.close_window()
        return False

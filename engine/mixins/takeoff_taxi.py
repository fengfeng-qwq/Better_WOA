# -*- coding: utf-8 -*-
"""WoaBot 的 takeoff_taxi（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

import random
import time


class BotTakeoffTaxiMixin:
    def handle_approach_task(self, target_pos=None):
        self.sleep(0.15 + random.uniform(0, 0.1))
        # _verify_and_redirect 失败时已关窗，直接退出不继续
        if not self._verify_and_redirect('status_approach.png'):
            return False
        self.log(">>> [任务] 处理进场...")
        # 先结算上一次点完降落的弱标签：这一架又出现在候选里，就说明那一下没生效
        self._resolve_landing_label()

        is_fast = getattr(self.adb, 'screenshot_method', 'adb') in ('nemu_ipc', 'uiautomator2')
        # 分配机位之前的预算。实测一轮的开销几乎全是截图（全屏模板匹配每个只要
        # 25~29ms，三个约 80ms；而「分配机位→机位已选中」这种"一次截图+一次匹配"
        # 的间隔中位就有 1s），所以 3s 预算其实只够看 3 眼屏幕。
        approach_deadline = time.time() + (3.0 if is_fast else 6.0) + random.uniform(0, 0.8)
        assigned_stand = False

        def _rclick(x, y, r=8):
            """拟人点击：高斯偏移 ±r px"""
            self.adb.click(int(random.gauss(x, r/3)), int(random.gauss(y, r/3)))

        def _rwait(base, jitter=0.08):
            """拟人等待：base + 随机抖动"""
            self.sleep(base + random.uniform(0, jitter))

        while time.time() < approach_deadline:
            self._check_running()
            round_t0 = time.time()
            screen = self.adb.get_screenshot()
            self._note_frame(screen)          # 只记账，不拦点击
            if screen is None:
                time.sleep(random.uniform(0.06, 0.10))
                continue

            # ── 步骤 A：全屏检测机位选择界面 → 点击 ──
            if not assigned_stand:
                has_off = self.adb.locate_image(self.icon_path + 'stand_vacant_off.png',
                                                confidence=0.7, screen_image=screen)
                has_on  = self.adb.locate_image(self.icon_path + 'stand_vacant_on.png',
                                                confidence=0.7, screen_image=screen)
                if has_off or has_on:
                    self.log("   -> 分配机位 @ (490,770)")
                    _rclick(490, 770)
                    _rwait(0.3)
                    vfy = self.adb.get_screenshot()
                    if vfy is not None and self.adb.locate_image(
                        self.icon_path + 'stand_vacant_on.png', confidence=0.7, screen_image=vfy):
                        self.log("   -> ✓ 机位已选中")
                    assigned_stand = True
                    # 机位分配这一步自己就吃掉 1~2 眼（点击 + 0.3s 等待 + 验证截图），
                    # 而"等降落按钮"才是真正要等的东西 —— 分配完重新起算预算，
                    # 否则 37/391 次会在降落按钮出现之前就超时关窗走人。
                    approach_deadline = time.time() + (5.0 if is_fast else 8.0)
                    continue

            # ── 步骤 B：已分配机位 → 全屏找确认/降落按钮 ──
            # 这里不再需要"刚分配就跳过本轮"的标记：每轮开头都重新截一帧，
            # 步骤 B 拿到的本来就是新画面，跳过只会白烧一轮。
            if assigned_stand:
                # B1：全屏检查降落按钮
                # 带分数打日志：黄底黑字的按钮模板互相串扰（实测这张打在「指定机位」
                # 上 0.905、打在「领取奖励」上 0.897），只记"命中"分不出真假。
                b1_score, lp = self._landing_match(screen, "B1")
                if b1_score >= self.LANDING_PERMITTED_CONF:
                    self.log(f"   -> ✅ 点击降落 (B1) @ ({lp[0]},{lp[1]}) 分={b1_score:.3f}")
                    _rclick(lp[0], lp[1])
                    self._stat_approach += 1
                    self._arm_landing_label("B1", screen)
                    self._stat_session_approach += 1
                    _rwait(0.05, 0.03)
                    return True
                lpro = self.adb.locate_image(self.icon_path + 'landing_prohibited.png',
                                             confidence=0.65, screen_image=screen)
                if lpro:
                    self.log("   -> 🚫 跑道被占用，禁止降落")
                    return True

                # B2：全屏找确认按钮（降低阈值提高检出率）
                sc = self._locate_on_screen('stand_confirm.png', screen, confidence=0.7)
                if sc:
                    self.log("   -> 点击确认机位")
                    _rclick(sc[0], sc[1])
                    _rwait(0.3, 0.1)

                # B3：全屏等待降落按钮（循环中也检测 stand_confirm 兜底）
                post_deadline = time.time() + (6.0 if is_fast else 10.0) + random.uniform(0, 1.5)
                while time.time() < post_deadline:
                    self._check_running()
                    s2 = self.adb.get_screenshot()
                    if s2 is None:
                        time.sleep(random.uniform(0.08, 0.12)); continue
                    if self._locate_on_screen('main_interface.png', s2,
                                              confidence=0.8, region=self.REGION_MAIN_ANCHOR):
                        self.log("   -> ℹ️ 窗口已关闭，判定为塔台接管")
                        return True
                    # B3 中也检测 stand_confirm，兜底 B2 可能的漏检
                    sc2 = self._locate_on_screen('stand_confirm.png', s2, confidence=0.7)
                    if sc2:
                        self.log("   -> B3兜底：点击确认机位")
                        _rclick(sc2[0], sc2[1])
                        _rwait(0.3, 0.1)
                        continue
                    # B3 的"窗口还开着时就等出落地许可"实测一次都没成立过：
                    # 592 次进入本循环、592 次都在上面那个 main_interface 检查里
                    # 原地退出（manifest 里 tag=B3 零行，B3兜底/跑道被占用/超时三条
                    # 出口也全为 0）。落地许可实际全部由 C 拿到。原先挂在这里的
                    # _landing_match("B3") 与 _arm_landing_label("B3") 已删。
                    lpro2 = self.adb.locate_image(self.icon_path + 'landing_prohibited.png',
                                                  confidence=0.65, screen_image=s2)
                    if lpro2:
                        self.log("   -> 🚫 跑道被占用，禁止降落")
                        return True
                    time.sleep(random.uniform(0.08, 0.12))
                self.log("   -> ℹ️ 超时未检测到降落按钮，关闭窗口")
                self.close_window()
                return True

            # ── 步骤 C：全屏搜 landing_permitted（飞机已有停机位）──
            c_score, lp = self._landing_match(screen, "C")
            if c_score >= self.LANDING_PERMITTED_CONF:
                self.log(f"   -> ✅ 点击降落 (C) @ ({lp[0]},{lp[1]}) 分={c_score:.3f}")
                _rclick(lp[0], lp[1])
                self._stat_approach += 1
                self._arm_landing_label("C", screen)
                self._stat_session_approach += 1
                _rwait(0.05, 0.03)
                return True

            # 一轮超过 2.5s 就说明截图在抽风（全屏匹配实测每个 25~29ms，一轮三个
            # 也才 80ms，剩下的时间只可能是 get_screenshot 的长尾）。原先这种
            # "标称 3s 预算、实际中位 6s / 最长 38s 才超时"的情况在日志里看不出来。
            round_cost = time.time() - round_t0
            if round_cost > 2.5:
                self.log(f"⚠️ [进场] 单轮耗时 {round_cost:.1f}s（截图长尾，非匹配）")

            time.sleep(random.uniform(0.06, 0.10))

        self._approach_click_miss_streak += 1
        self.log("⚠️ 进场超时")
        self._note_approach_blocked()
        self.close_window()
        self.sleep(1.0 + random.uniform(0, 0.3))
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

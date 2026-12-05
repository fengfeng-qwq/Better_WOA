# -*- coding: utf-8 -*-
"""WoaBot 的 anti_stuck（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

import time


class BotAntiStuckMixin:
    def _record_anti_stuck_trigger(self, reason):
        if not self.enable_anti_stuck:
            return
        self._anti_stuck_trigger_count += 1
        self.log(f"🚨 [防卡死] {reason}，累计 {self._anti_stuck_trigger_count}/{self._anti_stuck_stop_threshold} 次")
        if self._anti_stuck_trigger_count < self._anti_stuck_stop_threshold:
            return
        self.log("🛠️ [防卡死] 已达到自修复阈值，开始执行恢复流程...")
        if self._attempt_self_heal_and_resume():
            self._anti_stuck_trigger_count = 0
            self._anti_stuck_stop_requested = False
            self.consecutive_timeout_count = 0
            self.last_seen_main_interface_time = time.time()
            self.log("✅ [防卡死] 界面恢复正常，脚本已自动继续运行")
            return

        self.log("⚠️ [防卡死] 本轮自修复未完全恢复，将继续监控并重试")
        if self._anti_stuck_trigger_count < self._anti_stuck_hard_stop_threshold:
            return

        if self._anti_stuck_stop_requested:
            return
        self._anti_stuck_stop_requested = True
        self.log("🛑 [防卡死] 长时间无法恢复，脚本已停止，请检查模拟器界面或当前机场状态")
        self.running = False
        if self.config_callback:
            try:
                self.config_callback("bot_stopped", "防卡死多次触发且自修复失败，已自动停止")
                self._stop_notified = True
            except Exception:
                pass

    def _attempt_self_heal_and_resume(self):
        if self._is_main_interface_ready(retries=2, interval=0.3):
            return True

        for _ in range(3):
            self._attempt_emergency_reward_recovery(max_rounds=4)
            if self._is_main_interface_ready(retries=2, interval=0.4):
                return True

            if self.wait_and_click('back.png', timeout=1.2, click_wait=0.4, random_offset=2):
                self.log("   -> [自修复] 点击 Back")
            if self.wait_and_click('cancel.png', timeout=1.2, click_wait=0.4):
                self.log("   -> [自修复] 点击 Cancel")
            if self._is_main_interface_ready(retries=2, interval=0.4):
                return True

            self.log("   -> [自修复] 执行盲点关闭尝试")
            self.close_window()
            self.sleep(0.8)
            if self._is_main_interface_ready(retries=2, interval=0.5):
                return True

        return False

    def _is_main_interface_ready(self, retries=1, interval=0.0):
        retries = max(1, int(retries))
        for i in range(retries):
            if self.safe_locate('main_interface.png', region=self.REGION_MAIN_ANCHOR, confidence=0.8):
                return True
            if interval > 0 and i < retries - 1:
                self.sleep(interval)
        return False

    def _mark_interface_recovered(self):
        now = time.time()
        self.last_seen_main_interface_time = now
        self.last_periodic_check_time = 0.0
        self.last_window_close_time = now
        self._next_interface_check_time = 0.0
        self._filter_recheck_pending = True
        self.log("✅ [界面恢复] 已回到正常主界面，继续自动化")
        return True

    def _pause_for_interface_recovery(self, reason):
        self.log(f"⏸️ [界面恢复] {reason}，暂停脚本等待处理")
        if not self.paused:
            self.pause()
            if self.config_callback:
                try:
                    self.config_callback("paused", True)
                except Exception:
                    pass

    def _enter_from_title_page(self):
        pos = self._wait_for_template('game_start.png', self.GAME_START_ROI, 5.0)
        if pos is None:
            return False
        self.log("🎮 [界面恢复] 点击标题页「开始」...")
        self.adb.click(pos[0], pos[1], random_offset=6)
        if not self.running or self.paused:
            return False
        pos = self._wait_for_template('airport_start.png', self.AIRPORT_START_ROI, 30.0)
        if pos is None:
            return False
        self.log("🎮 [界面恢复] 点击机场选择页左下角「开始」...")
        self.adb.click(pos[0], pos[1], random_offset=6)
        if not self.running or self.paused:
            return False
        if self._wait_for_template('main_interface.png', self.REGION_MAIN_ANCHOR, 90.0) is None:
            return False
        return self._mark_interface_recovered()

    def _recover_non_main_interface(self, screen=None):
        if screen is None:
            screen = self.adb.get_screenshot_cached(max_age_ms=50)
        if screen is None:
            return False
        if self._main_anchor_on(screen):
            return True

        back_pos = self._locate_on_screen('back.png', screen, confidence=0.8,
                                          region=self.REGION_TOP_LEFT_BACK)
        if back_pos:
            self.log("↩️ [界面恢复] 检测到左上角退出按钮，点击返回...")
            self.adb.click(back_pos[0], back_pos[1], random_offset=3)
            self.sleep(0.6)
            if not self.running or self.paused:
                return False
            if self._wait_for_template('main_interface.png', self.REGION_MAIN_ANCHOR, 10.0):
                return self._mark_interface_recovered()
            if not self.running or self.paused:
                return False
            if self._wait_for_template('game_start.png', self.GAME_START_ROI, 5.0):
                if self._enter_from_title_page():
                    return True
            if not self.running or self.paused:
                return False
            self._pause_for_interface_recovery("点击左上角退出后未回到主界面，也未检测到开始游戏界面")
            return False

        game_start = self._locate_on_screen('game_start.png', screen, confidence=0.8,
                                            region=self.GAME_START_ROI)
        if game_start:
            if self._enter_from_title_page():
                return True
            if not self.running or self.paused:
                return False
            self._pause_for_interface_recovery("已检测到开始游戏界面，但进入主界面失败")
            return False

        for attempt in range(1, self.NON_MAIN_RECOVERY_ATTEMPTS + 1):
            self._check_running()
            screen = self.adb.get_screenshot_cached(max_age_ms=50)
            if screen is not None:
                if self._main_anchor_on(screen):
                    return self._mark_interface_recovered()
                if self._locate_on_screen('game_start.png', screen, confidence=0.8,
                                          region=self.GAME_START_ROI):
                    if self._enter_from_title_page():
                        return True
                    if not self.running or self.paused:
                        return False
                    self._pause_for_interface_recovery("已检测到开始游戏界面，但进入主界面失败")
                    return False
            if attempt < self.NON_MAIN_RECOVERY_ATTEMPTS:
                self.sleep(self.NON_MAIN_RECOVERY_INTERVAL)
        self._pause_for_interface_recovery(
            f"连续检测 {self.NON_MAIN_RECOVERY_ATTEMPTS} 次仍未找到开始游戏界面")
        return False

    def _attempt_emergency_reward_recovery(self, max_rounds=3):
        # 全屏搜索领奖图标
        targets = ['get_award_1.png', 'get_award_2.png', 'get_award_3.png', 'get_award_4.png']
        max_rounds = max(1, int(max_rounds))
        # 尝试循环检测，确保如果点到第1步能接着点第2步
        for _ in range(max_rounds):
            clicked = False
            for t in targets:
                # 使用 region=None 进行全屏搜索，降低一点阈值以防图标变灰或变暗
                res = self.safe_locate(t, confidence=0.65, region=None)
                if res:
                    self.log(f"   -> 🚨 紧急恢复：点击 {t}")
                    self.adb.click(res[0], res[1])
                    self.sleep(1.5)  # 点击后多等一会儿
                    clicked = True
                    break
            if not clicked:
                break

    def _handle_server_error_popup(self, force=False):
        """处理游戏内部错误弹窗，检测到 `error_ok.png` 时自动点击“好的”。"""
        now = time.time()
        if not force and now - self._last_error_popup_check_ts < self._error_popup_check_interval:
            return False
        self._last_error_popup_check_ts = now

        screen = self.adb.get_screenshot()
        ok_pos = self._locate_on_screen('error_ok.png', screen, confidence=0.75)
        if not ok_pos:
            return False

        if self.enable_error_restart:
            if self._count_server_error():
                return True  # 已触发游戏重启，弹窗随进程消失，无需再点
        self.log("⚠️ [异常弹窗] 检测到服务器错误弹窗，正在点击“好的”关闭...")
        for _ in range(3):
            self.adb.click(ok_pos[0], ok_pos[1], random_offset=8)
            self.sleep(0.18)
            next_screen = self.adb.get_screenshot()
            next_ok = self._locate_on_screen('error_ok.png', next_screen, confidence=0.75)
            if not next_ok:
                self.log("✅ [异常弹窗] 错误弹窗已关闭")
                return True
            ok_pos = next_ok
        self.log("⚠️ [异常弹窗] 尝试关闭失败，将在后续循环继续处理")
        return True

    def _count_server_error(self):
        """错误弹窗计数：窗口时间内累计，达到阈值触发一次游戏重启。
        返回 True 表示本轮已触发重启。"""
        now = time.time()
        if now - self._server_error_window_start > self.error_restart_window_min * 60:
            self._server_error_window_start = now
            self._server_error_count = 0
        self._server_error_count += 1
        self.log(f"⚠️ [异常弹窗] {self.error_restart_window_min} 分钟内第 {self._server_error_count}/{self.error_restart_threshold} 次服务器错误")
        if self._server_error_count >= self.error_restart_threshold:
            self._server_error_count = 0
            self._server_error_window_start = 0.0
            self._restart_game()
            return True
        return False

    def _force_stop_game(self):
        """force-stop 后重新拉起游戏。返回 True 表示启动命令已发出。"""
        try:
            r = self.adb.run_cmd(["shell", "am", "force-stop", self.GAME_PACKAGE], timeout=15)
            if r is None or getattr(r, "returncode", 1) != 0:
                return False
            self.sleep(2.0)
            r = self.adb.run_cmd(["shell", "monkey", "-p", self.GAME_PACKAGE,
                                  "-c", "android.intent.category.LAUNCHER", "1"], timeout=20)
            return r is not None and getattr(r, "returncode", 1) == 0
        except Exception as e:
            self.log(f"🚨 [自动重启] 启动命令异常: {e}")
            return False

    def _restart_game(self):
        """自动重启游戏：force-stop → 标题页「开始」→ 机场选择页「开始」→ 主界面。

        每一步之间响应暂停/停止；任一步失败则中止，交由主循环状态机自行归位。"""
        self.log("🚨 [自动重启] 服务器错误频繁，开始自动重启游戏（全程约 1-2 分钟）...")
        if not self._force_stop_game():
            self.log("🚨 [自动重启] force-stop/拉起失败，放弃本轮重启")
            return False
        if not self._wait_for_template("game_start.png", self.GAME_START_ROI, 120):
            self.log("🚨 [自动重启] 未检测到游戏标题页（120s），重试一次 force-stop")
            if not self._force_stop_game():
                return False
            if not self._wait_for_template("game_start.png", self.GAME_START_ROI, 60):
                self.log("🚨 [自动重启] 重试后仍未检测到标题页，放弃本轮重启")
                return False
        self.log("🎮 [自动重启] 已到标题页，点击「开始」...")
        if not self._click_and_wait_next("game_start.png", self.GAME_START_ROI,
                                         "airport_start.png", self.AIRPORT_START_ROI,
                                         log_name="标题页「开始」"):
            return False
        if not self.running or self.paused:
            return False
        self.log("🎮 [自动重启] 已选择机场，点击「开始」进场...")
        if not self._click_and_wait_next("airport_start.png", self.AIRPORT_START_ROI,
                                         "main_dock_tower.png", self.ROUTE_DOCK_ROI,
                                         next_threshold=0.85, per_wait=20, log_name="机场「开始」"):
            return False
        # 重启完成后复位防卡死计时，让主循环重新接管
        self.last_seen_main_interface_time = time.time()
        self.last_periodic_check_time = 0.0
        self.last_window_close_time = time.time()
        self.log("✅ [自动重启] 游戏已重启并回到主界面，恢复自动化")
        return True

    def _check_and_recover_interface(self, current_screen=None):
        now_ts = time.time()
        if now_ts < self._next_interface_check_time:
            return
        self._next_interface_check_time = now_ts + self._interface_check_interval

        main_hit = self._locate_on_screen('main_interface.png', current_screen, confidence=0.8, region=self.REGION_MAIN_ANCHOR)
        if main_hit:
            self.last_seen_main_interface_time = now_ts
            return
        if current_screen is None and self.safe_locate('main_interface.png', region=self.REGION_MAIN_ANCHOR, confidence=0.8):
            self.last_seen_main_interface_time = now_ts
            return
        if not self.enable_anti_stuck:
            return
        elapsed = now_ts - self.last_seen_main_interface_time
        if elapsed > self.STUCK_TIMEOUT:
            self._record_anti_stuck_trigger(f"未检测到主界面已 {int(elapsed)} 秒，尝试强行返回")

            # First Start 恢复逻辑
            if self.find_and_click('first_start_1.png', wait=0.3):
                self.log("   -> 尝试 First Start 恢复流程...")
                fs_start = time.time()
                found_step2 = False
                while time.time() - fs_start < 4.0:
                    self._check_running()
                    if self.find_and_click('first_start_2.png', wait=0.3):
                        found_step2 = True
                        break
                    self.sleep(0.3)

                if found_step2:
                    self.log("   -> 正在等待返回主界面...")
                    wait_main = time.time()
                    while time.time() - wait_main < 15.0:
                        self._check_running()
                        if self.safe_locate('main_interface.png', region=self.REGION_MAIN_ANCHOR, confidence=0.8):
                            self.last_seen_main_interface_time = time.time()
                            self.log("   -> ✅ 恢复成功")
                            return
                        self.sleep(0.5)

            if self.wait_and_click('back.png', timeout=0.8, click_wait=0.3, random_offset=2):
                self.log("   -> 点击了 Back 按钮")
                self.last_seen_main_interface_time = time.time()
                return
            if self.wait_and_click('cancel.png', timeout=0.8, click_wait=0.3):
                self.log("   -> 点击了 Cancel 按钮")
                self.last_seen_main_interface_time = time.time()
                return
            self.log("   -> 尝试盲点关闭区域")
            self.close_window()
            self.last_seen_main_interface_time = time.time() - (self.STUCK_TIMEOUT - 5)

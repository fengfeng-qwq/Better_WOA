# -*- coding: utf-8 -*-
"""WoaBot 的 periodic_checks（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

import time


class BotPeriodicChecksMixin:
    def _get_foreground_package(self):
        """执行 adb dumpsys window 并解析 mCurrentFocus 的前台包名。

        返回值：
        - None  → adb 命令失败（设备可能离线）
        - ""    → 无法解析包名（窗口切换过渡帧等）
        - 其他  → 前台包名
        """
        result = self.adb.run_cmd(["shell", "dumpsys", "window"], timeout=6)
        if result is None or getattr(result, "returncode", 1) != 0:
            return None
        try:
            out = result.stdout.decode("utf-8", "ignore")
        except Exception:
            return None
        pkgs = []
        for line in out.splitlines():
            idx = line.find("mCurrentFocus")
            if idx < 0:
                continue
            start = line.find("{", idx)
            end = line.find("}", start) if start >= 0 else -1
            if start < 0 or end < 0:
                continue
            # 形如 "1a2b3c4 u0 com.haugland.woa/.MainActivity"，取 pkg/ 前缀
            for part in line[start + 1:end].split():
                slash = part.find("/")
                if slash > 0:
                    pkgs.append(part[:slash])
                    break
        if self.GAME_PACKAGE in pkgs:
            return self.GAME_PACKAGE
        return pkgs[0] if pkgs else ""

    def _check_game_foreground(self):
        """每 2 秒检测一次前台包名；连续 3 次不在游戏则自动暂停，回到游戏自动恢复。"""
        if not self.adb:
            return
        now = time.time()
        if now < self._fg_check_next_time:
            return
        self._fg_check_next_time = now + 2.0
        pkg = self._get_foreground_package()
        if pkg is None or pkg == "":
            # 命令失败或过渡帧：不做强判定，计数缓慢衰减避免误停
            self._fg_miss_count = max(0, self._fg_miss_count - 1)
            return
        if pkg == self.GAME_PACKAGE:
            self._fg_miss_count = 0
            if self._leave_pause_active:
                self._leave_pause_active = False
                if self.paused:
                    self.log("▶️ [前台检测] 已回到游戏，自动恢复运行")
                    self.resume()
                    if self.config_callback:
                        self.config_callback("paused", False)
        else:
            self._fg_miss_count += 1
            if self._fg_miss_count >= 3 and not self.paused:
                self._leave_pause_active = True
                self.log(f"⏸️ [前台检测] 前台应用为 {pkg}，不是游戏，已自动暂停（回到游戏后自动恢复）")
                self.pause()
                if self.config_callback:
                    self.config_callback("paused", True)

    def _check_route_interface(self):
        """主循环内每 1.5s 检测一次：玩家打开航线管理界面则暂停自动化。

        连续 2 次命中才触发（防过渡动画误判）；返回 True 表示本次已触发暂停，
        主循环应立即 continue 结束当次迭代，避免在航线页上再多执行一次操作。
        仅置位 paused，不调用 pause()/config_callback，GUI 暂停按钮保持不变。"""
        if not self.adb or self.paused:
            return False
        now = time.time()
        if now < self._route_check_next_time:
            return False
        self._route_check_next_time = now + 1.5
        screen = self.adb.get_screenshot_cached(max_age_ms=100)
        if screen is None:
            return False
        if self._route_tabs_matched(screen):
            self._route_enter_hits += 1
        else:
            self._route_enter_hits = 0
            return False
        if self._route_enter_hits < 2:
            return False
        self._route_enter_hits = 0
        self._route_pause_active = True
        self._route_last_input_time = time.time()
        self._route_back_clicks = 0
        self._note_pause_begin()
        self.paused = True
        self.log("🤚 [航线检测] 检测到航线管理界面，已暂停自动化，等待玩家操作（回到主界面自动恢复）")
        return True

    def _route_tabs_matched(self, screen):
        """底栏「航线市场/运营中」整条模板任一状态命中即视为航线管理页。"""
        for tpl_name in ("route_tabs_market_active.png", "route_tabs_ops_active.png"):
            s = self._match_template_score(screen, tpl_name, self.ROUTE_TABS_ROI)
            if s is not None and s >= self.ROUTE_TABS_THRESHOLD:
                return True
        return False

    def _check_route_resume(self):
        """暂停等待循环内每 2s 检测一次：玩家回到主界面（底部按钮栏连续 2 次命中）则恢复运行。

        仅清除自身触发的暂停；手动暂停与离开游戏暂停不受本方法影响。"""
        if not self.adb:
            return
        now = time.time()
        if now < self._route_resume_next_time:
            return
        self._route_resume_next_time = now + 2.0
        screen = self.adb.get_screenshot_cached(max_age_ms=100)
        if screen is None:
            return
        for tpl_name in ("main_dock_tower.png", "main_dock_crane.png"):
            s = self._match_template_score(screen, tpl_name, self.ROUTE_DOCK_ROI)
            if s is not None and s >= self.ROUTE_DOCK_THRESHOLD:
                self._route_resume_hits += 1
                break
        else:
            self._route_resume_hits = 0
            return
        if self._route_resume_hits < 2:
            return
        self._route_resume_hits = 0
        self._route_pause_active = False
        self._route_back_clicks = 0
        self.paused = False
        self._note_pause_end()
        # 与 resume() 相同的计时复位，防止恢复后立即触发防卡死
        self.last_seen_main_interface_time = time.time()
        self.last_periodic_check_time = 0.0
        self.last_window_close_time = time.time()
        self.log("▶️ [航线检测] 已回到主界面，自动恢复运行")

    def _probe_touch_activity(self):
        """采样 3 秒设备输入事件，判断玩家是否正在触摸屏幕。

        返回 True=有触摸, False=无触摸, None=探测失败（不参与空闲判定）。
        returncode 124 为设备端 timeout 正常截断。"""
        if not self.adb:
            return None
        try:
            r = self.adb.run_cmd(["shell", "timeout", "3", "getevent", "-ql"], timeout=8)
        except Exception:
            return None
        if r is None:
            return None
        if getattr(r, "returncode", 1) not in (0, 124):
            return None
        out = r.stdout.decode("utf-8", "ignore") if getattr(r, "stdout", None) else ""
        return any(line.strip() for line in out.splitlines())

    def _check_route_auto_back(self):
        """暂停等待循环内：航线页无操作超时则点左上角返回键送玩家回主界面。

        空闲判定基于 getevent 触摸采样（任何触摸都会刷新空闲计时），
        最多点 3 次返回键；期间主界面锚点命中则由 _check_route_resume 正常恢复。"""
        if not self.adb or self.route_back_minutes <= 0:
            return
        now = time.time()
        if now >= self._route_next_input_probe:
            self._route_next_input_probe = now + 5.0
            activity = self._probe_touch_activity()
            if activity:
                self._route_last_input_time = now
            elif activity is None:
                return
        if now - self._route_last_input_time < self.route_back_minutes * 60:
            return
        if now - self._route_own_click_time < 6.0:
            return  # 刚点过返回键，这段窗口内采样到的输入可能是自己的
        if self._route_back_clicks >= 3:
            return  # 已放弃：保持暂停，等玩家自行回到主界面
        self._route_back_clicks += 1
        self._route_own_click_time = time.time()
        self.log(f"🛫 [航线检测] 航线管理界面无操作超过 {self.route_back_minutes} 分钟，自动返回主界面（第 {self._route_back_clicks}/3 次）")
        try:
            self.adb.click(self.ROUTE_BACK_X, self.ROUTE_BACK_Y, random_offset=3)
        except Exception as e:
            self.log(f"🛫 [航线检测] 返回键点击失败: {e}")

    def _periodic_15s_check(self, force_initial_filter_check=False, screen=None):
        """每 ~8s 一次的兜底检查。screen 传调用方刚截的那帧：这一段原本最多要
        自己再截 13 张，而 scan_and_process 每圈本来就截了一帧新的。"""
        now = time.time()
        if not force_initial_filter_check and now - self.last_periodic_check_time < 8.0:
            return
        self.last_periodic_check_time = now

        # 1. 检测主界面
        if self._main_anchor_on(screen):
            self.last_seen_main_interface_time = time.time()
            # 认机场只许在主界面锚点命中的那一帧上做（findings §6：徽章 md5 只在
            # 主界面有效，列表页/标题页同坐标是别的东西）
            self._airport_identity_check(screen)
            # 轮转同理：能看见主界面才说明"现在走得开"，切换本身会离开这个界面很久
            if self._airport_rotation_check():
                # 轮转刚切完机场（离开又回到主界面，约 30s），手里这帧已是切换前的旧帧，
                # 不能再拿它判视角/筛选——否则会用旧机场的筛选状态去点按钮，把刚按新机场
                # 设好的右栏又改坏。塔台判定状态已按新机场清零并排了延后复查（见
                # _reinit_tower_for_airport），右栏交给下一圈 _filter_recheck_pending 用新帧补查。
                return
        else:
            if not self._recover_non_main_interface(screen):
                return
            screen = self.adb.get_screenshot_cached(max_age_ms=50)
            if screen is None:
                return

        # 1.5 2D/3D 视角切换检测（点过切换就不能再用旧帧）
        frame = None if self._ensure_view_mode(screen) else screen

        # 2. 中间领奖区防卡死：快速扫描（最多5次）
        rx, ry, rw, rh = self.REGION_REWARD_RECOVERY
        for _ in range(5):
            if frame is None:
                frame = self.adb.get_screenshot()
            screen = frame
            if screen is None:
                break
            roi = screen[ry:ry + rh, rx:rx + rw]
            clicked = False
            for btn in self.REWARD_FLOW_BUTTONS:
                res = self.adb.locate_image(self.icon_path + btn, confidence=0.65, screen_image=roi)
                if res:
                    self.log(f"🚨 [15s周期检测] 在领奖区域内发现 {btn}，点击恢复...")
                    self.adb.click(res[0] + rx, res[1] + ry, random_offset=6)
                    self.sleep(0.3)
                    clicked = True
                    break
            if not clicked:
                break
            frame = None          # 点过恢复按钮，画面已经变了

        # 3. 筛选状态检查 - 识图版
        if not self._main_anchor_on(frame):
            return
        screen = self._ensure_filter_menu_open(frame)
        if screen is None:
            return

        filter_state = self._detect_filter_state(screen)
        mode1_state = self.FILTER_MODE_STATES['mode1']
        mode2_state = self.FILTER_MODE_STATES['mode2']
        is_mode1 = self._filter_state_matches(filter_state, mode1_state)
        is_mode2 = self._filter_state_matches(filter_state, mode2_state)
        is_mode3 = self.enable_no_takeoff_mode and self._matches_filter_mode3(screen)

        if self.enable_no_takeoff_mode:
            strategy = self._get_no_takeoff_strategy()
            if strategy == 'landing_stand_cycle':
                current_side = self._get_mode3_side(screen) if is_mode3 else None
                if current_side != self._no_takeoff_cycle_side:
                    side_name = '待降落' if self._no_takeoff_cycle_side == 'landing' else '停机坪'
                    self.log(f"📋 [不起飞] 应用{side_name}筛选")
                    want_arrival = (self._no_takeoff_cycle_side == 'landing')
                    mode3_state = {
                        'arrival': want_arrival, 'ground': not want_arrival,
                        'departure': False, 'pending': True
                    }
                    self._apply_filter_state(mode3_state)
            else:
                if not is_mode2:
                    self.log("📋 [不起飞] stand_only → 切换停机坪筛选")
                    self._apply_filter_state(mode2_state)
            return

        if self.enable_filter_stand_only_when_tower_open and all(self._tower_active_slots):
            if not is_mode2:
                self.log("📋 [筛选] 塔台全开，强制切换至模式2(仅停机位)...")
                self._apply_filter_state(mode2_state)
            return

        if (not self.enable_filter_stand_only_when_tower_open) and all(self._tower_active_slots) and is_mode2:
            self.log("📋 [筛选] 已关闭塔台全开仅停机位，恢复模式1(仅待处理)...")
            self._apply_filter_state(mode1_state)
            return

        if not any(self._tower_active_slots) and not self._tower_disabled:
            # 槽位账为 0 且没确认过关闭 = 状态未知。未知时右栏不管是什么形状（全 OFF、
            # 收起、被弹窗盖住）都应该拉回模式1；只认「恰好是 mode2」会让这段静默空转。
            # 这里不写 _tower_disabled：那会把「没读到过」冒充成「已确认关闭」，
            # 真关闭由塔台读数自己决定。
            if not is_mode1:
                self.log("📋 [筛选] 塔台状态未初始化，默认切换至仅待处理...")
                self._apply_filter_state(mode1_state)
            return

        need_mode1_only = self._tower_off_force_mode1
        if need_mode1_only and not is_mode1:
            self.log("📋 [筛选] 切换至仅待处理... (塔台已关闭)")
            self._apply_filter_state(mode1_state)
            return

        if is_mode1 or is_mode2:
            return
        self.log("📋 [筛选] 状态异常，默认切换至仅待处理...")
        self._apply_filter_state(mode1_state)

# -*- coding: utf-8 -*-
"""WoaBot 的 stand_tasks（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

import random
import time


class BotStandTasksMixin:
    def handle_stand_task(self, target_pos=None):
        self.sleep(0.1)
        if not self._verify_and_redirect('status_stand.png'): return True
        self.log(">>> [任务] 处理停机位队列...")
        _stand_deadline = time.time() + 30.0
        while time.time() < _stand_deadline:
            self._check_running()
            # 地勤那一路一圈只截一帧、重试才换帧。以前 check_global_staff() 和
            # _read_task_cost() 都空手调用，各自在每个回退区里重新截屏 —— 一次
            # 失败读最多 12 张截图，0.9s 的闸根本不够排队（真机 9/9 都是
            # 「闸内未跑完」，7 次停在第 2 区）。
            # 下面读花费前会再截一张：那是"贴住当前屏幕"，不是回到每区各截一屏。
            frame = self.adb.get_screenshot()
            avail_staff = None
            is_read_success = False
            for _ in range(3):
                val = self.check_global_staff(screen_image=frame)
                if val is not None and val < 900:
                    avail_staff = val
                    is_read_success = True
                    self._update_staff_tracker(val)
                    break
                self.sleep(0.12)
                # 重试要换新帧：读的是同一份像素的话，三次重试等于一次
                nf = self.adb.get_screenshot()
                if nf is not None:
                    frame = nf
            if avail_staff is None:
                self.log("⚠️ 无法读取地勤人数，尝试盲做")
                self._update_staff_tracker(None)
                avail_staff = 999
                is_read_success = False
            # 花费读取要贴着"此刻的屏幕"。上面那一帧从截出来到这里已经被地勤读取消耗了
            # 1~3 秒：真机 00:12→00:45 的 8/8 次失败全是「帧离群被丢弃 0/3」，而补来的两帧
            # 彼此只差 0~31 个像素（屏幕早停了，是我们拿着旧帧）；换成共识帧，探针就在
            # 闸后第 3/6 区读出 8。多截这一帧实测 0.05s，比一次盲做便宜得多。
            fresh = self.adb.get_screenshot()
            required_cost = self._read_task_cost(
                screen_image=fresh if fresh is not None else frame)
            self._stat_last_required_cost = required_cost
            if required_cost is None:
                if self._perform_stand_action_sequence(force_verify=not is_read_success):
                    self.log("   -> 盲做成功")
                    self.stand_skip_index = 0
                    self.doing_task_forbidden_until = time.time() + 6.0
                    self.next_list_refresh_time = time.time() + 6.0
                    return True
                else:
                    if self.in_staff_shortage_mode:
                        self.log("🛑 盲做触发人员不足")
                        self.close_window()
                        if self._try_get_bonus_staff():
                            self.stand_skip_index = 0
                            return True
                    self.stand_skip_index += 1
                    return False
            self.log(f"   -> 需求: {required_cost}+1 | 可用: {avail_staff}")

            if avail_staff >= (required_cost + 1):
                self.in_staff_shortage_mode = False
                self._next_staff_recovery_probe_time = 0.0
                green_screen = self.adb.get_screenshot()
                if self._locate_on_screen('green_dot.png', green_screen, region=self.REGION_GREEN_DOT):
                    self.log("   -> ✅ 地勤人员充足，开始分配")
                    if self._perform_stand_action_sequence(force_verify=not is_read_success):
                        self.log("   -> 地勤保障开始成功")
                        self.stand_skip_index = 0
                        self.doing_task_forbidden_until = time.time() + 6.0
                        self.next_list_refresh_time = time.time() + 6.0
                        return True
                    else:
                        if not self.in_staff_shortage_mode:
                            self.log("   -> 操作未成功，跳过本架")
                            self.stand_skip_index += 1
                            return False
                else:
                    self.log("   -> ⚠️ 人员充足但未检测到绿点，跳过")
                    self.close_window()
                    return False

            self.log(f"🛑 人力不足 (缺 {required_cost + 1 - avail_staff})，跳过本架尝试下一架")
            self.close_window()
            if self._try_get_bonus_staff():
                self.log("   -> 领取成功，重试")
                self.stand_skip_index = 0
                return True
            # 逐架跳过而非全局阻断：仅跳过当前不能满足的飞机
            self.stand_skip_index += 1
            # 连续3架以上都失败才进入全局短缺模式，且冷却日志避免刷屏
            if self.stand_skip_index >= 3:
                self.in_staff_shortage_mode = True
                self._next_staff_recovery_probe_time = time.time() + self._staff_recovery_probe_interval
                now_ts = time.time()
                last_log = getattr(self, '_last_staff_shortage_log_ts', 0.0)
                if now_ts - last_log > 8.0:  # 8秒内不重复刷短缺日志
                    self.log(f"🛑 连续 {self.stand_skip_index} 架均人力不足，进入短缺模式，{self._staff_recovery_probe_interval}s 后探测恢复")
                    self._last_staff_shortage_log_ts = now_ts
            self.last_known_available_staff = avail_staff
            return False

    def handle_ice_task(self, target_pos=None):
        self.sleep(0.2)
        if not self._verify_and_redirect('status_ice.png'): return True
        self.log(">>> [任务] 处理除冰...")
        ice_timeout = 1.0 if getattr(self.adb, 'screenshot_method', 'adb') in ('nemu_ipc', 'uiautomator2') else 3.0
        if self.wait_and_click('start_ice.png', timeout=ice_timeout, click_wait=0.5):
            self.log("   -> 除冰开始")
            return True
        self.log("⚠️ 未找到除冰按钮")
        self.close_window()
        return False

    def handle_repair_task(self, target_pos=None):
        self.sleep(0.2)
        self.log(">>> [任务] 处理维修/维护...")
        action_buttons = ['go_repair.png', 'start_repair.png', 'start_general.png']
        start_time = time.time()
        repair_timeout = 1.0 if getattr(self.adb, 'screenshot_method', 'adb') in ('nemu_ipc', 'uiautomator2') else 3.0
        while time.time() - start_time < repair_timeout:
            self._check_running()
            screen = self.adb.get_screenshot()
            if screen is None: continue
            bx, by, bw, bh = self.REGION_BOTTOM_ROI
            roi_img = screen[by:by + bh, bx:bx + bw]
            for btn in action_buttons:
                res = self.adb.locate_image(self.icon_path + btn, confidence=0.8, screen_image=roi_img)
                if res:
                    abs_x = res[0] + bx
                    abs_y = res[1] + by
                    self.adb.click(abs_x, abs_y)
                    self.log(f"   -> ✅ 维护开始 ({btn})")
                    self.sleep(0.5)
                    if btn == 'start_repair.png':
                        self._check_running()
                        s2 = self.adb.get_screenshot()
                        if s2 is not None:
                            roi2 = s2[by:by + bh, bx:bx + bw]
                            res2 = self.adb.locate_image(self.icon_path + 'go_repair.png', confidence=0.8, screen_image=roi2)
                            if res2:
                                self.adb.click(res2[0] + bx, res2[1] + by)
                                self.log("   -> ✅ 点击 go_repair")
                                self.sleep(0.5)
                    return True
            time.sleep(0.1)
        self.log("⚠️ 未找到维修按钮")
        self.close_window()
        return False

    def _try_get_bonus_staff(self):
        if not self.enable_bonus_staff: return False
        now = time.time()
        if now < self.next_bonus_retry_time: return False
        self.log(">>> [福利] 开始领取流程...")
        if self.find_and_click('top_ground_staff.png', wait=0.8):
            self.adb.click(800, 580)
            self.sleep(2.0)
            if self.wait_and_click('get_staff.png', timeout=2.0, click_wait=1.0, confidence=0.7):
                self.log("   -> ✅ 领取成功！")
                self.sleep(2.0)
                self.next_bonus_retry_time = time.time() + (2 * 60 * 60)
                # back.png 偏移量减小
                self.find_and_click('back.png', wait=0.5, random_offset=2)
                self.sleep(3.0)
                return True
            else:
                self.log("   -> 未找到领取按钮")
                self.next_bonus_retry_time = time.time() + (15 * 60)
                # back.png 偏移量减小
                self.find_and_click('back.png', wait=0.5, random_offset=2)
                self.sleep(3.0)
                return True
        self.log("❌ 未找到顶部地勤图标")
        self.next_bonus_retry_time = time.time() + (15 * 60)
        return False

    def _perform_stand_action_sequence(self, force_verify=False):
        if self.slide_min_duration >= self.slide_max_duration:
            rand_duration = self.slide_min_duration
        else:
            rand_duration = random.randint(self.slide_min_duration, self.slide_max_duration)

        start_x = int(random.gauss(494, 5))
        start_y = int(random.gauss(574, 5))
        end_x = random.randint(800, 900)
        end_y = int(random.gauss(574, 5))

        self.log(f"   -> [动作] 拟人滑块: ({start_x},{start_y})->({end_x},{end_y}) 耗时:{rand_duration}ms")
        self.adb.swipe(start_x, start_y, end_x, end_y, duration_ms=rand_duration)

        self.sleep(0.1)
        agent_x = int(random.gauss(803, 5))
        agent_y = int(random.gauss(646, 5))
        self.adb.click(agent_x, agent_y)
        self.sleep(0.3)

        if self.safe_locate('insufficient_ground_staff.png', confidence=0.7):
            self.log("🛑 警告：人员不足 (盲操作后检测)")
            self.in_staff_shortage_mode = True
            self.last_known_available_staff = 0
            self.close_window()
            return False

        should_skip = self.enable_skip_staff and (not force_verify)
        if should_skip:
            self.log("   -> [极速] 跳过地勤验证")
        else:
            if self.enable_skip_staff and force_verify:
                self.log("   -> [安全] 地勤人数未知，强制执行验证")
            self.sleep(0.2)
            check_x, check_y = 63, 546
            b, g, r = self.adb.get_pixel_color(check_x, check_y)
            target_b, target_g, target_r = 153, 220, 96
            diff = abs(b - target_b) + abs(g - target_g) + abs(r - target_r)
            is_green = diff < 100

            if is_green:
                self.log("   -> [颜色检测] ✅ 通过")
            else:
                self.log(f"   -> [颜色检测] ❌ 失败 (diff={diff})")

            is_success_icon = self.safe_locate('stand_agent_true.png', confidence=0.85)
            if is_success_icon:
                self.log("   -> [图标检测] ✅ 通过")
            else:
                self.log("   -> [图标检测] ❌ 失败")
            if not (is_green and is_success_icon):
                self.log("🛑 验证失败：颜色或图标未通过")
                if self.safe_locate('insufficient_ground_staff.png', confidence=0.7):
                    self.log("   -> 原因：发现了人员不足警告，跳过本架")
                    self.stand_skip_index += 1
                    if self.stand_skip_index >= 3:
                        self.in_staff_shortage_mode = True
                        self._next_staff_recovery_probe_time = time.time() + self._staff_recovery_probe_interval
                self.close_window()
                return False

        if self.wait_and_click('start_ground_support.png', timeout=2.0, click_wait=0):
            self._stat_stand_count += 1
            self._stat_session_stand_count += 1
            cost = self._stat_last_required_cost
            if cost is not None:
                add_staff = cost + 1
                self._stat_stand_staff += add_staff
                self._stat_session_stand_staff += add_staff
            self.sleep(0.5)
            return True
        else:
            if self.safe_locate('insufficient_ground_staff.png', confidence=0.7):
                self.log("🛑 警告：人员不足 (寻找开始按钮时)，跳过本架")
                self.stand_skip_index += 1
                if self.stand_skip_index >= 3:
                    self.in_staff_shortage_mode = True
                    self._next_staff_recovery_probe_time = time.time() + self._staff_recovery_probe_interval
            self.close_window()
            return False

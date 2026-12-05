# -*- coding: utf-8 -*-
"""WoaBot 的 task_scan（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

from core import tasks
from simple_ocr import StopSignal
import cv2
import numpy as np
import random
import time


class BotTaskScanMixin:
    def _task_key(self, task):
        """任务身份键，拼法在 core.tasks.task_key。"""
        return tasks.task_key(task)

    def _is_task_on_cooldown(self, task):
        key = self._task_key(task)
        until = self._task_fail_cooldown.get(key, 0.0)
        return time.time() < until

    def _mark_task_failed(self, task):
        key = self._task_key(task)
        self._task_fail_cooldown[key] = time.time() + self._task_fail_cooldown_sec

    def _cleanup_task_cooldown(self):
        now = time.time()
        expired = [k for k, v in self._task_fail_cooldown.items() if v <= now]
        for k in expired:
            self._task_fail_cooldown.pop(k, None)

    def _execute_task(self, task, screen=None):
        # 短缺模式下跳过冗余日志，减少 I/O 卡顿
        if not (self.in_staff_shortage_mode and task['type'] == 'stand'):
            self.log(f"识别结果: {task['name']} (分数: {task['score']:.2f})")
        self.adb.click(task['center'][0] + 60, task['center'][1], random_offset=8)
        # handler 是无参调用的（target_pos 从来没传进去），所以把这一架的列表位置
        # 和**扫描那一帧上的卡片正面哈希**记在这里，给进场的弱标签当身份用。
        # 哈希必须取自"扫到这条候选的那一帧"：handler 里再截图就晚了，列表会重排。
        self._current_task = {'type': task['type'], 'name': task['name'],
                              'center': tuple(task['center']),
                              'card': (self._card_identity(screen, task['center'])
                                       if screen is not None else None)}
        try:
            result = task['handler']()
        except (StopSignal, KeyboardInterrupt, SystemExit):
            raise
        except TypeError:
            result = task['handler'](None)

        if result:
            self._task_fail_cooldown.pop(self._task_key(task), None)
            return True

        self._mark_task_failed(task)
        self.log(f"📋 [调度] 当前任务未满足，自动切换下一任务: {task['name']}")
        return False

    def _scan_tasks_ultra_fast(self, screen):
        """超快速任务检测：单帧内并行匹配所有任务类型，返回匹配列表。
        
        优化要点：
        1. 复用截图缓存，不重复抓取
        2. 单次遍历所有模板，避免多次 matchTemplate 调用
        3. 仅扫描任务列表 ROI 列（60px 宽），大幅减少计算量
        """
        lx, ly, lw, lh = self.LIST_ROI_X, 0, self.LIST_ROI_W, self.LIST_ROI_H
        if screen.shape[1] < lx + lw or screen.shape[0] < lh:
            return []
        list_roi = screen[ly:ly+lh, lx:lx+lw]

        all_matches = []
        for name, tmpl in self.task_templates.items():
            if tmpl is None:
                continue
            try:
                res = cv2.matchTemplate(list_roi, tmpl, cv2.TM_CCOEFF_NORMED)
            except Exception:
                continue

            # 动态阈值：根据图标类型微调
            base_conf = 0.70
            if 'doing' in name:
                base_conf = 0.76
            elif 'approach' in name:
                base_conf = 0.68
            elif 'stand' in name:
                base_conf = 0.72

            ys, xs = np.where(res >= base_conf)
            if len(xs) == 0:
                # 宽松回退
                fallback = max(base_conf - 0.06, 0.62)
                ys, xs = np.where(res >= fallback)

            bucket = {}
            for x, y in zip(xs, ys):
                key = (int(x) // 8, int(y) // 8)
                score = float(res[y, x])
                old = bucket.get(key)
                if old is None or score > old['score']:
                    bucket[key] = {
                        'center': (int(x) + tmpl.shape[1] // 2 + lx, int(y) + tmpl.shape[0] // 2),
                        'score': score,
                        'name': name,
                    }
            all_matches.extend(bucket.values())

        if not all_matches:
            return []

        # 按行分组取最高分
        all_matches.sort(key=lambda d: d['center'][1])
        final = []
        i = 0
        while i < len(all_matches):
            row = [all_matches[i]]
            anchor_y = all_matches[i]['center'][1]
            j = i + 1
            while j < len(all_matches) and abs(all_matches[j]['center'][1] - anchor_y) <= 24:
                row.append(all_matches[j])
                j += 1
            best = max(row, key=lambda d: d['score'])
            if self.enable_skip_unassigned:
                name, score = self._match_unassigned_slot(screen, best['center'][1])
                if score >= self.UNASSIGNED_MATCH_CONF:
                    self._log_unassigned_skip(best, name, score)
                    i = j
                    continue
                # 放行：负样本分低于阈值，这一行仍要进 final —— 补一行真实分值供判死
                self._log_unassigned_pass(best, name, score)
            final.append(best)
            i = j
        return final

    def _map_task_to_handler(self, match_info):
        """将匹配结果映射到处理函数和任务类型。"""
        name = match_info['name']
        mapping = {
            'pending_ice.png':     ('ice',     self.handle_ice_task,         'task_ice'),
            'pending_repair.png':  ('repair',  self.handle_repair_task,      'task_repair'),
            'pending_doing.png':   ('doing',   self.handle_vehicle_check_task, 'task_doing'),
            'pending_approach.png':('approach',self.handle_approach_task,    'task_approach'),
            'pending_taxiing.png': ('taxiing', self.handle_taxiing_task,     'task_taxiing'),
            'pending_takeoff.png': ('takeoff', self.handle_takeoff_task,     'task_takeoff'),
            'pending_stand.png':   ('stand',   self.handle_stand_task,       'task_stand'),
        }
        t_type, handler, module = mapping.get(name, ('other', None, None))
        if module and not self._is_module_enabled(module):
            return None
        return {
            'type': t_type,
            'handler': handler,
            'score': match_info['score'],
            'name': name,
            'center': match_info['center'],
        }

    def scan_and_process(self):
        """智能秒级扫描：状态机驱动 + 截图缓存 + 超快速任务检测。
        
        流程：
        1. 获取截图（缓存复用）
        2. 快速状态检测 → 弹窗/过渡态立即处理
        3. 仅在主界面执行任务扫描
        4. 匹配到任务即刻执行
        """
        # 使用缓存截图，同一帧内所有检测共享
        screen = self.adb.get_screenshot_cached(max_age_ms=30)
        if screen is None:
            self._scan_screenshot_fails += 1
            if self._scan_screenshot_fails >= 5:
                self.log(f"⚠️ [连接] 截图连续{self._scan_screenshot_fails}次失败，尝试重建...")
                self._scan_screenshot_fails = 0
                try:
                    self.adb.connect()
                    self.adb._start_persistent_shell()
                except Exception as e:
                    self.log(f"⚠️ [连接] ADB 重连异常: {e}")
                self.sleep(1.0)
            return False
        self._scan_screenshot_fails = 0

        # ── 阶段 0：快速状态检测 ──
        state = self._quick_detect_state(screen)

        # 弹窗 → 秒处理
        if state == self.STATE_POPUP:
            self._handle_popup_state(screen)
            self.sleep(0.03)
            return True

        # 非主界面（过渡/未知/塔台菜单）→ 尝试关窗回归主界面
        if state == self.STATE_TOWER_MENU:
            self.log("⚡ [状态] 检测到塔台菜单，关闭回归主界面")
            self._close_tower_menu(fast=True)
            return True

        if state == self.STATE_TASK_DETAIL:
            # 已在任务详情中，由各 handler 内部处理，此处仅做界面恢复
            self._check_and_recover_interface(current_screen=screen)
            return False

        if state != self.STATE_MAIN:
            # 过渡态或未知态 → 周期性检查 + 尝试关窗
            self._periodic_15s_check(screen=screen)
            if self._check_and_perform_auto_delay(screen):
                return True
            return False

        # ── 阶段 1：主界面常规维护 ──
        self._check_and_recover_interface(current_screen=screen)
        self._periodic_15s_check(screen=screen)
        self._cleanup_task_cooldown()

        # ── 阶段 2：红灯最高优先级 ──
        if self._check_and_perform_auto_delay(screen):
            return True

        # ── 阶段 3：实时地勤检测（绿点快速预检 + OCR）──
        now = time.time()
        staff_check_interval = 0.6 if (self.in_staff_shortage_mode or self.stand_skip_index > 0) else 1.2
        if now - self.last_staff_check_time > staff_check_interval:
            fast_staff_ok = (self._locate_on_screen('green_dot.png', screen,
                              region=self.REGION_GREEN_DOT) is not None)
            if fast_staff_ok and not self.in_staff_shortage_mode and self.stand_skip_index == 0:
                self.last_staff_check_time = now
            else:
                staff_val = self.check_global_staff(screen_image=screen)
                self._update_staff_tracker(staff_val)
                self.last_staff_check_time = now
                # 短缺恢复检测：地勤恢复到充足水平自动退出短缺模式
                if self.in_staff_shortage_mode or self.stand_skip_index > 0:
                    prev = self.last_checked_avail_staff
                    if staff_val is not None:
                        should_recover = False
                        if prev != -1 and staff_val != prev:
                            self.log(f"✅ [实时] 地勤变化 ({prev}→{staff_val})，恢复执行")
                            should_recover = True
                        elif staff_val >= 15:
                            self.log(f"✅ [实时] 地勤充足 ({staff_val})，恢复执行")
                            should_recover = True
                        else:
                            req = self._stat_last_required_cost
                            if req is not None and staff_val >= (req + 1):
                                self.log(f"✅ [实时] 地勤满足需求 ({staff_val}>={req+1})，恢复执行")
                                should_recover = True
                        if should_recover:
                            self.in_staff_shortage_mode = False
                            self.stand_skip_index = 0
                            self._next_staff_recovery_probe_time = 0.0
                        self.last_checked_avail_staff = staff_val

        # ── 阶段 4：超快速任务扫描 ──
        raw_matches = self._scan_tasks_ultra_fast(screen)
        tasks = []
        for m in raw_matches:
            mapped = self._map_task_to_handler(m)
            if mapped:
                tasks.append(mapped)

        if not tasks:
            if not self._no_candidate_closed:
                self._no_candidate_closed = True
                self.close_window()
            return False

        self._no_candidate_closed = False

        # 分离 Doing 任务（高优先级）
        doing_tasks = [t for t in tasks if t['type'] == 'doing']
        other_tasks = [t for t in tasks if t['type'] != 'doing']

        # Doing 任务优先秒处理
        if not self.enable_no_takeoff_mode:
            for dt in doing_tasks:
                if self.paused:  # 架次边界响应暂停（暂停检查只在主循环顶部，批处理循环内须自查）
                    return False
                if time.time() <= self.doing_task_forbidden_until:
                    continue
                if self._is_task_on_cooldown(dt):
                    continue
                self.log(f"⚡ [秒处理] Doing 任务 (分数:{dt['score']:.2f})")
                if self._execute_task(dt, screen):
                    return True

        # 构建有效候选
        valid = []
        skips = self.stand_skip_index
        for t in other_tasks:
            if self.enable_no_takeoff_mode:
                # 不起飞模式下所有非 Doing 任务都有效
                if t['type'] == 'stand':
                    if self.in_staff_shortage_mode:
                        if time.time() < self._next_staff_recovery_probe_time:
                            continue
                        self._next_staff_recovery_probe_time = time.time() + self._staff_recovery_probe_interval
                    elif skips > 0:
                        skips -= 1
                        continue
            if self._is_task_on_cooldown(t):
                continue
            valid.append(t)

        if not valid:
            if self.enable_no_takeoff_mode:
                strat = self._get_no_takeoff_strategy()
                if strat == 'landing_stand_cycle':
                    self._toggle_no_takeoff_cycle_side(reason="当前分组无任务")
                    self._periodic_15s_check(force_initial_filter_check=True)
            if not self._no_candidate_closed:
                self._no_candidate_closed = True
                self.close_window()
            return False

        self._no_candidate_closed = False

        # 随机排序（可选）
        if self.enable_random_task and len(valid) > 1:
            if random.random() < 0.8:
                first = random.choice(valid[:min(3, len(valid))])
            else:
                rest = valid[min(3, len(valid)):]
                first = random.choice(rest if rest else valid[:1])
            ordered = [first] + [t for t in valid if t is not first]
        else:
            ordered = valid

        # 列表刷新冷却
        if 0 < self.next_list_refresh_time - time.time() < 0.6:
            self.sleep(self.next_list_refresh_time - time.time() + 0.3)
            return False

        # 执行任务
        for task in ordered:
            # 架次边界必须自查暂停，和上面 Doing 循环是同一件事：暂停检查只在主循环
            # 顶部（_do_main_loop 开头的 _check_paused），而这里一列候选可能有十几架。
            # 短缺模式下最明显 —— handle_stand_task 人力不足时走的是
            # 「stand_skip_index += 1；return False」（跳过这架试下一架），
            # 于是按了暂停它还要把整列走完才停手。
            if self.paused:
                return False
            if self._execute_task(task, screen):
                return True
        return False

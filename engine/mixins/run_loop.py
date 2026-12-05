# -*- coding: utf-8 -*-
"""WoaBot 的 run_loop（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

from core import SIDEBAR_CATEGORIES
from simple_ocr import StopSignal
import gc
import threading
import time
import traceback


class BotRunLoopMixin:
    def _check_running(self):
        if not self.running:
            raise StopSignal()

    def _check_paused(self):
        """暂停时阻塞等待，直到恢复运行或停止。"""
        if not self.paused:
            return
        # 暂停时重置界面检测计时，避免恢复后立即触发防卡死
        self.last_seen_main_interface_time = time.time()
        self.last_periodic_check_time = 0.0
        while self.paused and self.running:
            # 「离开游戏自动暂停」触发时，在等待循环里继续探测前台，回到游戏自动恢复
            if self._leave_pause_active and self.enable_leave_auto_pause:
                self._check_game_foreground()
            # 「航线管理界面自动暂停」：等待玩家回到主界面后恢复。
            # 开启前台检测时先确认仍在游戏内，防止切出游戏后因残帧误恢复
            if self._route_pause_active and self.enable_route_pause:
                if self.enable_leave_auto_pause:
                    self._check_game_foreground()
                if self._route_pause_active and not self._leave_pause_active:
                    self._check_route_resume()
                    # 恢复成功则不再考虑自动返回
                    if self._route_pause_active:
                        self._check_route_auto_back()
            time.sleep(0.15)
        if not self.running:
            raise StopSignal()
        # 走出暂停 = 这段时间屏幕归玩家，右栏收没收起、该用哪个模式都不能拿旧状态说话。
        # 只置旗标不在这儿动手：本函数是主循环的第一句，那会儿还没过弹窗保护。
        self._filter_recheck_pending = True
        self._note_pause_end()

    def stop(self):
        self.running = False
        self._stop_requested = True
        self.paused = False  # 停止时清除暂停状态
        self._tower_paused_at = 0.0
        self._leave_pause_active = False
        self._route_pause_active = False
        self._route_back_clicks = 0
        self.log(">>> 正在停止脚本...")
        self._print_session_stats()
        self._save_stats_to_csv()
        self.next_bonus_retry_time = 0
        adb_ref = getattr(self, 'adb', None)
        if adb_ref:
            threading.Thread(target=self._async_close_adb, args=(adb_ref,), daemon=True).start()
        # 清理模板缓存与强制 GC，释放多开场景下的内存占用
        try:
            if adb_ref:
                adb_ref._template_cache.clear()
        except Exception:
            pass
        import gc
        gc.collect()

    def _note_pause_begin(self):
        """记录暂停起点；deadline 的顺延统一在 _note_pause_end 里算。"""
        if self._tower_paused_at <= 0:
            self._tower_paused_at = time.time()

    def _note_pause_end(self):
        """从暂停回到运行：按暂停时长顺延塔台 deadline，不带着过期时刻冲出去。

        选项 b（顺延暂停时长）：暂停开始时 deadline 还没到期，就整体后移 paused_seconds，
        剩余时间保持不变；但最多只推到「现在 + 一个续延间隔」。暂停开始时已经过期的
        （2026-11-22 13:20:44 现场那种），顺延后仍是过去 → 至少推到 now + TOWER_DEFER_SEC，
        绝不当圈触发。deadline 为 0（未初始化）时不动，交给 _check_tower_countdown
        自己的初始化/退避路径。_check_paused 的阻塞语义不碰，只在走出暂停后调用。
        """
        started = self._tower_paused_at
        self._tower_paused_at = 0.0
        if started <= 0 or self._tower_delay_deadline <= 0:
            return
        now = time.time()
        paused_for = max(0.0, now - started)
        if paused_for <= 0:
            return
        deadline = self._tower_delay_deadline
        new_deadline = deadline + paused_for
        if new_deadline <= now:
            new_deadline = now + self.TOWER_DEFER_SEC
        if deadline > started:
            interval_sec = self._delay_interval_minutes() * 60
            new_deadline = min(new_deadline, now + interval_sec)
        self._tower_delay_deadline = new_deadline
        self.log("🗼 [塔台] 暂停 %.0fs，续延检查顺延到 %.0fs 后"
                 % (paused_for, new_deadline - now))

    def pause(self):
        """暂停脚本运行，保留所有状态，可通过 resume() 恢复。"""
        if not self.running:
            return
        if self.paused:
            return
        self._note_pause_begin()
        self.paused = True
        self.log("⏸️ [暂停] 脚本已暂停，点击「继续」恢复运行")

    def resume(self):
        """恢复暂停的脚本。"""
        if not self.running:
            return
        if not self.paused:
            return
        self.paused = False
        self._leave_pause_active = False
        self._route_pause_active = False
        self._route_back_clicks = 0
        # 重置界面检测计时，防止暂停期间累计的"未检测到主界面"触发防卡死
        self.last_seen_main_interface_time = time.time()
        self.last_periodic_check_time = 0.0
        self.last_window_close_time = time.time()
        # 界面线程只置旗标（这里截图点击会抢工作线程的设备，也会卡住界面）
        self._filter_recheck_pending = True
        self.log("▶️ [继续] 脚本已恢复运行")
        self._note_pause_end()

    def _main_loop(self):
        crash = None
        try:
            self._do_main_loop()
        except StopSignal:
            pass
        except (KeyboardInterrupt, SystemExit):
            raise
        except BaseException as exc:
            crash = exc
            self._write_thread_crash_report()
            traceback.print_exc()
        finally:
            self._finish_run(crash)

    def _do_main_loop(self):
        self._run_start_time = time.time()
        self._stat_date = time.strftime("%Y-%m-%d")
        self._stats_flushed = False
        self._stop_requested = False
        self._stop_notified = False
        self.log("[DEBUG] 主循环线程已启动")
        self.sleep(0.3)
        self.last_periodic_check_time = 0.0
        # 每小时醒目公告定时器（首次启动后 1 小时触发）
        self._next_hourly_notice_time = time.time() + 3600.0
        # 启动时显示赞助公告
        self._show_startup_banner()
        if self.enable_no_takeoff_mode:
            self._no_takeoff_cycle_side = 'landing'
            self._no_takeoff_cycle_next_switch_time = time.time() + self._no_takeoff_switch_interval
        # 启动这一趟槽位账还是 0/4，_init_tower_countdown 要到下面才跑；续延开着时
        # _periodic_15s_check 会撞进「状态未知」的静默出口。先把右栏强制拉回模式1，
        # 再按原样跑它负责的主界面锚点/视角/机场检查——两件事都保留，不新增别的行为。
        self._force_switch_filter_mode1()
        self._periodic_15s_check(force_initial_filter_check=True)
        if self.enable_no_takeoff_mode:
            self._schedule_no_takeoff_auto_logout()
        if self.enable_standalone_logout:
            self._schedule_standalone_logout()
        # 启动时读取塔台倒计时
        try:
            self._init_tower_countdown()
        except StopSignal:
            raise
        except Exception as e:
            self.log(f"🗼 [塔台] ⚠️ 初始化塔台失败: {e}，跳过")
            self._tower_disabled = True
            self._tower_detection_state = "unknown"
        idle_count = 0
        gc_counter = 0
        while self.running:
            try:
                # ── 暂停检查（最高优先级）──
                self._check_paused()

                # ── 离开游戏自动暂停：前台包名检测（内部 2s 节流）──
                if self.enable_leave_auto_pause:
                    self._check_game_foreground()

                # ── 航线管理界面自动暂停：玩家接手保护（内部 1.5s 节流，连续 2 次确认）──
                if self.enable_route_pause and self._check_route_interface():
                    continue
                
                if self._handle_server_error_popup():
                    idle_count = 0
                    continue

                # 刚从暂停回来：先补查一次右侧筛选栏再干活。右栏收起时任务列表整片
                # 都是错的，这一趟排在最前；启动那一趟在进循环前已经跑过了。
                if self._filter_recheck_pending:
                    self._filter_recheck_pending = False
                    self.log("🔬 [筛选] 刚从暂停回来，先补查一次右栏")
                    self._periodic_15s_check(force_initial_filter_check=True)

                # ── 类别轮换（最高优先级，每轮主循环都检查）──
                now_ts = time.time()
                # 优先处理来自 set_category_processing 的"切回全部"请求
                if self._pending_switch_to_all:
                    self._pending_switch_to_all = False
                    self._switch_to_category(-1)
                elif self.enable_category_processing:
                    any_enabled = any(self.category_selection.get(c["key"], False) for c in SIDEBAR_CATEGORIES)
                    if any_enabled and now_ts >= self._next_category_switch_time:
                        enabled_count = sum(1 for c in SIDEBAR_CATEGORIES if self.category_selection.get(c["key"], False))
                        if enabled_count >= 2:
                            idx, label = self._cycle_to_next_category()
                            self._next_category_switch_time = now_ts + self.category_cycle_interval
                            self.log(f"📂 [类别] 切换处理类别 → {label}")
                        else:
                            # 仅 1 个类别 → 确保选中，不进入轮换循环
                            self._cycle_to_next_category()
                    elif not any_enabled and self._current_category_index != -1:
                        self._switch_to_category(-1)
                elif self._current_category_index != -1:
                    self._switch_to_category(-1)
                now_date = time.strftime("%Y-%m-%d")
                if self._stat_date and now_date != self._stat_date:
                    a, d, sc, ss = self._stat_approach, self._stat_depart, self._stat_stand_count, self._stat_stand_staff
                    self._add_stats_to_csv_date(self._stat_date, a, d, sc, ss)
                    if a + d + sc > 0:
                        self.log(f"[统计] 已跨 0 点，将 {self._stat_date} 的统计写入 CSV（进场 {a} / 离场 {d} / 地勤 {sc} 架 {ss} 人次）")
                    self._stat_approach = 0
                    self._stat_depart = 0
                    self._stat_stand_count = 0
                    self._stat_stand_staff = 0
                    self._stat_date = now_date
                if self._is_module_enabled('lifecycle'):
                    now_ts = time.time()
                    # 请求切换回模式1（来自配置变更）
                    if self._request_switch_mode1:
                        self._request_switch_mode1 = False
                        self._force_switch_filter_mode1()
                    # 不起飞模式：轮切定时切换
                    if (self.enable_no_takeoff_mode and
                        self._get_no_takeoff_strategy() == 'landing_stand_cycle' and
                        now_ts >= self._no_takeoff_cycle_next_switch_time):
                        self._toggle_no_takeoff_cycle_side(reason="定时切换")
                        self._periodic_15s_check(force_initial_filter_check=True)
                    # 不起飞模式：自动小退
                    if (self.enable_no_takeoff_mode and
                        self._no_takeoff_auto_logout_next_time > 0 and
                        now_ts >= self._no_takeoff_auto_logout_next_time):
                        self.log("📋 [不起飞] 到达自动小退间隔，执行小退")
                        self._do_no_takeoff_small_logout()
                        self._schedule_no_takeoff_auto_logout()
                    # 独立小退
                    if (self.enable_standalone_logout and
                        self._standalone_logout_next_time > 0 and
                        now_ts >= self._standalone_logout_next_time):
                        self.log("📋 [小退] 独立小退触发")
                        self._do_no_takeoff_small_logout()
                        self._schedule_standalone_logout()
                # 塔台倒计时：故意放在生命周期门外面判断 —— 续延开关开着却被模块关吃掉的话，
                # 启动初始化那句「马上尝试全部激活」就永远兑不了（2026-11-01 现场）。
                if self._tower_check_should_run() and self._check_tower_countdown():
                    idle_count = 0
                    continue
                # 自动领取金币：同样是独立开关，跟着 modules 走的话会被模块门吃掉；
                # 它自己只在到期那一圈进店，整段是原子子流程，不插进别的任务中途。
                if self._gold_check_should_run() and self._check_gold_shop():
                    idle_count = 0
                    continue
                did_work = self.scan_and_process() if self._is_module_enabled('scanner') else False
                if did_work:
                    # 任务完成 → 极速继续扫描
                    self.sleep(0.008)
                    idle_count = 0
                else:
                    if self._is_module_enabled('idle_recovery'):
                        # 自适应空闲：短缺模式下放宽间隔降低 CPU
                        if self.in_staff_shortage_mode:
                            self.sleep(0.06)
                        else:
                            self.sleep(0.030)
                        idle_count += 1
                        # 约 1.5s 无任务 → 关窗防止卡在过渡界面
                        if idle_count >= 50:
                            self.close_window()
                            idle_count = 0
                    else:
                        self.sleep(0.020)
                        idle_count = 0
                # GC 频率降低，减少卡顿感
                gc_counter += 1
                if gc_counter > 200:
                    gc.collect()
                    gc_counter = 0
            except StopSignal:
                self.log(">>> [系统] 停止指令，终止...")
                break
            except (KeyboardInterrupt, SystemExit):
                break
            except Exception as e:
                # 出现异常，打印堆栈
                traceback.print_exc()
                error_msg = f"❌ 运行出错: {e}"
                self.log(error_msg)
                
                # 如果连续出错，主动触发系统的异常处理逻辑（生成报告并重启或停止）
                self.consecutive_errors += 1
                
                if self.consecutive_errors >= 6:
                    self.log("🛑 检测到持续报错，脚本将终止运行以防止僵死状态")
                    self._write_thread_crash_report()
                    self.running = False
                    break
                
                try:
                    self.sleep(1.5)
                except (StopSignal, KeyboardInterrupt, SystemExit):
                    break
                except Exception:
                    break
            else:
                # 如果成功运行一轮，重置连续错误计数
                self.consecutive_errors = 0
        self.log(">>> 脚本已完全停止")
        try:
            if hasattr(self, 'adb') and self.adb:
                self.adb.close()
        except Exception:
            pass

    def _finish_run(self, crash=None):
        """工作线程的唯一出口：置停止标志、落当天统计、通知 GUI。

        以前崩溃时这三件事都没做，界面会一直停在「运行中」并拒绝再次启动，
        跑了几小时的统计也随进程一起丢掉。
        """
        self.running = False
        try:
            self._save_stats_to_csv()
        except Exception:
            traceback.print_exc()
        if crash is not None:
            try:
                self.log(f"🛑 [异常] 主循环已退出: {crash}")
            except Exception:
                pass
        # 手动停止、或别处已经通知过（防卡死自动停机），都不再重复通知 GUI
        if self._stop_requested or self._stop_notified or not self.config_callback:
            return
        try:
            self.config_callback("bot_stopped",
                                 f"主循环异常退出：{crash}" if crash else "主循环已结束")
        except Exception:
            pass

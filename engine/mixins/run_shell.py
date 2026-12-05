# -*- coding: utf-8 -*-
"""WoaBot 的 run_shell（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

from core import OFFICIAL_REPO_NAME
import random
import sys
import time


class BotRunShellMixin:
    def _show_startup_banner(self):
        """输出醒目公告（GUI 终端自动渲染为金色加粗，跨平台兼容）。"""
        W = 58  # 框内宽度（两个 ║ 之间的字符数）
        B = lambda s: f"║{s:<{W}}║"  # 左对齐自动补齐到 W 宽度

        self.log("")
        self.log(f"╔{'═' * W}╗")
        self.log(B(""))
        self.log(B("  ⭐  WOA AutoBot — 永久免费开源项目"))
        self.log(B(""))
        self.log(B("  若本脚本对您有帮助，可以去 GitHub 给作者点一个 Star 哦~"))
        self.log(B(""))
        self.log(B(f"  官方仓库：github.com/{OFFICIAL_REPO_NAME}"))
        self.log(B(""))
        self.log(B("  感谢您的使用，本工具将努力为您提供稳定服务！"))
        self.log(B(""))
        self.log(f"╚{'═' * W}╝")
        self.log("")

    def log(self, message):
        if not message or not str(message).strip():
            return
        try:
            print(message)
        except (KeyboardInterrupt, SystemExit):
            raise
        except Exception:
            pass
        if self.log_callback:
            try:
                self.log_callback(message)
            except (KeyboardInterrupt, SystemExit):
                raise
            except Exception:
                pass

        if not self.enable_anti_stuck:
            return

        # 【核心修正】智能防卡死逻辑
        # 1. 过滤掉恢复日志本身，防止递归触发
        if "防卡死" in message: return
        # 类别切换/配置日志含 ⚠️（如"⚠️ 机队"），不触发防卡死
        if "[类别]" in message or "📂" in message: return

        # 2. 统计警告次数
        if "⚠️" in message or "超时" in message:
            self.consecutive_timeout_count += 1
        elif "✅" in message or "成功" in message:
            self.consecutive_timeout_count = 0

        # 3. 触发条件：连续告警超过阈值 + 冷却时间已过
        if self.consecutive_timeout_count >= self._anti_stuck_warn_threshold:
            if time.time() - self.last_recovery_time > 16:
                self._record_anti_stuck_trigger("检测到连续多次卡顿，尝试紧急寻找领奖图标")
                self.consecutive_timeout_count = 0
                self.last_recovery_time = time.time()
                self._attempt_emergency_reward_recovery()
            else:
                self.consecutive_timeout_count = 0  # 冷却中，暂时重置

    def random_sleep(self, min_s, max_s):
        self._check_running()
        self.sleep(random.uniform(min_s, max_s))
        self._check_running()

    def sleep(self, seconds):
        end_time = time.time() + seconds
        while time.time() < end_time:
            self._check_running()
            remaining = end_time - time.time()
            sleep_time = min(0.1, remaining)
            if sleep_time > 0: time.sleep(sleep_time)

    def close_window(self):
        if self.adb is None:
            return
        self.adb.double_click(self.CLOSE_X, self.CLOSE_Y, random_offset=30)
        self.last_window_close_time = time.time()
        self.sleep(0.05)

    def _write_thread_crash_report(self):
        """gui_launcher 不在本仓库，崩溃报告模块恒不可用；保留原兜底日志（不碰 tkinter）。"""
        exc_type, exc_value, _ = sys.exc_info()
        self.log(f"🛑 [严重错误] 崩溃报告模块不可用: {exc_type.__name__ if exc_type else 'Unknown'}: {exc_value}")

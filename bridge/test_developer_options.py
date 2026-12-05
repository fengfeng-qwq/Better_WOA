# -*- coding: utf-8 -*-
"""开发者选项桥侧接线：只读观察配置与运行态报告。"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
os.environ["WOA_DATA_DIR"] = ""
import bridge  # noqa: E402
import engine_glue as glue  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


class FakeBot:
    def __init__(self):
        self.running = True
        self.adb = None
        self._stat_session_approach = 0
        self._stat_session_depart = 0
        self._stat_session_stand_count = 0
        self._stat_session_stand_staff = 0
        self._run_start_time = None
        self.target_device = "fake"
        self.airport_rotation_plan = None
        self.airport_current = None
        self.paused = False

    def tower_status(self):
        return {"state": "unknown"}

    def _tower_check_should_run(self):
        return False

    def __getattr__(self, name):
        if name.startswith("set_"):
            return lambda *args, **kwargs: None
        raise AttributeError(name)


def main():
    print("=== 1) 只读观察归启动生效 ===")
    check("developer_dry_run_enabled" in glue.NEEDS_RESTART,
          "developer_dry_run_enabled 必须归 needs_restart")
    check(glue.apply_one(FakeBot(), "developer_dry_run_enabled",
                         {"developer_dry_run_enabled": True}) == "needs_restart",
          "运行中切换只读观察返回 needs_restart")

    print("=== 2) 启动配置映射到既有 WOA_DRY_RUN ===")
    old = os.environ.get("WOA_DRY_RUN")
    try:
        glue.apply_config_to_bot(FakeBot(), {"developer_dry_run_enabled": True})
        check(os.environ.get("WOA_DRY_RUN") == "1", "开启时写入 WOA_DRY_RUN=1")
        glue.apply_config_to_bot(FakeBot(), {"developer_dry_run_enabled": False})
        check("WOA_DRY_RUN" not in os.environ, "关闭时移除 WOA_DRY_RUN")
        os.environ["WOA_DRY_RUN"] = "1"
        glue.apply_config_to_bot(FakeBot(), {})
        check(os.environ.get("WOA_DRY_RUN") == "1",
              "缺键时保留手动环境变量，不破坏既有调试入口")
    finally:
        if old is None:
            os.environ.pop("WOA_DRY_RUN", None)
        else:
            os.environ["WOA_DRY_RUN"] = old

    print("=== 3) runtime.stats 报告实际只读状态 ===")
    old_sink = bridge.sink
    old_bot = bridge._bot
    try:
        bridge.sink = type("Sink", (), {"dropped": 0, "dropped_frames": 0,
                                        "enqueued": 0})()
        bot = FakeBot()
        bridge._bot = bot
        check(bridge.m_runtime_stats({}).get("dry_run") is False,
              "未连接 controller 时报告 false")
        bot.adb = type("Adb", (), {"dry_run": True})()
        check(bridge.m_runtime_stats({}).get("dry_run") is True,
              "controller 只读时报告 true")
        bridge._bot = None
        check(bridge.m_runtime_stats({}).get("dry_run") is False,
              "无 bot 时也报告 false")
    finally:
        bridge.sink = old_sink
        bridge._bot = old_bot

    print("\n%s" % ("全部通过" if not fails else "失败 %d 项:\n - %s"
                    % (len(fails), "\n - ".join(fails))))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())

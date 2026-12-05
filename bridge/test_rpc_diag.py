# -*- coding: utf-8 -*-
"""RPC 关键诊断：白名单、脱敏、开关与普通用户不可见标记。"""
import contextlib
import io
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
os.environ["WOA_DATA_DIR"] = ""
import bridge  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


class FakeSink:
    def __init__(self):
        self.responses = []

    def respond(self, rid, result=None, error=None):
        self.responses.append((rid, result, error))
        return True

    def notify(self, method, params=None):
        return True


def main():
    print("=== 1) 只记录关键方法 ===")
    for method in ("bot.start", "bot.stop", "bot.pause", "config.apply",
                   "config.save", "device.connect", "airports.put"):
        check(bridge.rpc_diag_should_log(method), "%s 应记录" % method)
    for method in ("runtime.stats", "runtime.status", "hello", "airports.get"):
        check(not bridge.rpc_diag_should_log(method), "%s 不应记录" % method)
    check(bridge.rpc_diag_should_log("runtime.stats", full=True),
          "显式全量 trace 可覆盖白名单")

    print("=== 2) 敏感字段脱敏 ===")
    brief = bridge.rpc_diag_brief("config.apply", {"changes": {
        "mobile_notify_webhook": "https://secret.example/hook",
        "mobile_notify_keyword": "kw",
        "auto_delay_enabled": True,
    }})
    check("secret.example" not in brief and "kw" not in brief,
          "webhook 与 keyword 不得原样出现")
    check("***" in brief, "脱敏字段要有明确占位")
    check("auto_delay_enabled" in brief and "true" in brief,
          "普通配置项仍要可诊断")

    print("=== 3) dispatch 开关与输出 ===")
    old_sink = bridge.sink
    old_enabled = bridge._rpc_diagnostics_enabled
    old_method = bridge.METHODS.get("config.apply")
    old_trace = os.environ.get("WOA_RPC_TRACE")
    try:
        bridge.sink = FakeSink()
        bridge.METHODS["config.apply"] = lambda p: {"applied": ["auto_delay_enabled"]}
        os.environ.pop("WOA_RPC_TRACE", None)

        bridge._rpc_diagnostics_enabled = False
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            bridge.dispatch({"jsonrpc": "2.0", "id": 1,
                             "method": "config.apply", "params": {}})
        check(out.getvalue() == "", "关闭时不输出 RPC 诊断")

        bridge._rpc_diagnostics_enabled = True
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            bridge.dispatch({"jsonrpc": "2.0", "id": 2,
                             "method": "config.apply", "params": {"changes": {
                                 "mobile_notify_webhook": "https://secret.example/hook"}}})
        text = out.getvalue()
        check(">>> [RPC]" in text, "开启后输出带 RPC 标记")
        check("secret.example" not in text, "dispatch 路径也要脱敏")
        check(len(bridge.sink.responses) == 2, "响应照常返回")
    finally:
        bridge.sink = old_sink
        bridge._rpc_diagnostics_enabled = old_enabled
        if old_method is None:
            bridge.METHODS.pop("config.apply", None)
        else:
            bridge.METHODS["config.apply"] = old_method
        if old_trace is None:
            os.environ.pop("WOA_RPC_TRACE", None)
        else:
            os.environ["WOA_RPC_TRACE"] = old_trace

    print("=== 4) 配置保存与热应用接通开关 ===")
    sandbox = tempfile.mkdtemp(prefix="rpc_diag_", dir=os.path.join(ROOT, "..", "tmp"))
    old_data_dir = os.environ.get("WOA_DATA_DIR")
    old_enabled = bridge._rpc_diagnostics_enabled
    try:
        os.environ["WOA_DATA_DIR"] = sandbox
        bridge._rpc_diagnostics_enabled = False
        result = bridge.m_config_save({
            "data": {"developer_rpc_diagnostics_enabled": True},
            "merge": True,
        })
        check(result.get("error") is None, "配置保存成功")
        check(bridge._rpc_diagnostics_enabled is True, "保存后立即接通 RPC 诊断")
        bridge._rpc_diagnostics_enabled = False
        bridge.m_config_apply({"changes": {
            "developer_rpc_diagnostics_enabled": True,
        }})
        check(bridge._rpc_diagnostics_enabled is True,
              "引擎未运行时 apply 也要接通桥级开关")
        bridge._rpc_diagnostics_enabled = False
        bridge.m_config_load({})
        check(bridge._rpc_diagnostics_enabled is True,
              "启动加载配置后恢复 RPC 诊断")
        bridge.m_config_save({
            "data": {"developer_rpc_diagnostics_enabled": False},
            "merge": True,
        })
        bridge._rpc_diagnostics_enabled = True
        bridge.m_config_load({})
        check(bridge._rpc_diagnostics_enabled is False,
              "加载关闭配置后恢复关闭")
    finally:
        bridge._rpc_diagnostics_enabled = old_enabled
        if old_data_dir is None:
            os.environ.pop("WOA_DATA_DIR", None)
        else:
            os.environ["WOA_DATA_DIR"] = old_data_dir
        shutil.rmtree(sandbox, ignore_errors=True)

    print("\n%s" % ("全部通过" if not fails else "失败 %d 项:\n - %s"
                    % (len(fails), "\n - ".join(fails))))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())

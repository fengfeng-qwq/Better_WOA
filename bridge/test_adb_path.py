# -*- coding: utf-8 -*-
"""ADB 路径选择回归：只验证路径决策，绝不连接真实设备。"""
import io
import os
import sys
import tempfile
from contextlib import contextmanager
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, HERE)

import adb_controller  # noqa: E402
import engine_glue as glue  # noqa: E402

fails = []


def check(ok, msg):
    print(("  ok   " if ok else "  FAIL ") + msg)
    if not ok:
        fails.append(msg)


@contextmanager
def adb_environment(mumu_path):
    """只替换模拟器发现与日志出口；路径选择和控制器构造都跑真实实现。"""
    real_path = adb_controller.CURRENT_ADB_PATH
    real_find = adb_controller.AdbController._find_mumu_adb
    real_out = sys.stdout
    buf = io.StringIO()
    adb_controller.AdbController._find_mumu_adb = staticmethod(lambda: mumu_path)
    sys.stdout = buf
    try:
        yield buf
    finally:
        sys.stdout = real_out
        adb_controller.AdbController._find_mumu_adb = real_find
        adb_controller.CURRENT_ADB_PATH = real_path


def new_controller_path():
    """构造无设备控制器并取它实际冻结的路径，不启动任何子进程。"""
    ctrl = adb_controller.AdbController(target_device=None, instance_id=99)
    try:
        return ctrl.adb_path
    finally:
        # close() 会发 adb forward；这里只清测试实例注册表。
        if ctrl in adb_controller._adb_instances:
            adb_controller._adb_instances.remove(ctrl)


@contextmanager
def discovery_environment(appdata, bundled=None, path_adb=None):
    """隔离自动发现读取的环境与目录；只调用真实 find_adb_executable。"""
    saved_env = {key: os.environ.get(key) for key in ("APPDATA", "PATH")}
    saved_resource = adb_controller.get_bundled_resource_path
    saved_frozen = getattr(sys, "frozen", None)
    try:
        if appdata is None:
            os.environ.pop("APPDATA", None)
        else:
            os.environ["APPDATA"] = appdata
        os.environ["PATH"] = os.path.dirname(path_adb) if path_adb else ""
        adb_controller.get_bundled_resource_path = lambda rel: (
            bundled if rel == os.path.join("adb_tools", adb_controller.ADB_EXE_NAME)
            else saved_resource(rel))
        sys.frozen = False
        yield
    finally:
        for key, value in saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        adb_controller.get_bundled_resource_path = saved_resource
        if saved_frozen is None:
            del sys.frozen
        else:
            sys.frozen = saved_frozen


def test_user_adb_discovery(tmp):
    appdata = os.path.join(tmp, "roaming")
    path_adb = os.path.join(tmp, "path_adb", "adb.EXE")
    user_adb = os.path.join(appdata, "Better_WOA", "adb", "adb.exe")
    bundled = os.path.join(tmp, "missing_bundled_adb.exe")
    for path in (user_adb, path_adb):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as stream:
            stream.write(b"x")

    with discovery_environment(appdata, bundled, path_adb):
        got = adb_controller.find_adb_executable()
    check(got == user_adb, "用户目录 adb 必须优先于 PATH（实得 %r）" % got)
    with open(user_adb, "rb") as stream:
        check(stream.read() == b"x", "发现逻辑必须只读，不得改动用户目录 adb")

    os.remove(user_adb)
    with discovery_environment(appdata, bundled, path_adb):
        got = adb_controller.find_adb_executable()
    check(got == path_adb, "用户目录 adb 不存在时必须回退 PATH（实得 %r）" % got)

    with open(user_adb, "wb"):
        pass
    with discovery_environment(appdata, bundled, path_adb):
        got = adb_controller.find_adb_executable()
    check(got == path_adb, "用户目录 adb 为零字节时必须视为不存在（实得 %r）" % got)

    with discovery_environment(None, bundled, path_adb):
        got = adb_controller.find_adb_executable()
    check(got == path_adb, "APPDATA 未设置时必须继续 PATH（实得 %r）" % got)

    bundled = os.path.join(tmp, "bundled_adb.exe")
    with open(bundled, "wb") as stream:
        stream.write(b"x")
    with discovery_environment(appdata, bundled, path_adb):
        got = adb_controller.find_adb_executable()
    check(got == bundled, "内置 adb 仍必须优先于用户目录（实得 %r）" % got)


def main():
    tmp_root = os.path.join(ROOT, "tmp")
    os.makedirs(tmp_root, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="woa_adb_path_", dir=tmp_root) as tmp:
        test_user_adb_discovery(tmp)

        custom = os.path.join(tmp, "custom_adb.exe")
        mumu = os.path.join(tmp, "mumu_adb.exe")
        for path in (custom, mumu):
            with open(path, "wb"):
                pass

        with adb_environment(mumu):
            glue.try_mumu_adb("127.0.0.1:16384", {"adb_path": custom})
            got = new_controller_path()
        check(got == custom, "有效自定义 ADB 必须优先于 MuMu 自动发现（实得 %r）" % got)

        missing = os.path.join(tmp, "missing_adb.exe")
        with adb_environment(mumu):
            glue.try_mumu_adb("127.0.0.1:16384", {"adb_path": missing})
            got = new_controller_path()
        check(got == mumu, "失效自定义 ADB 必须回退到 MuMu 自动发现（实得 %r）" % got)

        with adb_environment(mumu):
            glue.try_mumu_adb("127.0.0.1:5555", {"adb_path": custom})
            got = new_controller_path()
        check(got == custom, "非 MuMu 设备也必须使用有效自定义 ADB（实得 %r）" % got)

        with adb_environment(None):
            glue.apply_adb_path_config({"adb_path": custom})
            glue.try_mumu_adb("127.0.0.1:5555", {"adb_path": ""})
            got = new_controller_path()
        check(got == adb_controller.DEFAULT_ADB_PATH,
              "留空必须清除上一份自定义 ADB，不能继续沿用旧路径（实得 %r）" % got)

        bundled = os.path.join(tmp, "bundled_adb.exe")
        with open(bundled, "wb"):
            pass

        real_resource = adb_controller.get_bundled_resource_path
        real_run = adb_controller.safe_subprocess_run
        real_popen = adb_controller.subprocess.Popen
        real_sleep = adb_controller.time.sleep
        real_discover = adb_controller.discover_all_serials_and_ports

        class RunResult:
            def __init__(self, stdout):
                self.stdout = stdout
                self.stderr = b""

        def fake_run(cmd, **kwargs):
            # 用不同回包让真实扫描选择逻辑自己暴露它选了哪份 adb。
            serial = "custom-device" if os.path.basename(cmd[0]) == "custom_adb.exe" else "bundled-device"
            out = "List of devices attached\n%s\tdevice\n" % serial
            return RunResult(out.encode("utf-8"))

        def no_popen(*args, **kwargs):
            raise FileNotFoundError("测试禁止启动设备进程")

        try:
            adb_controller.get_bundled_resource_path = lambda rel: (
                bundled if rel == os.path.join("adb_tools", adb_controller.ADB_EXE_NAME)
                else real_resource(rel))
            adb_controller.safe_subprocess_run = fake_run
            adb_controller.subprocess.Popen = no_popen
            adb_controller.time.sleep = lambda seconds: None
            adb_controller.discover_all_serials_and_ports = lambda: ([], [16384])
            with adb_environment(None):
                scanned = glue.scan_devices({"adb_path": custom})
        finally:
            adb_controller.get_bundled_resource_path = real_resource
            adb_controller.safe_subprocess_run = real_run
            adb_controller.subprocess.Popen = real_popen
            adb_controller.time.sleep = real_sleep
            adb_controller.discover_all_serials_and_ports = real_discover
        check(scanned["devices"] == ["custom-device"],
              "真实扫描选择逻辑必须优先自定义 ADB，而不是内置 ADB（实得 %r）" % scanned["devices"])

        import bridge as bridge_mod

        class FakeBot:
            def __init__(self):
                self.target_device = None
                self.running = False
                self.paused = False
                self.airport_current = None
                self.gold_store = None
                self.started_path = None

            def set_device(self, serial):
                self.target_device = serial

            def start(self):
                # 真 WoaBot 是在 start() 里构造 AdbController；这里只替换设备/线程边界。
                self.started_path = new_controller_path()
                self.running = True

        bot = FakeBot()
        saved = {name: getattr(bridge_mod, name) for name in
                 ("_cfg_now", "_cfg_with_profile", "get_bot", "airports",
                  "gold_store", "emit_state")}
        saved_apply = bridge_mod.glue.apply_config_to_bot
        try:
            bridge_mod._cfg_now = lambda: {"adb_path": custom, "public_adb_targets": ""}
            bridge_mod._cfg_with_profile = lambda: {"adb_path": custom}
            bridge_mod.get_bot = lambda: bot
            bridge_mod.glue.apply_config_to_bot = lambda bot, cfg: {}
            bridge_mod.airports = lambda: SimpleNamespace(current="HKG")
            bridge_mod.gold_store = lambda: SimpleNamespace()
            bridge_mod.emit_state = lambda **kwargs: None
            with adb_environment(mumu):
                started = bridge_mod.m_bot_start({"serial": "127.0.0.1:16384"})
        finally:
            for name, value in saved.items():
                setattr(bridge_mod, name, value)
            bridge_mod.glue.apply_config_to_bot = saved_apply
        check(started.get("running") is True and bot.started_path == custom,
              "启动链必须在创建控制器前应用自定义 ADB（回包 %r，实得 %r）" %
              (started, bot.started_path))

    print("\n%s" % ("ALL ADB-PATH TESTS PASS" if not fails else "FAILED: %r" % fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())

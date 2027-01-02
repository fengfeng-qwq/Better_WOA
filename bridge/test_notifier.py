# -*- coding: utf-8 -*-
"""通知分发器的离线用例：日志分类、节流去重、两个渠道的载荷与失败隔离、RPC 形状。

不碰设备、不发真实网络请求、不弹真实系统通知；全部用注入的假 sender 断言。
跑法：python bridge/test_notifier.py（非零退出码 = 用例失败）
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import notifier  # noqa: E402

notifier.sys._orig_frozen = getattr(notifier.sys, "frozen", False)
notifier.sys._orig_executable = notifier.sys.executable


class FakeClock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def make_hub(cfg=None, senders=None, clock=None):
    hub = notifier.NotificationHub(
        config_reader=lambda: cfg if cfg is not None else {},
        device_reader=lambda: "127.0.0.1:16384",
        clock=clock or FakeClock(),
    )
    if senders is not None:
        hub.senders = senders
    return hub


def drain(_hub, sent, n=2, timeout=2.0):
    deadline = time.time() + timeout
    while len(sent) < n and time.time() < deadline:
        time.sleep(0.01)
    return len(sent)


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def test_classify():
    cases = [
        ("🛑 [严重错误] 主循环炸了", "脚本严重错误", True),
        ("脚本异常退出：xxx", "脚本严重错误", True),
        ("❌ 运行出错: 设备断开", "脚本运行报错", False),
        ("检测到持续报错，停止脚本", "脚本已自动停止", True),
        ("[防卡死] 脚本已停止", "脚本已自动停止", True),
        ("自动停止：防卡死触发", "脚本已自动停止", True),
        (">>> [识别结果] 45/75", None, False),
        ("[防卡死] 警告一次", None, False),
        ("", None, False),
    ]
    for line, title, force in cases:
        got = notifier.classify_log(line)
        check(got == ((title, force) if title else None),
              "分类不符 %r：期望 (%r,%r)，实得 %r" % (line, title, force, got))
    # 同一次自动停止的两行日志不该各自发一条：停止事件由 force 路径负责
    check(notifier.classify_log("脚本已自动停止") is None, "普通停止行不该单独触发")


def test_defaults_off():
    cfg = dict(notifier.DEFAULT_CONFIG)
    for k, v in cfg.items():
        check(v is False or v == "" or v == "wecom",
              "默认配置 %s=%r 不是关闭态" % (k, v))
    check(cfg["windows_notify_enabled"] is False, "Windows 通知默认必须关")
    check(cfg["mobile_notify_enabled"] is False, "手机通知默认必须关")


def test_throttle_and_dedup():
    clock = FakeClock()
    sent = []
    hub = make_hub(
        cfg={"mobile_notify_enabled": True, "windows_notify_enabled": True,
             "mobile_notify_webhook": "https://example.invalid/hook"},
        senders={"webhook": lambda title, detail, force: sent.append(("webhook", title)),
                 "windows": lambda title, detail, force: sent.append(("windows", title))},
        clock=clock,
    )
    hub.on_log("❌ 运行出错: 第一条")
    check(drain(hub, sent, 2) == 2 and len(sent) == 2,
          "首次应发两个渠道，实得 %r" % (sent,))
    clock.t += 5
    hub.on_log("❌ 运行出错: 第一条")
    time.sleep(0.05)
    check(len(sent) == 2, "25 秒节流窗口内不该再发，实得 %r" % (sent,))
    # 同签名、过了 25 秒但没过 90 秒：一条新错误也不能重发
    clock.t += 30
    hub.on_log("❌ 运行出错: 第一条")
    time.sleep(0.05)
    check(len(sent) == 2, "90 秒同签名去重内不该再发，实得 %r" % (sent,))
    # 过了 90 秒同签名可再发
    clock.t += 70
    hub.on_log("❌ 运行出错: 第一条")
    check(drain(hub, sent, 4) == 4 and len(sent) == 4,
          "超过 90 秒后应可再发，实得 %r" % (sent,))
    # force 绕过节流和去重
    clock.t += 1
    hub.on_log("🛑 [严重错误] 崩了")
    check(drain(hub, sent, 6) == 6 and
          sorted(sent[-2:]) == [("webhook", "脚本严重错误"), ("windows", "脚本严重错误")],
          "force 事件未绕过节流：%r" % (sent,))


def test_gated_by_switches():
    sent = []
    hub = make_hub(
        cfg={"mobile_notify_enabled": False, "windows_notify_enabled": False},
        senders={"webhook": lambda *a: sent.append("webhook"),
                 "windows": lambda *a: sent.append("windows")},
    )
    hub.on_log("❌ 运行出错: 关着的时候不该发")
    check(sent == [], "所有开关关闭时不该发任何通知：%r" % (sent,))
    # 只开 Windows，不填 Webhook
    hub2 = make_hub(
        cfg={"windows_notify_enabled": True, "mobile_notify_enabled": True},
        senders={"webhook": lambda *a: sent.append("webhook"),
                 "windows": lambda *a: sent.append("windows")},
    )
    hub2.on_log("❌ 运行出错: 只有 Windows 开着")
    check(drain(hub2, sent, 1) == 1 and sent == ["windows"],
          "没填 Webhook 时只应发 Windows：%r" % (sent,))


def test_webhook_payload():
    captured = []
    hub = make_hub(
        cfg={"mobile_notify_enabled": True,
             "mobile_notify_provider": "dingtalk",
             "mobile_notify_webhook": "https://example.invalid/hook",
             "mobile_notify_keyword": "WOA"},
        senders={"webhook": lambda title, detail, force: captured.append((title, detail)),
                 "windows": lambda *a: None},
        clock=FakeClock(),
    )
    hub._device = lambda: "emulator-5554"
    hub.on_log("❌ 运行出错: 断线", force=True)
    check(drain(hub, captured, 1) == 1 and len(captured) == 1,
          "应命中 webhook：%r" % (captured,))
    title, body = captured[0]
    check(title == "脚本运行报错", "标题不对：%r" % (title,))
    cfg = hub._config()
    msg = notifier.build_message(
        cfg["mobile_notify_provider"],
        "%s\n[WOA AutoBot] %s\n时间: ...\n设备: emulator-5554\n详情: %s" % (
            cfg["mobile_notify_keyword"], title, body))
    check(msg["text"]["content"].startswith("WOA\n[WOA AutoBot] 脚本运行报错\n"),
          "关键词或头不对：%r" % (msg,))
    check("设备: emulator-5554" in msg["text"]["content"] and
          "详情: ❌ 运行出错: 断线" in msg["text"]["content"],
          "正文缺设备或详情：%r" % (msg,))
    check(msg == {"msgtype": "text", "text": {"content": msg["text"]["content"]}},
          "企业微信/钉钉 text 载荷不对：%r" % (msg,))


def test_toast_xml_escape():
    xml = notifier.build_toast_xml("脚本严重错误", 'A & B <tag> "x" \'y\'')
    check("A &amp; B &lt;tag&gt;" in xml, "XML 未转义：%r" % (xml,))
    check('template="ToastGeneric"' in xml, "Toast 模板不对")
    check("<text>脚本严重错误</text>" in xml, "标题丢失")


def test_channel_failure_isolated():
    calls = []

    def boom(*a):
        calls.append("webhook")
        raise RuntimeError("network down")

    hub = make_hub(
        cfg={"mobile_notify_enabled": True, "windows_notify_enabled": True,
             "mobile_notify_webhook": "https://example.invalid/hook"},
        senders={"webhook": boom,
                 "windows": lambda *a: calls.append("windows")},
    )
    hub.on_log("❌ 运行出错: 一个渠道炸了", force=True)
    for _ in range(200):
        if len(calls) == 2:
            break
        time.sleep(0.01)
    check(sorted(calls) == ["webhook", "windows"],
          "一个渠道失败不能挡住另一个：%r" % (calls,))
    check(hub.sent_count == 1, "失败渠道不应计入成功数：%d" % hub.sent_count)


def test_rpc_test_shape():
    hub = make_hub(
        cfg={"mobile_notify_enabled": False, "windows_notify_enabled": True,
             "mobile_notify_webhook": ""},
        senders={"webhook": lambda *a: None, "windows": lambda *a: None},
    )
    res = hub.test()
    check(set(res) == {"mobile", "windows", "message"}, "回包形状不对：%r" % (res,))
    check(res["mobile"] == "未启用", "关闭的渠道不该显示已发送：%r" % (res,))
    check(res["windows"] == "已发送", "开启的 Windows 渠道应发测试：%r" % (res,))


def test_rpc_test_channel_param():
    """channel 参数只测那一路；另一路即使开着也不发。"""
    sent = []
    hub = make_hub(
        cfg={"mobile_notify_enabled": True,
             "mobile_notify_webhook": "https://example.invalid/hook",
             "windows_notify_enabled": True},
        senders={"webhook": lambda *a: sent.append("webhook"),
                 "windows": lambda *a: sent.append("windows")},
    )
    res = hub.test("windows")
    check(res["mobile"] == "未启用", "只测 Windows 时 mobile 必须未启用：%r" % (res,))
    check(res["windows"] == "已发送", "Windows 应已发送：%r" % (res,))
    check(sent == ["windows"], "只测 Windows 时不应发 webhook：%r" % (sent,))
    sent.clear()
    res = hub.test("mobile")
    check(res["windows"] == "未启用", "只测手机时 Windows 必须未启用：%r" % (res,))
    check(res["mobile"] == "已发送", "手机应已发送：%r" % (res,))
    check(sent == ["webhook"], "只测手机时不应发 Windows：%r" % (sent,))
    sent.clear()
    res = hub.test()
    check(sorted(sent) == ["webhook", "windows"], "缺省应发两路：%r" % (sent,))
    res = hub.test("bogus")
    check(res["mobile"] == "未启用" and res["windows"] == "未启用",
          "未知 channel 等于不测：%r" % (res,))


def test_resolve_aumid_exe_path():
    """打包后必须用 exe 绝对路径作 AUMID，才能在 Windows 通知设置里单独配置。"""
    old = dict(os.environ)
    try:
        os.environ.pop("WOA_TOAST_AUMID", None)
        os.environ["WOA_EXE_PATH"] = r"D:\App\woa_better.exe"
        notifier.sys.frozen = True
        notifier.sys.executable = r"D:\App\woa_better.exe"
        check(notifier.resolve_aumid().lower().endswith("woa_better.exe"),
              "frozen 时未用 exe 路径作 AUMID")
        notifier.sys.frozen = False
        check(notifier.resolve_aumid() == r"D:\App\woa_better.exe",
              "开发期未用 WOA_EXE_PATH")
        os.environ["WOA_TOAST_AUMID"] = "CustomAumid"
        check(notifier.resolve_aumid() == "CustomAumid", "显式 AUMID 未生效")
    finally:
        notifier.sys.frozen = getattr(notifier.sys, "_orig_frozen", False)
        notifier.sys.executable = getattr(notifier.sys, "_orig_executable", sys.executable)
        os.environ.clear()
        os.environ.update(old)


def test_windows_toast_command_loads_winrt_types():
    """PowerShell 里 New-Object 前必须先加载 WinRT 类型，否则 rc=1。"""
    seen = {}

    class FakeRun:
        def __init__(self, cmd, **kw):
            seen["cmd"] = cmd

        returncode = 0
        stderr = ""
        stdout = ""

    old = notifier.subprocess.run
    notifier.subprocess.run = lambda cmd, **kw: FakeRun(cmd, **kw)
    try:
        notifier.send_windows_toast("脚本严重错误", 'A & B "x"', aumid="BetterWOA")
    finally:
        notifier.subprocess.run = old
    ps = seen["cmd"][-1]
    check(ps.count("ContentType=WindowsRuntime") >= 3,
          "没有先加载三个 WinRT 类型：%r" % (ps,))
    check("A &amp; B &quot;x&quot;" in ps, "正文未转义：%r" % (ps,))
    check("AddHours(12)" in ps, "缺过期时间：%r" % (ps,))
    check("CreateToastNotifier('BetterWOA')" in ps or
          "CreateToastNotifier('D:" in ps, "AUMID 丢失：%r" % (ps,))


def test_webhook_http_request_shape():
    """真实 send_webhook 的 HTTP 请求形状：POST + JSON text + keyword 前缀。"""
    seen = {}

    class FakeResp:
        def read(self):
            return b'{"errcode":0}'

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout, **kw):
        seen["req"] = req
        seen["timeout"] = timeout
        return FakeResp()

    old = notifier.urllib.request.urlopen
    notifier.urllib.request.urlopen = fake_urlopen
    try:
        notifier.send_webhook("https://example.invalid/hook", "脚本运行报错",
                              "断线", "dingtalk", "WOA", "dev1")
    finally:
        notifier.urllib.request.urlopen = old
    req = seen["req"]
    check(req.get_method() == "POST" and seen["timeout"] == 6,
          "请求方法或超时不对：%r %r" % (req.get_method(), seen["timeout"]))
    payload = json.loads(req.data.decode("utf-8"))
    check(payload["msgtype"] == "text", "载荷类型不对：%r" % (payload,))
    content = payload["text"]["content"]
    check(content.startswith("WOA\n[WOA AutoBot] 脚本运行报错\n") and
          "设备: dev1" in content and "详情: 断线" in content,
          "正文拼装不对：%r" % (content,))


def test_command_logs_not_notify():
    """反向门：普通流水行绝不能成为通知。"""
    sent = []
    hub = make_hub(
        cfg={"mobile_notify_enabled": True, "windows_notify_enabled": True,
             "mobile_notify_webhook": "https://example.invalid/hook"},
        senders={"webhook": lambda *a: sent.append("w"),
                 "windows": lambda *a: sent.append("win")},
    )
    for ln in ["识别结果: 45/75", ">>> [配置] 已保存", ">>> [RPC] #1 config.load",
               "📊 [状态监测] 轮=10 OCR帧=20"]:
        hub.on_log(ln)
    check(sent == [], "普通日志不该触发通知：%r" % (sent,))


def test_sink_hook_signature():
    """ProtocolSink 的 on_line 回调接口：只接日志文本，不碰协议帧。"""
    hub = make_hub(cfg={}, senders={"webhook": lambda *a: None,
                                    "windows": lambda *a: None})
    hub.on_line("❌ 运行出错: 来自 sink 的日志")
    check(hub.sent_count == 0, "全关时 sink 回调不该发通知")


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("PASS", name)
    print("ALL PASS")


def test_ensure_aumid_skips_non_exe():
    """非绝对路径（开发期回退的 BetterWOA 字符串）不写注册表。"""
    old = dict(os.environ)
    try:
        os.environ.pop("WOA_TOAST_AUMID", None)
        os.environ.pop("WOA_EXE_PATH", None)
        notifier.sys.frozen = False
        check(notifier.ensure_aumid_registered() is False,
              "非绝对路径不该注册 AUMID")
    finally:
        os.environ.clear()
        os.environ.update(old)

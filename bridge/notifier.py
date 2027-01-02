# -*- coding: utf-8 -*-
"""异常通知分发：从引擎日志识别异常，发到手机 Webhook 与 Windows 原生通知。

所有渠道默认关闭，必须由用户手动开启。参考老版 gui_launcher.py 的关键字映射、
节流去重与 Webhook 载荷，Windows Toast 参考 BetterGI 的分组与过期思路，
用系统 PowerShell 调 WinRT，不引入新依赖。
"""
import html
import json
import os
import sys
import subprocess
import threading
import time
import urllib.request

DEFAULT_CONFIG = {
    "mobile_notify_enabled": False,
    "mobile_notify_provider": "wecom",
    "mobile_notify_webhook": "",
    "mobile_notify_keyword": "",
    "windows_notify_enabled": False,
}

THROTTLE_SEC = 25.0
DEDUP_SEC = 90.0
WEBHOOK_TIMEOUT = 6

# (日志子串, 标题, 是否绕过节流)
_RULES = (
    ("🛑 [严重错误]", "脚本严重错误", True),
    ("脚本异常退出", "脚本严重错误", True),
    ("❌ 运行出错:", "脚本运行报错", False),
    ("检测到持续报错", "脚本已自动停止", True),
    ("[防卡死]", "脚本已自动停止", True),
    ("自动停止", "脚本已自动停止", True),
)


def classify_log(text):
    """返回 (标题, force) 或 None。只认明确的异常行，普通流水一律不通知。"""
    s = str(text or "")
    if not s:
        return None
    for needle, title, force in _RULES:
        if needle == "[防卡死]":
            if needle in s and "脚本已停止" in s:
                return title, force
            continue
        if needle == "自动停止":
            if needle in s and any(k in s for k in ("防卡死", "报错", "异常")):
                return title, force
            continue
        if needle in s:
            return title, force
    return None


def build_message(provider, content):
    """企业微信与钉钉机器人共用 text 消息体。"""
    return {"msgtype": "text", "text": {"content": content}}


def build_toast_xml(title, detail):
    """ToastGeneric XML：标题一行 + 正文一行，12 小时过期由调用方设置。"""
    lines = "".join("<text>%s</text>" % html.escape(part)
                    for part in (title, detail) if part)
    return ('<toast><visual><binding template="ToastGeneric">%s'
            '</binding></visual></toast>' % lines)


def _ps_quote(s):
    return "'" + str(s).replace("'", "''") + "'"


def send_webhook(webhook, title, detail, provider, keyword, device):
    content = "[WOA AutoBot] %s\n时间: %s\n设备: %s\n详情: %s" % (
        title, time.strftime("%Y-%m-%d %H:%M:%S"), device or "未选择", detail)
    if keyword:
        content = "%s\n%s" % (keyword, content)
    data = json.dumps(build_message(provider, content)).encode("utf-8")
    req = urllib.request.Request(
        webhook, data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    ctx_kwargs = {}
    if getattr(sys, "frozen", False):
        try:
            import certifi
            import ssl
            ctx_kwargs["context"] = ssl.create_default_context(cafile=certifi.where())
        except Exception:
            pass
    with urllib.request.urlopen(req, timeout=WEBHOOK_TIMEOUT, **ctx_kwargs) as resp:
        resp.read()


def resolve_aumid():
    """用当前 exe 路径作 AUMID，Windows「通知」设置里才会出现独立条目。

    自定义字符串（如 BetterWOA）虽然能把 Toast 写进系统数据库，但无法在系统
    设置里单独配置横幅/声音，桌面状态下常只静默进通知中心。
    """
    explicit = os.environ.get("WOA_TOAST_AUMID", "").strip()
    if explicit:
        return os.path.normpath(explicit)
    if getattr(sys, "frozen", False):
        return os.path.normpath(os.path.abspath(sys.executable))
    # 开发期从桥 Python 启动，没有打包 exe：退回给前端注入的路径
    return os.path.normpath(os.environ.get("WOA_EXE_PATH", "").strip()) or "BetterWOA"


def send_windows_toast(title, detail, group="BetterWOA", aumid=None):
    """PowerShell + WinRT ToastNotificationManager.Show，零新增依赖。"""
    xml = build_toast_xml(title, detail)
    if aumid is None:
        if resolve_aumid() and not getattr(send_windows_toast, "_aumid_ready", False):
            send_windows_toast._aumid_ready = ensure_aumid_registered()
        app_id = resolve_aumid()
    else:
        app_id = aumid
    ps = (
        "[Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom,ContentType=WindowsRuntime] | Out-Null; "
        "[Windows.UI.Notifications.ToastNotification,Windows.UI.Notifications,ContentType=WindowsRuntime] | Out-Null; "
        "[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime] | Out-Null; "
        "$doc = New-Object Windows.Data.Xml.Dom.XmlDocument; "
        "$doc.LoadXml(%s); "
        "$toast = New-Object Windows.UI.Notifications.ToastNotification $doc; "
        "$toast.Tag = 'BetterWOA'; "
        "$toast.Group = %s; "
        "$toast.ExpirationTime = [DateTimeOffset]::UtcNow.AddHours(12); "
        "$n = [Windows.UI.Notifications.ToastNotificationManager]"
        "::CreateToastNotifier(%s); "
        "$n.Show($toast)"
    ) % (_ps_quote(xml), _ps_quote(group), _ps_quote(app_id))
    cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=15,
                         creationflags=creationflags)
    if out.returncode != 0:
        raise RuntimeError("PowerShell Toast 失败 rc=%s: %s" % (
            out.returncode, (out.stderr or out.stdout).strip()[:300]))


class NotificationHub:
    def __init__(self, config_reader, device_reader=None, clock=time.time):
        self._config = config_reader
        self._device = device_reader or (lambda: "")
        self._clock = clock
        self._lock = threading.Lock()
        self._last_ts = 0.0
        self._last_dedup_ts = 0.0
        self._last_signature = ""
        self.sent_count = 0
        self.senders = {
            "webhook": self._send_webhook,
            "windows": self._send_windows_toast,
        }

    def _webhook_ready(self, cfg):
        return bool(cfg.get("mobile_notify_enabled", False) and
                    cfg.get("mobile_notify_webhook"))

    def on_line(self, line):
        """ProtocolSink 日志回调：必须极快，实际发送全部在 daemon 线程。"""
        try:
            self.on_log(line)
        except Exception:
            pass

    def on_log(self, line, force=False):
        hit = classify_log(line)
        if hit is None:
            return
        title, ev_force = hit
        self.dispatch(title, str(line or "")[:400], force or ev_force)

    def dispatch(self, title, detail, force=False):
        cfg = self._config() or {}
        wecom = self._webhook_ready(cfg)
        win = bool(cfg.get("windows_notify_enabled", False))
        if not (wecom or win):
            return
        now = self._clock()
        signature = "%s|%s" % (title, detail[:120])
        with self._lock:
            if not force:
                if now - self._last_ts < THROTTLE_SEC:
                    return
                if signature == self._last_signature and now - self._last_dedup_ts < DEDUP_SEC:
                    return
                self._last_dedup_ts = now
            self._last_ts = now
            self._last_signature = signature

        if wecom:
            self._async_send("webhook", title, detail, force)
        if win:
            self._async_send("windows", title, detail, force)

    def _async_send(self, channel, title, detail, force):
        def worker():
            try:
                self.senders[channel](title, detail, force)
                self.sent_count += 1
            except Exception:
                pass
        threading.Thread(target=worker, daemon=True,
                         name="Notify-%s" % channel).start()

    def _send_webhook(self, title, detail, force):
        cfg = self._config() or {}
        if not self._webhook_ready(cfg):
            return
        device = ""
        try:
            device = str(self._device() or "")
        except Exception:
            pass
        send_webhook(cfg["mobile_notify_webhook"], title, detail,
                     cfg.get("mobile_notify_provider", "wecom"),
                     cfg.get("mobile_notify_keyword", ""), device)

    def _send_windows_toast(self, title, detail, force):
        send_windows_toast(title, detail, title)

    def test(self, channel=None):
        """notify.test：绕过节流，按渠道真实发送并返回逐渠道结果。

        channel 缺省发两个渠道；指定 'windows' / 'mobile' 只测那一路（通知页
        单卡测试按钮用）。"""
        cfg = self._config() or {}
        title = "测试提醒"
        detail = "这是一条测试消息，说明通知渠道接入成功。"
        result = {"mobile": "未启用", "windows": "未启用", "message": detail}
        want_mobile = channel is None or channel == "mobile"
        want_windows = channel is None or channel == "windows"
        if want_mobile and bool(cfg.get("mobile_notify_enabled", False)):
            result["mobile"] = ("未填写地址" if not cfg.get("mobile_notify_webhook")
                                else self._try_now("webhook", title, detail, True))
        if want_windows and bool(cfg.get("windows_notify_enabled", False)):
            result["windows"] = self._try_now("windows", title, detail, True)
        return result

    def _try_now(self, channel, title, detail, force):
        try:
            self.senders[channel](title, detail, force)
            return "已发送"
        except Exception as e:
            return "发送失败: %s" % str(e)[:160]


def ensure_aumid_registered():
    """把 exe 路径 AUMID 写进 HKCU\\Software\\Classes\\AppUserModelId。

    Windows 对未注册的桌面 AUMID 只收进通知中心、不弹横幅（2027-01-01 实测：
    同一调用加这条注册表项前横幅不出现，加完立刻出现；开始菜单快捷方式也能
    达到同样效果）。用 HKCU 无需管理员权限，幂等重复写无副作用。
    """
    aumid = resolve_aumid()
    if not aumid or not os.path.isabs(aumid) or os.name != "nt":
        return False
    try:
        import winreg
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER,
            r"Software\Classes\AppUserModelId\%s" % aumid,
            0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, "Better WOA")
            winreg.SetValueEx(k, "ShowInSettings", 0, winreg.REG_DWORD, 1)
        return True
    except Exception:
        return False

"""WOA 引擎的 JSON-RPC 桥。引擎层由 GPL-3 上游副本导入，本仓库在其上继续开发过；
来源链、版本锚点与改动规模见仓库根 THIRD_PARTY_NOTICES.md（导入提交 5840429 当时逐字节一致）。

信封（版本化）：
  请求  {"jsonrpc":"2.0","id":<int>,"method":"<name>","params":{...}}
  响应  {"jsonrpc":"2.0","id":<int>,"result":{...}}  或  {"...","error":{"code":..,"message":..}}
  通知  {"jsonrpc":"2.0","method":"log|state|engine_error|engine_died","params":{...}}
  所有响应带 "proto":"1.0"，前端据此判版本不匹配而不是猜。

三件必须做对的事：
  1. sys.stdout 一装上 sink 就与协议独占，任何杂散 print 都变成 log 通知（坑 #1）
  2. 自己进一个 KILL_ON_JOB_CLOSE 的 Job Object，被杀时连带 adb server 一起死（坑 #2）
  3. 崩溃要发 engine_error + traceback 再退非零码，让前端能区分"引擎死了"和"UI 卡了"（坑 #5）
"""
import json
import os
import queue
import re
import secrets
import shutil
import socket
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, HERE)

from protocol_sink import ProtocolSink  # noqa: E402

PROTO = "1.0"
REAL_STDOUT = sys.stdout
sink = None
hub = None
_rpc_diagnostics_enabled = False


# ---------------- Job Object：进程树清理 ----------------
import ctypes  # noqa: E402
from ctypes import wintypes  # noqa: E402

KILL_ON_JOB_CLOSE = 0x2000


class BASIC(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD)]


class IOC(ctypes.Structure):
    _fields_ = [("a", ctypes.c_uint64), ("b", ctypes.c_uint64), ("c", ctypes.c_uint64),
                ("d", ctypes.c_uint64), ("e", ctypes.c_uint64), ("f", ctypes.c_uint64)]


class PMC(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + \
               [(("x%d" % i), ctypes.c_size_t) for i in range(8)]


class EXT(ctypes.Structure):
    _fields_ = [("b", BASIC), ("io", IOC), ("pml", ctypes.c_size_t), ("jml", ctypes.c_size_t),
                ("ppmu", ctypes.c_size_t), ("pjmu", ctypes.c_size_t)]


assert ctypes.sizeof(EXT) == 144, ctypes.sizeof(EXT)

_job_handle = None

# 命令通道状态：有前端时以 socket 为准，stdin 只是手动跑的备用通道
_cmd_connected = False
_cmd_closed = threading.Event()
_stdin_done = threading.Event()
# 读线程 -> 主线程 的指令队列（引擎必须在主线程上被驱动）
_cmd_q = queue.Queue()
# 主循环退出信号（bridge.shutdown 置位）
_shutdown = threading.Event()
# 命令通道状态文件（外部 CLI 发现用）：端口/token 只在允许时写盘
_state_info = {"port": None, "token": None, "owner": None, "started": None}
_state_written = False


def _state_path(instance=None):
    i = instance or _instance_id
    return os.path.join(_config_dir(), "bridge_state_%d.json" % i)


def _headless():
    """无头桥：CLI 自己拉起、只走命令 socket、靠 bridge.shutdown 退出。"""
    return os.environ.get("WOA_HEADLESS") == "1"


def _cli_channel_allowed(cfg=None):
    """命令通道的端口/token 是否允许落盘给外部 CLI。

    无头桥（CLI 自己拉起的）写；带前端的桥默认不写，只有开发者选项
    developer_cli_control_enabled 打开时才写，让 CLI 可以接管界面正在跑的实例。
    """
    if _headless():
        return True
    if cfg is None:
        cfg = _cfg_now()
    return bool(cfg.get("developer_cli_control_enabled", False))


def refresh_state_file(cfg=None):
    """写发现状态文件。端口没起来或不允许对外时是 no-op。

    只有无头桥或开发者选项打开时才写：文件里有端口与一次性 token，
    等于把这台桥的控制权交给本机能读它的人。同实例并发保护不靠它 ——
    那把锁在 bridge_<实例>.lock（谁都能试加锁来探测）。
    """
    global _state_written
    if _state_info["port"] is None:
        return False
    if not _cli_channel_allowed(cfg):
        remove_state_file()          # 开关关掉：把已经暴露出去的发现文件收回来
        return False
    payload = {
        "proto": PROTO,
        "pid": os.getpid(),
        "instance": _instance_id,
        "owner": _state_info["owner"],
        "started": _state_info["started"],
        "port": _state_info["port"],
        "token": _state_info["token"],
        "log": os.environ.get("WOA_LOG_FILE") or None,
    }
    path = _state_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp-%d" % os.getpid()
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        _state_written = True
        return True
    except OSError:
        return False


def remove_state_file():
    global _state_written
    if not _state_written:
        return
    # Windows 上如果别的进程正打开着这份文件（CLI 刚读过），删除可能短暂失败；
    # 重试几次再放弃。
    for _ in range(5):
        try:
            os.remove(_state_path())
            break
        except FileNotFoundError:
            break
        except OSError:
            time.sleep(0.1)
    _state_written = False


_lock_fh = None


def acquire_instance_lock():
    """同实例单实例锁：锁文件拿不到 = 已有桥在跑同一个实例。

    进程死掉时系统自动释放字节锁，不会留下"僵尸锁"。返回 True 拿锁成功。
    """
    global _lock_fh
    path = os.path.join(_config_dir(), "bridge_%d.lock" % _instance_id)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        f = open(path, "a+b")
    except OSError:
        return True                      # 锁文件都建不了就不挡启动
    try:
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        f.close()
        return False
    f.seek(0)
    f.truncate()
    f.write(str(os.getpid()).encode())
    f.flush()
    _lock_fh = f
    return True


def pid_alive(pid):
    """本机进程是否还活着（只看存在，不改它）。"""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if sys.platform.startswith("win"):
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        k32.GetExitCodeProcess.restype = wintypes.BOOL
        h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return False
        try:
            code = wintypes.DWORD()
            if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return False
            return code.value == STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def read_state_file(instance=None):
    """读发现状态文件；文件不存在或读不出返回 None。"""
    path = _state_path(instance)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def live_state(instance=None):
    """状态文件指向的桥还活着才返回它，陈旧文件返回 None。"""
    st = read_state_file(instance)
    if st and pid_alive(st.get("pid")):
        return st
    return None


def install_job_object():
    """把自己塞进 KILL_ON_JOB_CLOSE 的 job。

    实测：关句柄时子进程 + 托孤的孙进程一起死（<1ms），且 CREATE_BREAKAWAY_FROM_JOB
    被拒（errno 5），依赖库逃不出去。只 terminate 父进程则孙进程存活，所以非 job 不可。
    """
    global _job_handle
    if not sys.platform.startswith("win"):
        return "unsupported"
    k32 = ctypes.windll.kernel32
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                            wintypes.DWORD]
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    h = k32.CreateJobObjectW(None, None)
    if not h:
        return "create_failed"
    info = EXT()
    info.b.LimitFlags = KILL_ON_JOB_CLOSE
    if not k32.SetInformationJobObject(h, 9, ctypes.byref(info), ctypes.sizeof(info)):
        return "setinfo_failed:%d" % k32.GetLastError()
    if not k32.AssignProcessToJobObject(h, k32.GetCurrentProcess()):
        return "assign_failed:%d" % k32.GetLastError()
    _job_handle = h          # 故意不关：进程退出时句柄表回收才触发杀树
    return "ok"


# ---------------- 引擎接入（全部惰性导入）----------------
_bot = None
_bot_lock = threading.Lock()
_instance_id = 1


def emit_state(**kw):
    if sink:
        sink.notify("state", kw)


def _log_bridge(msg):
    """WoaBot 的 log_callback。

    引擎的 log() 在 print 之后还会调它（main_adb.py:1871-1873），而 print 已经
    走 sink 变成 log 通知了。这里再发一遍就是双份流量，所以什么都不做。
    """
    return None


def _config_bridge(cfg, value=None):
    """引擎的 config_callback 有两种调用形态，都得接住：

    1) 一参（Tk 老路：整份配置变更）；
    2) 两参事件式：("paused", bool)、("bot_stopped", 原因)、("mumu_path", 目录)、
       ("auto_delay_enabled", bool)。
    16:11 前台自动暂停时第二种第一次上线，旧签名直接 TypeError
    （"_config_bridge() takes 1 positional argument but 2 were given"，
    被引擎兜底吞成一行「运行出错」，通知整个丢掉）。
    """
    if value is None:
        emit_state(kind="config", data=str(cfg)[:400])
    else:
        emit_state(kind="config", data="%s=%s" % (cfg, str(value)[:200]))


import engine_glue as glue  # noqa: E402


def _cfg_now():
    r = m_config_load({})
    return r.get("data") or {}


def get_bot():
    global _bot
    with _bot_lock:
        if _bot is None:
            t0 = time.time()
            from main_adb import WoaBot
            _note_exit("引擎 import 用时 %.1fs" % (time.time() - t0))
            _bot = WoaBot(log_callback=_log_bridge, config_callback=_config_bridge,
                          instance_id=_instance_id)
            _bot.airport_callback = _airport_switch
        return _bot


# ---------------- 机场档（T7）----------------
_airports = None
_airports_lock = threading.Lock()


def airports():
    """`airports.json` 的**唯一**持有者。

    惰性建：文件不存在时不该在 import 期去碰盘。只有一份实例，是因为这文件会被
    切档写、被 UI 读 —— 两处各揣一份内存快照就是 03:14 那次静默回滚的翻版。
    """
    global _airports
    with _airports_lock:
        if _airports is None:
            from core.airport_id import AirportStore, default_path
            _airports = AirportStore(default_path(_config_dir()))
            _airports.load()
        return _airports


# ---------------- 金币商店状态 ----------------
_gold_store = None
_gold_store_lock = threading.Lock()


def gold_store():
    """`gold_shop.json` 的**唯一**持有者，写法照 airports()。

    刻意不进 config.json：Tk 那边是整份写，不认识 `gold_shop.json` 的键会被丢掉
    （共用一份 config.json 把 56 个键压成 4 个那次就是这么来的）。惰性建，
    import 期不碰盘；只留一份实例，因为切档会写、UI 会读。
    """
    global _gold_store
    with _gold_store_lock:
        if _gold_store is None:
            from core.gold_state import GoldStateStore
            _gold_store = GoldStateStore(os.path.join(_config_dir(), "gold_shop.json"))
            _gold_store.load()
        return _gold_store


def _cfg_with_profile(code=None):
    """**这一档真正生效的那份值** = 全局配置 + 该档的 17 键，只在内存里叠。

    "什么时候算生效值"必须有一个地方说，不能靠巧合：三处要用它的（启动重放、切档、
    编辑当前档即时生效）都走这里，将来加第四处也走这里。
    不回写 config.json —— `airports.json` 才是每机场值的唯一真源（配置档 beta 决定 1）。

    没有档、或档里一个键都没有，就原样交回全局那份。
    """
    cfg = _cfg_now()
    store = airports()
    code = code or store.current
    if code:
        from core.airport_id import split_overrides
        ov, _refused = split_overrides(store.overrides(code))
        cfg.update(ov)
    return cfg


def _airport_switch(code, prev):
    """引擎认出"现在在 X 机场"之后要做的事：把这一档的键打到活对象 → 记 current → 报 UI。

    **这里不再写 config.json。** 配置档 beta 的决定 1：`airports.json` 是每机场值的唯一
    真源。以前切档会把覆盖键镜像进那份文件，于是同一个值有两个来源，而重启时引擎只读
    config.json —— 备忘录成了只写不读，Tk 那边整份保存一次还会把它悄悄推翻。
    现在这一档的值只在**内存里的 cfg 副本**上叠一层，打完就完。

    返回"发生了什么"的摘要，由 bot 去写日志 —— `log()` 在 bot 那边，日志行的措辞规矩
    （哪些串会喂防卡死计数）也归它管。这里任何一步失败都只是不切，绝不让主循环跟着炸。
    """
    store = airports()
    from core.airport_id import split_overrides
    ov, refused = split_overrides(store.overrides(code))
    out = {"applied": [], "needs_restart": [], "unknown": [], "errors": {},
           "refused": refused,
           "note": store.note(code), "prev_note": store.note(prev) if prev else None}
    if ov:
        cfg = _cfg_with_profile(code)        # 生效值只在这一处算（见它的 docstring）
        bot = _bot
        if bot is not None and getattr(bot, "running", False):
            for key in sorted(ov):
                res = glue.apply_one(bot, key, cfg)
                if res == "applied":
                    out["applied"].append(key)
                elif res == "needs_restart":
                    out["needs_restart"].append(key)
                elif res == "unknown_key":
                    out["unknown"].append(key)
                else:
                    out["errors"][key] = res.split(":", 1)[1]
        else:
            out["applied"] = sorted(ov)      # 没在跑：m_bot_start 会按当前档重放
    try:
        store.set_current(code)
    except Exception as e:
        out["error"] = "airports.json 写失败 %s: %s" % (type(e).__name__, e)
        return out
    emit_state(airport=code, switched=True)
    return out


def m_airports_get(p):
    """机场档的全貌，给设置页那块的「机场档」面板用。

    `override_keys` 直接交白名单本身，不让界面抄一份 —— 抄的那份会在有人加键时
    悄悄失效（和 `OVERRIDE_KEYS` 脱钩的 UI 会显示能编辑、存进去却被切档跳过）。
    """
    from core.airport_id import OVERRIDE_KEYS
    store = airports()
    prof = store.data.get("profiles") or {}
    order = store.data.get("order") or list(prof)
    out = {"current": store.current,
           "order": [c for c in order if c in prof],
           "override_keys": list(OVERRIDE_KEYS),
           "profiles": {c: {"note": v.get("note") if isinstance(v, dict) else None,
                            "overrides": (v.get("overrides") if isinstance(v, dict) else {}) or {}}
                        for c, v in prof.items()}}
    if store.error:
        out["error"] = store.error
    return out


class _ArgRecorder(object):
    """记下每次 `set_*` 收到的第一个入参 —— 用来问引擎"这个键现在生效的是几"。

    为什么绕这一道而不是在桥里放一张默认值表：`config.json` 是三方共用的，某个键
    可能压根没被写过，那时生效值是 `engine_glue` 各 lambda 里的 `c.get(k, 默认)` 再
    过一遍钳制 —— 那张表我要是抄一份，抄错一处就静默生成一个错的快照，而且以后
    引擎改钳制范围不会来同步我。让引擎自己把值喂出来，就没有第二份真相。
    """

    def __init__(self):
        self.last = {}

    def __getattr__(self, name):
        if not name.startswith("set_"):
            raise AttributeError(name)

        def rec(*a, **kw):
            if a:
                self.last[name] = a[0]
        return rec


def _effective_snapshot(cfg):
    """当前生效配置 → 17 键的整套值（建档时拍的那一份）。

    每个键单独走一遍 `apply_one`：它内部就是引擎真正会执行的那句
    `bot.set_xxx(clamp(cfg.get(k, 默认)))`，所以拿到的入参 = 现在生效的值，
    连钳制都一起算过。一次只喂一个键，是为了让记录器只有一个候选，
    不用在这儿重述"哪个键对应哪个 setter"。
    """
    from core.airport_id import OVERRIDE_KEYS
    out = {}
    for k in OVERRIDE_KEYS:
        rec = _ArgRecorder()
        glue.apply_one(rec, k, cfg)
        vals = list(rec.last.values())
        # 拿不到（该键的 lambda 会一次喂多个 setter、或本身报错）就回落到 cfg 里那份
        out[k] = vals[0] if len(vals) == 1 else cfg.get(k)
    return out


def m_airports_put(p):
    """写一档机场配置。**只写 airports.json。**

    三条口径都是刻意的：

    * 覆盖键先过 `split_overrides` 的白名单，白名单外的原样报成 `refused` ——
      和引擎切档时用的是同一个函数，所以"界面能存"与"切档会用"不可能脱钩。
    * overrides 是**合并**进那一档现有的内容，不是整份替换：面板一次只改一两个键，
      替换会把没在这一次改动里的键抹掉（Tk 与手改文件也共用这份）。
    * 改的正是**当前这一档**且引擎在跑 → 当场打到活对象（配置档 beta 决定 2），
      回 `effective:"live"`；改别的档 / 引擎没跑 → 只存盘，回 `next_switch`。
      以前一律回 next_switch 是在给"启动不重放"打圆场，步 2 把真源翻过来之后
      这句谎可以撤了。
    """
    code = (p.get("code") or "").strip().upper()
    from core.airport_id import CODE_RE, split_overrides
    if not CODE_RE.match(code):
        return {"error": "三字码要正好 3 个大写字母（收到 %r）" % (p.get("code"),),
                "code": "BAD_CODE"}
    ov = p.get("overrides")
    if ov is not None and not isinstance(ov, dict):
        return {"error": "overrides 要是对象（收到 %s）" % type(ov).__name__,
                "code": "BAD_OVERRIDES"}
    ok, refused = split_overrides(ov)
    store = airports()
    with _airports_lock:
        store.load()                        # 读-modify-写：别拿内存快照替整份文件
        prof = store.data["profiles"].setdefault(code, {})
        cur = dict(prof.get("overrides") or {})
        if ov is not None:
            cur.update(ok)
        prof["overrides"] = cur
        if p.get("note") is not None:
            prof["note"] = str(p["note"])[:40]
        try:
            store._write()
        except Exception as e:
            return {"error": "airports.json 写失败 %s: %s" % (type(e).__name__, e)}
    out = {"saved": code, "overrides": cur, "refused": refused,
           "note": prof.get("note"), "applied": [], "errors": {},
           "applied_now": False, "effective": "next_switch"}
    bot = _bot
    if ok and code == store.current and bot is not None and getattr(bot, "running", False):
        cfg = _cfg_with_profile(code)       # 生效值只在这一处算
        for key in sorted(ok):
            res = glue.apply_one(bot, key, cfg)
            if res == "applied":
                out["applied"].append(key)
            elif res not in ("needs_restart", "unknown_key"):
                out["errors"][key] = res.split(":", 1)[1]
        out["applied_now"] = bool(out["applied"])
        out["effective"] = "live" if out["applied"] else "next_switch"
    emit_state(airport=store.current, profiles={c: (v.get("overrides") or {})
                                                for c, v in (store.data.get("profiles") or {}).items()})
    return out


def m_airports_create(p):
    """给某个机场建一档 = 把**现在生效的 17 键整套**复制给它（完整快照）。

    两件事值得单独说一句：

    * **取值在桥、不在前端**：前端只说"给谁建"。"哪 17 个键、按什么口径算生效值"是
      引擎侧的事实，前端抄一份就会和 `OVERRIDE_KEYS` 分家。
    * **拍的是快照，不是引用**：建完之后这一档独立演化，以后改「我的默认」不影响它
      （设计文档决定 5）。所以按钮文案必须把这句话说到，否则用户以为自己只是"打了个勾"。

    已存在就重新快照（等价于"以现在生效值为准重来一遍"），回包里 `replaced` 说清楚。
    """
    code = (p.get("code") or "").strip().upper()
    from core.airport_id import CODE_RE, OVERRIDE_KEYS
    if not CODE_RE.match(code):
        return {"error": "三字码要正好 3 个大写字母（收到 %r）" % (p.get("code"),),
                "code": "BAD_CODE"}
    store = airports()
    snap = _effective_snapshot(_cfg_with_profile())
    with _airports_lock:
        store.load()
        existed = code in (store.data.get("profiles") or {})
        prof = store.data["profiles"].setdefault(code, {})
        prof["overrides"] = dict(snap)
        store._append_order(code)      # 建档追加到显示顺序末尾
        if p.get("note") is not None and not prof.get("note"):
            prof["note"] = str(p["note"])[:40]
        try:
            store._write()
        except Exception as e:
            return {"error": "airports.json 写失败 %s: %s" % (type(e).__name__, e)}
    emit_state(airport=store.current, profiles={c: (v.get("overrides") or {})
                                                for c, v in (store.data.get("profiles") or {}).items()})
    return {"created": code, "replaced": existed, "overrides": snap,
            "keys": len(OVERRIDE_KEYS), "applied_now": False,
            "effective": "live" if code == store.current else "next_switch"}


def m_airports_delete(p):
    """删一档。`current` 不动，生效值自然回退默认（识别态与有没有建档是两件事）。

    只写 airports.json，不碰 config.json —— 删档不该改动"我的默认"。
    """
    code = (p.get("code") or "").strip().upper()
    from core.airport_id import CODE_RE
    if not CODE_RE.match(code):
        return {"error": "三字码要正好 3 个大写字母（收到 %r）" % (p.get("code"),),
                "code": "BAD_CODE"}
    store = airports()
    with _airports_lock:
        store.load()
        if code not in (store.data.get("profiles") or {}):
            return {"error": "%s 还没有档，没东西可删" % code, "code": "NO_PROFILE"}
        was_current = store.current == code
        try:
            _, had = store.delete_profile(code)
        except Exception as e:
            return {"error": "airports.json 写失败 %s: %s" % (type(e).__name__, e)}
        if not had:
            return {"error": "%s 还没有档，没东西可删" % code, "code": "NO_PROFILE"}
        prof = store.data.get("profiles") or {}
        out = {"deleted": code, "was_current": was_current,
               "order": store.order(),
               "effective": "reverted_to_default" if was_current else "unchanged"}
    emit_state(airport=store.current, profiles={c: (v.get("overrides") or {})
                                                for c, v in prof.items()})
    return out


def m_airports_reorder(p):
    """改显示顺序。只动 airports.json 里的 order 字段，不改任何一档的 overrides。

    传进来的必须是现有档的一个排列（不多、不少、不重），否则整笔拒绝 ——
    半截的 order 会让界面上某个机场凭空消失。
    """
    order = p.get("order")
    store = airports()
    with _airports_lock:
        store.load()
        try:
            store.reorder(order)
        except ValueError as e:
            return {"error": str(e), "code": "BAD_ORDER"}
        except Exception as e:
            return {"error": "airports.json 写失败 %s: %s" % (type(e).__name__, e)}
        return {"order": store.order()}


def m_airports_align_default(p):
    """「跟默认对齐」= 把这一档的 17 键整套刷回**我的默认**（config.json）现值。

    和 `airports.create` 的区别只在基准：建档拍的是"现在生效的那一套"（含当前档自己的
    值），对齐拍的是"全局那一套"。两者都是**重新快照**，不是逐项取消覆盖 ——
    快照模型里没有"这一项跟谁"的概念（设计文档决定 4/5）。

    为什么需要它：档一旦建成就独立演化，"我改了全局想让九个机场都跟着变"否则只能
    挨个改或删档。

    `changed` 回的是**被刷掉的差异键**，界面要用 `cfgLabel` 点名给用户看 ——
    这一按不可撤销（对齐后档里那些"和默认不同"的值就没了）。
    """
    code = (p.get("code") or "").strip().upper()
    from core.airport_id import CODE_RE
    if not CODE_RE.match(code):
        return {"error": "三字码要正好 3 个大写字母（收到 %r）" % (p.get("code"),),
                "code": "BAD_CODE"}
    store = airports()
    snap = _effective_snapshot(_cfg_now())      # 基准 = 我的默认，不含任何档
    with _airports_lock:
        store.load()
        prof = (store.data.get("profiles") or {}).get(code)
        if not isinstance(prof, dict):
            return {"error": "%s 还没有档，没什么可对齐" % code, "code": "NO_PROFILE"}
        old = dict(prof.get("overrides") or {})
        # 「被刷掉的差异」只算**档里本来就有、且值确实不同**的那些键。
        # 把"档里缺这个键"也算成差异是错的：那 13 个键用户根本没动过，报出来会让
        # 确认框写"要刷掉 17 项"，而实际只改了 4 项 —— 用户看到这种数字就不信了。
        changed = sorted(k for k in snap if k in old and old[k] != snap[k])
        prof["overrides"] = dict(snap)
        try:
            store._write()
        except Exception as e:
            return {"error": "airports.json 写失败 %s: %s" % (type(e).__name__, e)}
    out = {"aligned": code, "overrides": dict(snap), "changed": changed,
           "applied_now": False, "effective": "next_switch"}
    bot = _bot
    if changed and code == store.current and bot is not None and getattr(bot, "running", False):
        cfg = _cfg_with_profile(code)
        for key in changed:
            res = glue.apply_one(bot, key, cfg)
            if res == "applied":
                out["applied_now"] = True
        out["effective"] = "live" if out["applied_now"] else "next_switch"
    emit_state(airport=store.current, profiles={c: (v.get("overrides") or {})
                                                for c, v in (store.data.get("profiles") or {}).items()})
    return out


def warm_engine():
    """开机就在**主线程**上把引擎的 import 付掉。

    冷启动时 `import main_adb`（连带 numpy / cv2 / OCR）实测要 30 秒以上。留在第一条
    device.connect 上付，前端的超时先到，看起来就像"桥卡死"。

    刻意不开线程预热：预热期间主线程照样会收到 device.scan，而 scan 的调用链也要
    import —— 两条线程互相等对方的 import 锁，实测直接把主线程钉住 90 秒以上。
    Python 的 import 锁只在同一线程内可重入，跨线程的循环 import 就是死锁。
    """
    t0 = time.time()
    try:
        import main_adb  # noqa: F401
        print("✅ 引擎预热完成 %.1fs" % (time.time() - t0), flush=True)
    except Exception as e:
        print("❌ 引擎预热失败 %.1fs %r" % (time.time() - t0, e), flush=True)


# ---------------- RPC 方法表 ----------------
def m_notify_test(p):
    channel = str(p.get("channel") or "").strip().lower() or None
    if channel not in (None, "windows", "mobile"):
        return {"error": "channel 只支持 windows / mobile / 缺省"}
    return hub.test(channel) if hub is not None else {
        "mobile": "未启用", "windows": "未启用", "message": "桥还没就绪"}


def m_hello(p):
    return {"proto": PROTO, "pid": os.getpid(), "instance": _instance_id,
            "python": sys.version.split()[0],
            "job_object": install_job_object.__dict__.get("_result", "pending"),
            "engine_dir": os.path.join(ROOT, "engine"),
            "config_dir": _config_dir(),
            "config_path": _config_path(),
            # 界面上那枚机场 chip 的初值。不带这个就得等第一次切档事件才亮，
            # 而"就在当前档上"的正常状态可能永远等不到事件。
            "airport": airports().current,
            "parent_watchdog": bool(int(os.environ.get("WOA_UI_PID", "0") or 0)),
            "parent_pid": int(os.environ.get("WOA_UI_PID", "0") or 0)}


APP_DATA_DIR_NAME = "Better_WOA"
#: 老 Tk 项目用的目录名。只单向复制，之后绝不写回。
LEGACY_DATA_DIR_NAME = "WOA_AutoBot"
#: 该搬的就两类：每实例配置 + 机场配置档（airport_id.py 也把 airports.json 存在配置目录里）。
_MIGRATE_NAME_RE = re.compile(r"(?:config(?:_\d+)?\.json|airports\.json)\Z")
#: 首次落到新目录时从老目录复制了哪些文件；None = 还没查过。
_LEGACY_COPIED = None
#: 已退役的 config 键：读配置时顺手清掉，见 _drop_retired_keys。
_RETIRED_KEYS = ("modules",)


def _migrate_legacy_config(new_dir, old_dir):
    """把老 %APPDATA%\\WOA_AutoBot 里的配置搬一份过来，返回复制了哪些文件名。

    逐文件、幂等：**已存在的绝不覆盖**，缺哪份补哪份。老目录只读不写 ——
    与 Tk 版共用同一份 config.json 曾经把用户 56 键压成 4 键，这次独立就是为了断开它。
    """
    try:
        if not old_dir or not os.path.isdir(old_dir):
            return []
        if os.path.abspath(old_dir) == os.path.abspath(new_dir):
            return []
        names = sorted(n for n in os.listdir(old_dir) if _MIGRATE_NAME_RE.search(n))
    except OSError:
        return []
    copied = []
    for n in names:
        dst = os.path.join(new_dir, n)
        if os.path.exists(dst):
            continue
        try:
            os.makedirs(new_dir, exist_ok=True)
            shutil.copyfile(os.path.join(old_dir, n), dst)
            copied.append(n)
        except OSError:
            pass
    return copied


def _config_dir():
    """配置的唯一点：%APPDATA%\\Better_WOA，与 Tk 版（WOA_AutoBot）各自独立。

    WOA_DATA_DIR 可以整体顶掉（测试与多实例沙箱用它）。"""
    base = os.environ.get("WOA_DATA_DIR")
    if base:
        return base
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return ROOT
    base = os.path.join(appdata, APP_DATA_DIR_NAME)
    global _LEGACY_COPIED
    if _LEGACY_COPIED is None:
        _LEGACY_COPIED = _migrate_legacy_config(base, os.path.join(appdata, LEGACY_DATA_DIR_NAME))
        if _LEGACY_COPIED and sink is not None:
            print(">>> [配置] 首次运行：已从老目录 %s 复制 %d 份配置到 %s，此后两边各自独立"
                  % (os.path.join(appdata, LEGACY_DATA_DIR_NAME), len(_LEGACY_COPIED), base))
    return base


def _config_path(instance=None):
    i = instance or _instance_id
    name = "config.json" if i == 1 else "config_%d.json" % i
    return os.path.join(_config_dir(), name)


def _read_config(path):
    """读现有配置，任何失败都退化成空 dict（调用方按"没有现内容"处理）。"""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            loaded = json.load(f)
    except Exception:
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _drop_retired_keys(path, data):
    """把已经退役的键从盘上清掉。返回被删掉的键名列表（空 = 什么都没做）。

    只有 `modules`：三项模块开关（lifecycle / scanner / idle_recovery）恒为引擎默认的
    True，界面上不再有对应控件，桥也不再把它推给引擎。留着那个键最坏 —— 它看起来
    仍然像一份生效的配置，实际不生效，而症状是"点了启动完全没动作、且一行日志都不打"。

    走这条一次性迁移而不是留着死键：m_config_save 的 merge 路径按设计删不掉子键
    （bridge.py 里那段注释写着"代价是合并路径删不掉子键"），所以清键只能在读这条路上做。
    幂等 —— 第二次跑时键已不存在，是 no-op。
    """
    dropped = sorted(k for k in _RETIRED_KEYS if k in data)
    if not dropped:
        return dropped
    for k in dropped:
        del data[k]
    tmp = path + ".tmp-%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return dropped


def m_config_load(p):
    path = _config_path(p.get("instance"))
    migrated = list(_LEGACY_COPIED or [])
    if not os.path.exists(path):
        sync_rpc_diagnostics({})
        return {"path": path, "exists": False, "data": {}, "migrated": migrated}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            _drop_retired_keys(path, data)
        sync_rpc_diagnostics(data)
        return {"path": path, "exists": True, "data": data, "migrated": migrated}
    except Exception as e:
        return {"path": path, "exists": True, "data": {}, "error": repr(e), "migrated": migrated}


def m_config_save(p):
    """原子写：临时文件 + os.replace。

    Tk 版的 _bg_write 直接 open(path,'wb') 覆盖且无锁，两进程共享同一份就是损坏窗口。

    **merge=True 是这条路径的正解**：只把 `data` 里的键并到盘上现有内容上，其余键
    一概不动。这份 config.json 是三方共用的（Tk 前端、这个 Flutter 前端、手改文件），
    整份覆盖写等于"用我内存里的快照替全世界保存" —— 实测踩过两次：一个 03:14 起的
    实例揣着 scanner=False 的旧快照，在 03:52 有人把文件改成 True 之后，它某次保存
    又把 False 盖了回去，于是引擎整轮空转、界面看起来"点了没反应"；同一个机制还把
    thinking_mode 从 int 改回了字符串。

    不带 merge 时保留原来的整份覆盖语义（给"确实要重写整份"的调用方），
    并且继续挡住覆盖写把配置写小：客户端只要漏了 config.load 就会拿一个只有一两个
    键的 dict 把用户全部设置抹掉 —— 本仓库的 engine_integration_test 真的这么干过
    一次，把 56 键压成 4 键。
    """
    global _rpc_diagnostics_enabled
    path = _config_path(p.get("instance"))
    data = p.get("data") or {}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    merged = False
    if p.get("merge"):
        have = _read_config(path)
        for k, v in (p.get("data") or {}).items():
            # 一层下沉合并：modules / category_selection 存的是 {key: bool}，
            # 而 UI 下发的是从自己快照重建的整个子映射（main.dart:_mapPicker）。
            # 只按顶层键 update 的话，用户勾一下 lifecycle 就会把快照里
            # scanner 的旧值一起盖回去 —— 和这次要修的 bug 同一类，只是低一层。
            # 代价是合并路径删不掉子键；这两张表的键是固定枚举，不需要删。
            if isinstance(v, dict) and isinstance(have.get(k), dict):
                sub = dict(have[k])
                sub.update(v)
                have[k] = sub
            else:
                have[k] = v
        data = have
        merged = True
    elif os.path.exists(path) and not p.get("allow_shrink"):
        have = _read_config(path)
        if len(have) >= 8 and len(data) < len(have) // 2:
            return {"error": "拒绝覆盖写：现有 %d 个键，新内容只有 %d 个。"
                             "要先 config.load 拿全量再改，确实要清空就带 allow_shrink。"
                             % (len(have), len(data)),
                    "code": "SHRINK_GUARD", "had_keys": len(have)}
    tmp = path + ".tmp-%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    if "developer_rpc_diagnostics_enabled" in data:
        _rpc_diagnostics_enabled = bool(data["developer_rpc_diagnostics_enabled"])
    if "developer_cli_control_enabled" in data and _state_info["port"] is not None:
        # 开关变化后刷新发现文件（端口/token 是否对外由它决定）
        refresh_state_file(data)
    return {"path": path, "keys": len(data), "merged": merged,
            "wrote": sorted((p.get("data") or {}).keys()) if merged else None}


def m_config_apply(p):
    """把改过的键打到**正在运行**的 bot 上。

    为什么非有这条不可：apply_config_to_bot 原先只有一个调用点（m_bot_start），
    config.load / config.save 又只读写 json 文件 —— 于是运行期间没有任何路径把配置
    变更送进引擎。用户视角就是"塔台自动续延这个开关关不掉"：盘写了、日志没动，
    必须停止再启动才应用。

    分类逐键返回，前端照实说，绝不静默假装生效：
      applied        已打到活对象上
      needs_restart  需重启脚本才生效（adb_path / 公网目标 / MuMu 路径）
      unknown_key    引擎根本不读（手机通知、外观、金币提醒等）
    """
    global _rpc_diagnostics_enabled
    changes = p.get("changes")
    if not isinstance(changes, dict) or not changes:
        return {"error": "changes 必须是非空对象", "code": "BAD_PARAMS"}
    if "developer_rpc_diagnostics_enabled" in changes:
        _rpc_diagnostics_enabled = bool(changes["developer_rpc_diagnostics_enabled"])
    if "developer_cli_control_enabled" in changes:
        refresh_state_file({**(_cfg_now()), **changes})
    bot = _bot
    if bot is None or not getattr(bot, "running", False):
        # 没在跑：下次 start_bot 会整份 apply_config_to_bot，这里不需要动
        return {"deferred": sorted(changes), "running": False}
    cfg = _cfg_now()
    cfg.update(changes)          # 成对的键（slide_min/max）要看到合并后的另一端
    if "developer_rpc_diagnostics_enabled" in changes:
        _rpc_diagnostics_enabled = bool(changes["developer_rpc_diagnostics_enabled"])
    out = {"applied": [], "needs_restart": {}, "unknown_key": [], "errors": {},
           "running": True}
    if "developer_rpc_diagnostics_enabled" in changes:
        out["applied"].append("developer_rpc_diagnostics_enabled")
    if "developer_cli_control_enabled" in changes:
        out["applied"].append("developer_cli_control_enabled")
    for key in sorted(changes):
        if key in ("developer_rpc_diagnostics_enabled", "developer_cli_control_enabled"):
            continue
        r = glue.apply_one(bot, key, cfg)
        if r == "applied":
            out["applied"].append(key)
        elif r == "needs_restart":
            out["needs_restart"][key] = glue.NEEDS_RESTART[key]
        elif r == "unknown_key":
            out["unknown_key"].append(key)
        else:
            out["errors"][key] = r.split(":", 1)[1]
    return out


def m_device_scan(p):
    """对应 Tk 的 _scan_devices_with_public_targets：先连公网目标，再扫本地。"""
    try:
        r = glue.scan_devices(_cfg_now())
        return {"devices": r["devices"],
                "public_connected": r["public_connected"],
                "public_failed": r["public_failed"][:5]}
    except Exception as e:
        return {"devices": [], "error": "%s: %s" % (type(e).__name__, e),
                "hint": "adb 依赖或 5037 server 不可用"}


def m_device_connect(p):
    try:
        serial = p.get("serial")
        cfg = _cfg_now()
        switched = glue.try_mumu_adb(serial, cfg)
        bot = get_bot()
        bot.set_device(serial)
        return {"connected": str(serial), "target": str(bot.target_device),
                "mumu_adb": switched}
    except Exception as e:
        return {"error": "%s: %s" % (type(e).__name__, e)}


def m_bot_start(p):
    """对应 Tk 的 start_bot()：六步，一步都不能少，否则配置在引擎里不生效。"""
    try:
        serial = p.get("serial") or (_bot.target_device if _bot else None)
        if not serial:
            return {"error": "未选择设备", "code": "NO_DEVICE"}
        cfg = _cfg_now()
        glue.connect_public_targets(glue.parse_public_targets(cfg.get("public_adb_targets")))
        switched = glue.try_mumu_adb(serial, cfg)
        bot = get_bot()
        if getattr(bot, "running", False):
            return {"already_running": True}
        bot.set_device(serial)
        # 启动就按当前档重放：以前只把 airport_current 对齐、不重放，于是"每机场的值"
        # 只在切档那一刻存在过一次，重启后全靠 config.json 里那份镜像 —— 而那份镜像
        # 会被 Tk 的整份保存悄悄推翻。真源反过来之后，这里必须自己盖这一层。
        applied = glue.apply_config_to_bot(bot, _cfg_with_profile())   # 31 个 setter + 钳制
        # 去重缓存跟文件对齐：不对准的话，启动后第一次识别就把"本来就在的机场"当成
        # 一次切档，把覆盖键又打一遍、UI 又弹一次 toast。
        bot.airport_current = airports().current
        # 金币状态：引擎必须用桥手里这一份，不能自己再开一个文件句柄——
        # 两处各揣一份内存快照，就是共用 config.json 那次静默回滚的翻版。
        bot.gold_store = gold_store()
        # 启动一律从「继续」开始：引擎的 start() 不清 paused（只有 stop() 清，
        # main_adb.py:2123），而 Tk 是在 start_bot 里显式 var_paused.set(False)
        # （gui_launcher.py:5497）。不对齐就会出现"暂停→停止→再启动，还是暂停"。
        bot.paused = False
        bot.start()
        emit_state(kind="running", running=True, paused=False)
        return {"running": bool(bot.running), "paused": False,
                "mumu_adb": switched, "applied": applied}
    except Exception as e:
        return {"error": "%s: %s" % (type(e).__name__, e),
                "traceback": traceback.format_exc()[-2000:]}


def m_bot_stop(p):
    try:
        bot = get_bot()
        bot.stop()
        # 停止时引擎会自己清掉 paused（main_adb.py:2123），这里把两个字段一起报回去，
        # 界面就不会停在上一轮的"继续"字样上（Tk 的 stop_bot 同样复位 var_paused）
        emit_state(kind="running", running=bool(getattr(bot, "running", False)),
                   paused=bool(getattr(bot, "paused", False)))
        return {"running": bool(getattr(bot, "running", False)),
                "paused": bool(getattr(bot, "paused", False))}
    except Exception as e:
        return {"error": repr(e)}


def m_bot_pause(p):
    try:
        bot = get_bot()
        want = bool(p.get("paused", not getattr(bot, "paused", False)))
        # 手按暂停/继续也走引擎唯一的 pause()/resume()：那里会记暂停起点、
        # 顺延塔台 deadline，并留下 ⏸️/▶️ 日志；直接改 bot.paused 会绕过这三件事。
        if want and not getattr(bot, "paused", False):
            bot.pause()
        elif not want and getattr(bot, "paused", False):
            bot.resume()
        paused = bool(getattr(bot, "paused", False))
        emit_state(kind="paused", paused=paused)
        return {"paused": paused}
    except Exception as e:
        return {"error": repr(e)}


def m_runtime_status(p):
    bot = _bot
    if bot is None:
        return {"exists": False, "running": False, "paused": False, "rotation": None}
    out = {"exists": True, "running": bool(getattr(bot, "running", False)),
           "paused": bool(getattr(bot, "paused", False)),
           "device": str(getattr(bot, "target_device", None))}
    # 轮转的只读快照（轮转页左边那一栏）。取不到就交 None，让界面自己说"还没数据" ——
    # 别在这里补一个 0/N/A，那会变成另一种"看起来有数其实是假的"。
    plan = getattr(bot, "airport_rotation_plan", None)
    if plan is not None:
        try:
            import time as _t
            out["rotation"] = plan.summary(_t.time(), current=bot.airport_current,
                                           paused=bool(bot.paused),
                                           running=bool(getattr(bot, "running", False)))
        except Exception as e:
            out["rotation"] = {"error": "%s: %s" % (type(e).__name__, e)}
    return out


def m_runtime_stats(p):
    """读引擎内存里的本场统计，字段名与取值链完全照抄 gui_launcher.py:2001。

    不自己发明字段：原程序用 _stat_session_* 优先、回退 _stat_*，这里保持一致，
    否则两个前端会读出不同的数。
    """
    import time as _t
    bot = _bot
    # sink 的计数也一并给出：界面每秒轮一次 runtime.stats，于是"丢了多少行流水、
    # 有没有丢响应帧"第一次变成现场能看到的东西，而不用事后猜。
    sinfo = {"dropped": sink.dropped, "dropped_frames": sink.dropped_frames,
             "enqueued": sink.enqueued} if sink is not None else {}
    dry_run = bool(getattr(getattr(bot, "adb", None), "dry_run", False))
    if bot is None:
        return {"exists": False, "runtime": "—", "approach": 0, "depart": 0,
                "stand_count": 0, "stand_staff": 0, "source": "none",
                "dry_run": dry_run,
                "tower": {"state": "unknown", "remaining_sec": None,
                          "active_slots": 0, "detection_enabled": False},
                "sink": sinfo}

    def pick(*names):
        for n in names:
            v = getattr(bot, n, None)
            if v is not None:
                return v
        return 0

    a = int(pick("_stat_session_approach", "_stat_approach") or 0)
    d = int(pick("_stat_session_depart", "_stat_depart") or 0)
    sc = int(pick("_stat_session_stand_count", "_stat_stand_count") or 0)
    ss = int(pick("_stat_session_stand_staff", "_stat_stand_staff") or 0)
    run_start = getattr(bot, "_run_start_time", None)
    dur = "—"
    if run_start:
        ds = max(0, int(_t.time() - float(run_start)))
        hh, rem = divmod(ds, 3600)
        mm, sec = divmod(rem, 60)
        dur = "%d小时%d分%d秒" % (hh, mm, sec) if hh else "%d分%d秒" % (mm, sec)
    tower = bot.tower_status()
    tower["detection_enabled"] = bool(bot._tower_check_should_run())
    return {"exists": True, "running": bool(getattr(bot, "running", False)),
            "paused": bool(getattr(bot, "paused", False)),
            "runtime": dur, "approach": a, "depart": d,
            "stand_count": sc, "stand_staff": ss, "source": "session",
            "device": str(getattr(bot, "target_device", None)), "tower": tower,
            "dry_run": dry_run, "sink": sinfo}


def m_gold_state(p):
    """金币两档的时间状态 + 开关现值，给设置子页读。内存即真源，不重新读盘。

    packs 交出去的是快照不是活引用：引擎那边随时可能写 next_due，
    直接给引用会让序列化拿到半改状态（不崩，但界面会显示出不一致的一帧）。
    """
    store = gold_store()
    return {"packs": {k: dict(v) for k, v in store.data["packs"].items()},
            "path": store.path,
            "error": store.error,
            "enabled": bool(_cfg_now().get("gold_shop_enabled", False))}


def m_bridge_shutdown(p):
    """无头常驻桥的正常收尾入口（CLI 的 stop/close 用）。

    只允许无头桥；带界面的实例由前端管生死的，远程关掉它会让界面引擎凭空消失。
    先优雅停 bot（落当日统计、释放文件锁），再置主循环退出标志。
    """
    if not _headless():
        return {"error": "带界面的实例不接受远程关闭，请关闭窗口", "code": "UI_OWNED"}
    bot = _bot
    if bot is not None and getattr(bot, "running", False):
        try:
            bot.stop()
        except Exception:
            traceback.print_exc()
    _shutdown.set()
    return {"shutting_down": True, "pid": os.getpid()}


METHODS = {
    "hello": m_hello, "config.load": m_config_load, "config.save": m_config_save,
    "config.apply": m_config_apply,
    "device.scan": m_device_scan, "device.connect": m_device_connect,
    "airports.get": m_airports_get, "airports.put": m_airports_put,
    "airports.create": m_airports_create,
    "airports.delete": m_airports_delete, "airports.reorder": m_airports_reorder,
    "airports.align_default": m_airports_align_default,
    "bot.start": m_bot_start, "bot.stop": m_bot_stop, "bot.pause": m_bot_pause,
    "runtime.status": m_runtime_status, "runtime.stats": m_runtime_stats,
    "gold_shop.state": m_gold_state,
    "notify.test": m_notify_test,
    "bridge.shutdown": m_bridge_shutdown,
}

_RPC_DIAG_METHODS = {
    "config.save", "config.apply", "device.connect",
    "airports.put", "airports.create", "airports.delete", "airports.reorder",
    "airports.align_default", "bot.start", "bot.stop", "bot.pause",
}
_RPC_SECRET_KEYS = (
    "token", "secret", "password", "webhook", "keyword", "api_key", "access_key",
)


def _redact_rpc(value):
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            lowered = str(key).lower()
            out[key] = "***" if any(s in lowered for s in _RPC_SECRET_KEYS) \
                else _redact_rpc(item)
        return out
    if isinstance(value, list):
        return [_redact_rpc(item) for item in value]
    return value


def sync_rpc_diagnostics(cfg):
    global _rpc_diagnostics_enabled
    _rpc_diagnostics_enabled = bool(cfg.get("developer_rpc_diagnostics_enabled", False))


def rpc_diag_should_log(method, full=False):
    """关键诊断只记录低频控制方法；显式 WOA_RPC_TRACE 才放开全量。"""
    return bool(full or method in _RPC_DIAG_METHODS)


def rpc_diag_brief(method, params, limit=240):
    payload = params or {}
    if method == "config.apply":
        payload = payload.get("changes", payload)
    return json.dumps(_redact_rpc(payload), ensure_ascii=False)[:limit]


def _respond(rid, result=None, error=None, reply=None):
    """响应照旧走 stdout（前端按这个读），若请求来自命令连接则同帧再发回那连接。

    CLI 客户端只读自己那条 socket，不解析桥的 stdout。前端经由命令连接发的请求
    会多收一条它不读的响应（它的 listen 是空函数会照样消费掉），不影响原有逻辑。
    """
    if reply is not None:
        try:
            reply({"jsonrpc": "2.0", "id": rid,
                   **({"error": error} if error is not None else {"result": result})})
        except Exception:
            pass
    return sink.respond(rid, result=result, error=error)


def dispatch(req, reply=None):
    rid = req.get("id")
    method = req.get("method")
    if req.get("jsonrpc") != "2.0":
        return _respond(rid, error={"code": -32600, "message": "not jsonrpc 2.0"}, reply=reply)
    fn = METHODS.get(method)
    if fn is None:
        return _respond(rid, error={"code": -32601, "message": "unknown method %s" % method},
                        reply=reply)
    # 关键诊断默认只覆盖低频控制方法；WOA_RPC_TRACE 可临时放开全量。
    # 所有参数先脱敏，避免 webhook/token 等配置进入日志。
    trace = bool(os.environ.get("WOA_RPC_TRACE"))
    diag = trace or _rpc_diagnostics_enabled
    if diag and rpc_diag_should_log(method, full=trace):
        print(">>> [RPC] #%s %s %s" % (
            rid, method, rpc_diag_brief(method, req.get("params") or {})))
    try:
        res = fn(req.get("params") or {})
        if isinstance(res, dict):
            res.setdefault("proto", PROTO)
        if diag and rpc_diag_should_log(method, full=trace) and isinstance(res, dict):
            brief = {k: v for k, v in res.items() if k != "proto"}
            print(">>> [RPC] #%s %s -> %s" % (
                rid, method, json.dumps(_redact_rpc(brief), ensure_ascii=False)[:200]))
        return _respond(rid, result=res, reply=reply)
    except Exception as e:
        tb = traceback.format_exc()
        sink.notify("engine_error", {"method": method, "type": type(e).__name__,
                                     "message": str(e)[:500], "traceback": tb[-3000:]})
        return _respond(rid, error={"code": -32000, "message": str(e)[:300],
                                    "traceback": tb[-1500:]}, reply=reply)


def _handle_line(raw, reply=None):
    line = raw.decode("utf-8", "replace").strip()
    if not line:
        return
    try:
        req = json.loads(line)
    except Exception as e:
        sink.notify("protocol_error", {"reason": "bad json on stdin",
                                       "detail": str(e)[:200], "raw": line[:200]})
        return
    try:
        dispatch(req, reply=reply)
    except Exception:
        # dispatch 自己已经兜底；走到这里说明 sink 也炸了，只能往 stderr 喊
        traceback.print_exc(file=REAL_STDOUT and sys.stderr)


def _serve_lines(readline, name, q, reply=None):
    """把一行行指令塞进队列，**不在自己这条线程上执行**。

    为什么必须这样：引擎是按"主线程驱动"写的（Tk 版就是在主循环里调它）。实测把
    device.connect 放到工作线程上执行会直接挂死 —— 桥不崩、不报错、不回包，
    之后所有请求排队超时。所以读线程只负责收字节。

    reply 非空时是该连接专属的应答写回函数（命令 socket 连接用）；stdin 路线为 None，
    响应只走 stdout（协议既有行为）。
    """
    while True:
        try:
            line = readline()
        except OSError as e:
            _note_exit("%s 读失败：%r" % (name, e))
            return
        if not line:
            _note_exit("%s 对端关闭" % name)
            return
        q.put((line, reply))


def start_command_socket():
    """指令通道：127.0.0.1 上随机端口的 socket，取代 stdin。

    为什么非换不可：实测 Dart 当父进程时，会在子进程跑起来之后若干秒关掉 stdin 的
    写端 —— 桥读到 EOF、按"没人再发指令"干净退出、退出码 0、界面上一个字都看不到；
    同一条管道换成 Python 当父进程则 30 秒不复发。也就是说 **stdio 管道的生命周期
    不归我们管**。日志与回包继续走 stdout（那个方向实测稳定），只把"发指令"挪过来。

    只绑 127.0.0.1、只接一个连接、首行必须匹配 token —— 否则本机任意进程都能连上来
    发 bot.start。
    """
    token = secrets.token_hex(16)
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    def serve():
        global _cmd_connected
        # 循环 accept：先到先审，token 不对就拒掉继续等 —— 否则本机任何进程抢先把
        # 这个口连上，就能把我们锁在外面。
        # 鉴权成功后**不关监听**：UI 侧命令通道饿死时会销毁旧连接并重连（2026-10-24
        # trace 饿死事件后加的加固），一次重连不该把桥锁在旧连接上。每条鉴权过的
        # 连接各起一只读线程；旧连接被 UI 销毁时它的读线程读到 EOF 自然退出。
        n = 0
        while True:
            try:
                conn, _addr = srv.accept()
            except OSError as e:
                _cmd_closed.set()
                _note_exit("命令 socket accept 失败：%r" % (e,))
                return
            try:
                f = conn.makefile("rb")
                if f.readline().strip() != token.encode():
                    _note_exit("命令通道 token 不匹配，拒掉这个连接")
                    conn.close()
                    continue
            except OSError as e:
                _note_exit("命令通道鉴权读失败：%r" % (e,))
                try:
                    conn.close()
                except OSError:
                    pass
                continue
            n += 1
            _cmd_connected = True
            _note_exit("命令通道已鉴权（连接 #%d），开始收指令" % n)
            threading.Thread(target=_serve_conn, args=(conn, f, n),
                             daemon=True, name="CmdSocket#%d" % n).start()

    th = threading.Thread(target=serve, daemon=True, name="CmdSocket")
    th.start()
    return port, token, th


def _serve_conn(conn, f, n):
    """单条鉴权连接的读线程。对端关闭是重连时的常规事件：只收自己这条连接，
    不设 `_cmd_closed` —— 那个事件现在只表示监听循环结束，否则 UI 一次重连
    就会让桥以为前端走了而自杀。

    该连接的响应同帧回写给它自己（reply），CLI 只读自己的 socket 就能拿到；
    stdout 照旧也有一份（前端按这个读，忽略不是自己 id 的帧）。
    """
    w = conn.makefile("wb")

    def reply(msg):
        line = (json.dumps(msg, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
        try:
            w.write(line)
            w.flush()
        except OSError:
            pass

    try:
        _serve_lines(f.readline, "命令socket#%d" % n, _cmd_q, reply=reply)
    finally:
        for x in (w, conn):
            try:
                x.close()
            except OSError:
                pass


def stdin_reader():
    """stdin 仍然收指令：手动跑桥（没有 WOA_UI_PID）时它是唯一通道。

    有前端时它退化成备用 —— 前端单方面关掉写端并不等于 UI 走了，那种情况下必须继续
    活着，否则挂机中的引擎会因为一条管道的生命周期而消失（这正是本 bug 的原始症状）。
    无头模式（WOA_HEADLESS=1）不读 stdin：CLI 走命令 socket，stdin 没人在意（关闭
    也不该让桥退出）。
    """
    if _headless():
        return
    try:
        _serve_lines(sys.stdin.buffer.readline, "stdin", _cmd_q)
    except Exception:
        _note_exit("stdin 读取线程崩了\n%s" % traceback.format_exc()[-2000:])
    finally:
        _stdin_done.set()


def _ui_pid():
    return int(os.environ.get("WOA_UI_PID", "0") or 0)


# ---------------- 父进程看门狗 ----------------
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259


def _note_exit(reason):
    """把"我为什么退出"另外落一份盘。

    只靠 sink.notify 不够：那是一条要排队、可能正堵在管道上、也可能根本没机会被
    读走的通道。实测桥在挂机中途消失、退出码 0、界面上一个字都没留下，就是因为
    死因只走了 notify。落盘是最后一道还能说出口的话，也是区分"被外部杀"与
    "自己退"的唯一凭据：只有 start 行没有退出行 = 没跑到清理代码 = 外部终止。
    """
    try:
        path = os.path.join(_config_dir(), "engine_exit.log")
        with open(path, "a", encoding="utf-8") as f:
            f.write("%s pid=%d ui=%s %s\n" % (
                time.strftime("%m-%d %H:%M:%S"), os.getpid(),
                os.environ.get("WOA_UI_PID", "-"), reason))
    except Exception:
        pass


def _parent_gone(ppid):
    """UI 进程是否已经没了。

    Job Object 帮不上这里：它管的是"我死后我的子孙一起死"，不是"我爸死后我要死"。
    管道 EOF 也等不到：桥派生的子进程（adb 等）继承了 stdin 读端，父进程死了
    读端仍被占着，for line in sys.stdin 会永远阻塞。实测强杀 UI 后桥确实活了下来。
    """
    k32 = ctypes.windll.kernel32
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetExitCodeProcess.restype = wintypes.BOOL
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, ppid)
    if not h:
        return True                      # 打不开 = 已经不在了
    try:
        code = wintypes.DWORD()
        if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
            return True
        return code.value != STILL_ACTIVE
    finally:
        k32.CloseHandle(h)


def start_parent_watchdog(sink_ref, interval=1.0):
    raw = REAL_STDOUT
    ppid = int(os.environ.get("WOA_UI_PID", "0") or 0)
    if ppid <= 0:
        return None                      # 手动跑桥时不要自杀

    def loop():
        while True:
            time.sleep(interval)
            try:
                if _parent_gone(ppid):
                    _note_exit("watchdog: 判定 UI %d 已不在" % ppid)
                    break
            except Exception as e:
                _note_exit("watchdog: 判定过程抛异常 %r" % (e,))
                break                    # 判不准时宁可退，也不留孤儿引擎
        try:
            sink_ref.notify("engine_died", {"reason": "parent ui exited"})
        except Exception:
            pass
        try:
            sink_ref.close()
        except Exception:
            pass
        try:
            raw.flush()
        except Exception:
            pass
        os._exit(0)                      # 硬退：此时 UI 已经没了，没人会读响应

    th = threading.Thread(target=loop, daemon=True, name="ParentWatchdog")
    th.start()
    return th


def _thread_excepthook(args):
    """工作线程炸了也要让前端看得见，不能只转圈（坑 #5）"""
    sink.notify("engine_error", {
        "where": "thread:%s" % (args.thread.name if args.thread else "?"),
        "type": args.exc_type.__name__, "message": str(args.exc_value)[:400],
        "traceback": "".join(traceback.format_exception(
            args.exc_type, args.exc_value, args.exc_traceback))[-3000:]})


def main():
    global sink, hub, _instance_id
    _instance_id = int(os.environ.get("WOA_INSTANCE", "1"))
    if not acquire_instance_lock():
        # 同实例已有桥在跑：再起一个就是两个引擎抢同一台设备。stdout 说一句原因后退出。
        import sys as _sys
        _sys.stderr.write("instance %d is already running (bridge lock held)\n" % _instance_id)
        _sys.stderr.flush()
        os._exit(3)
    import notifier as _notifier
    hub = _notifier.NotificationHub(
        config_reader=_cfg_now,
        device_reader=lambda: str(getattr(_bot, "target_device", None) or ""),
    )
    sink = ProtocolSink(REAL_STDOUT, qmax=int(os.environ.get("WOA_QMAX", "4000")),
                        on_line=hub.on_line)
    sys.stdout = sink
    sys.stderr = sys.stderr          # stderr 留给原始文本，前端单独收
    jr = install_job_object()
    install_job_object._result = jr
    threading.excepthook = _thread_excepthook
    _note_exit("start py=%s job=%s" % (sys.version.split()[0], jr))
    # 先预热再开门：没预热完就报 engine_ready，前端会连着发 scan/connect，
    # 而 scan 的调用链也要 import —— 两条线程互相等 import 锁就是死锁。
    print("引擎预热中（首次导入 numpy/cv2/OCR，冷启动约 30 秒）…", flush=True)
    warm_engine()
    start_parent_watchdog(sink)
    port, token, _cmd_th = start_command_socket()
    _state_info.update({"port": port, "token": token,
                        "owner": "headless" if _headless() else "ui",
                        "started": time.time()})
    refresh_state_file()

    sink.notify("engine_ready", {"proto": PROTO, "pid": os.getpid(),
                                 "instance": _instance_id, "job_object": jr,
                                 "cmd_port": port, "cmd_token": token,
                                 "config_path": _config_path(),
                                 "config_exists": os.path.exists(_config_path())})
    threading.Thread(target=stdin_reader, daemon=True, name="StdinReader").start()

    # 指令在**主线程**上执行（引擎就是按主线程驱动写的，挪到工作线程会挂死，
    # 见 _serve_lines）。读线程只往 _cmd_q 里塞。
    # 什么时候算"没人要我了"：带前端时看命令 socket（stdin 可能被前端单方面关掉，
    # 那不代表 UI 走了 —— UI 真走了由看门狗负责，1 秒内到点）；手动跑时看 stdin；
    # 无头模式不看 stdin 也不看 socket 关闭，只有 bridge.shutdown 能让它走。
    ui = _ui_pid()
    while True:
        try:
            item = _cmd_q.get(timeout=0.5)
        except queue.Empty:
            if _shutdown.is_set():
                break
            if _headless():
                continue
            if (ui and _cmd_closed.is_set()) or (not ui and _stdin_done.is_set()):
                break
            continue
        if isinstance(item, tuple):
            line, reply = item
        else:
            line, reply = item, None
        _handle_line(line, reply=reply)
        if _shutdown.is_set():
            break
    if _shutdown.is_set():
        reason = "bridge.shutdown 请求退出"
    elif _headless():
        reason = "headless 主循环结束"
    else:
        reason = "stdin closed" if not ui else (
            "command socket closed" if _cmd_connected else "no front-end on cmd socket")
    _note_exit("%s 后自己退出" % reason)
    remove_state_file()
    sink.notify("engine_died", {"reason": reason})
    sink.close()
    os._exit(0)


if __name__ == "__main__":
    main()

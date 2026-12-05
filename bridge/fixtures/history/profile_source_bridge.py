"""WOA 引擎的 JSON-RPC 桥。唯一新增的引擎侧代码 —— engine/ 下一行都没改。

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
import secrets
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


def _config_bridge(cfg):
    emit_state(kind="config", data=str(cfg)[:400])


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


def _airport_switch(code, prev):
    """引擎认出"现在在 X 机场"之后要做的事：落覆盖键 → 打到活对象 → 记 current → 报 UI。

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
        r = m_config_save({"data": ov, "merge": True})
        if r.get("error"):
            # 盘没写成就不许打内存/发事件，否则界面显示新档而配置还是旧的
            out["error"] = "覆盖键没写进 config.json：%s" % r.get("error")
            return out
        cfg = _cfg_now()
        cfg.update(ov)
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
            out["applied"] = sorted(ov)      # 没在跑：下次 start_bot 会整份 apply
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
    out = {"current": store.current,
           "override_keys": list(OVERRIDE_KEYS),
           "profiles": {c: {"note": v.get("note") if isinstance(v, dict) else None,
                            "overrides": (v.get("overrides") if isinstance(v, dict) else {}) or {}}
                        for c, v in prof.items()}}
    if store.error:
        out["error"] = store.error
    return out


def m_airports_put(p):
    """写一档机场配置。**只写 airports.json。**

    三条口径都是刻意的：

    * 覆盖键先过 `split_overrides` 的白名单，白名单外的原样报成 `refused` ——
      和引擎切档时用的是同一个函数，所以"界面能存"与"切档会用"不可能脱钩。
    * overrides 是**合并**进那一档现有的内容，不是整份替换：面板一次只改一两个键，
        替换会把没在这一次改动里的键抹掉（Tk 与手改文件也共用这份）。
    * 不打到活的 bot 上。当前档的覆盖键要等下一次切档才生效，这条得如实回给界面
      （`effective`），否则用户会以为拨完就开始按新档跑。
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
    emit_state(airport=store.current, profiles={c: (v.get("overrides") or {})
                                                for c, v in (store.data.get("profiles") or {}).items()})
    return {"saved": code, "overrides": cur, "refused": refused,
            "note": prof.get("note"), "applied_now": False,
            "effective": "next_switch"}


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


def _config_dir():
    """配置的唯一点。打包态走 %APPDATA%\\WOA_AutoBot，与 Tk 版同一个文件。"""
    base = os.environ.get("WOA_DATA_DIR")
    if not base:
        appdata = os.environ.get("APPDATA")
        base = os.path.join(appdata, "WOA_AutoBot") if appdata else ROOT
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


def m_config_load(p):
    path = _config_path(p.get("instance"))
    if not os.path.exists(path):
        return {"path": path, "exists": False, "data": {}}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return {"path": path, "exists": True, "data": json.load(f)}
    except Exception as e:
        return {"path": path, "exists": True, "data": {}, "error": repr(e)}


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
      needs_restart  只在 start 时读一次（adb_path / 公网目标 / MuMu 路径）
      unknown_key    引擎根本不读（手机通知、外观、金币提醒等）
    """
    changes = p.get("changes")
    if not isinstance(changes, dict) or not changes:
        return {"error": "changes 必须是非空对象", "code": "BAD_PARAMS"}
    bot = _bot
    if bot is None or not getattr(bot, "running", False):
        # 没在跑：下次 start_bot 会整份 apply_config_to_bot，这里不需要动
        return {"deferred": sorted(changes), "running": False}
    cfg = _cfg_now()
    cfg.update(changes)          # 成对的键（slide_min/max）要看到合并后的另一端
    out = {"applied": [], "needs_restart": {}, "unknown_key": [], "errors": {},
           "running": True}
    for key in sorted(changes):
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
        applied = glue.apply_config_to_bot(bot, cfg)   # 关键：31 个 setter + 钳制
        # 去重缓存跟文件对齐：不对准的话，启动后第一次识别就把"本来就在的机场"当成
        # 一次切档，把覆盖键又打一遍、UI 又弹一次 toast。
        bot.airport_current = airports().current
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
        bot.paused = bool(p.get("paused", not getattr(bot, "paused", False)))
        emit_state(kind="paused", paused=bot.paused)
        return {"paused": bot.paused}
    except Exception as e:
        return {"error": repr(e)}


def m_runtime_status(p):
    bot = _bot
    if bot is None:
        return {"exists": False, "running": False, "paused": False}
    return {"exists": True, "running": bool(getattr(bot, "running", False)),
            "paused": bool(getattr(bot, "paused", False)),
            "device": str(getattr(bot, "target_device", None))}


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
    if bot is None:
        return {"exists": False, "runtime": "—", "approach": 0, "depart": 0,
                "stand_count": 0, "stand_staff": 0, "source": "none",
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
    return {"exists": True, "running": bool(getattr(bot, "running", False)),
            "paused": bool(getattr(bot, "paused", False)),
            "runtime": dur, "approach": a, "depart": d,
            "stand_count": sc, "stand_staff": ss, "source": "session",
            "device": str(getattr(bot, "target_device", None)), "sink": sinfo}


METHODS = {
    "hello": m_hello, "config.load": m_config_load, "config.save": m_config_save,
    "config.apply": m_config_apply,
    "device.scan": m_device_scan, "device.connect": m_device_connect,
    "airports.get": m_airports_get, "airports.put": m_airports_put,
    "bot.start": m_bot_start, "bot.stop": m_bot_stop, "bot.pause": m_bot_pause,
    "runtime.status": m_runtime_status, "runtime.stats": m_runtime_stats,
}


def dispatch(req):
    rid = req.get("id")
    method = req.get("method")
    if req.get("jsonrpc") != "2.0":
        return sink.respond(rid, error={"code": -32600, "message": "not jsonrpc 2.0"})
    fn = METHODS.get(method)
    if fn is None:
        return sink.respond(rid, error={"code": -32601, "message": "unknown method %s" % method})
    # 排查"界面改了、引擎没动"时必须能一眼看出请求到没到桥。之前这段完全不可见，
    # 于是"没发出""发了没回""回了但被界面吞掉"三种情况在外部看起来一模一样。
    trace = bool(os.environ.get("WOA_RPC_TRACE"))
    if trace:
        p = req.get("params") or {}
        brief = p.get("changes") if method == "config.apply" else p
        print(">>> [RPC] #%s %s %s" % (rid, method,
                                       json.dumps(brief, ensure_ascii=False)[:160]))
    try:
        res = fn(req.get("params") or {})
        if isinstance(res, dict):
            res.setdefault("proto", PROTO)
        if trace and isinstance(res, dict):
            print(">>> [RPC] #%s %s -> %s" % (rid, method, json.dumps(
                {k: v for k, v in res.items() if k != "proto"}, ensure_ascii=False)[:200]))
        return sink.respond(rid, result=res)
    except Exception as e:
        tb = traceback.format_exc()
        sink.notify("engine_error", {"method": method, "type": type(e).__name__,
                                     "message": str(e)[:500], "traceback": tb[-3000:]})
        return sink.respond(rid, error={"code": -32000, "message": str(e)[:300],
                                        "traceback": tb[-1500:]})


def _handle_line(raw):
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
        dispatch(req)
    except Exception:
        # dispatch 自己已经兜底；走到这里说明 sink 也炸了，只能往 stderr 喊
        traceback.print_exc(file=REAL_STDOUT and sys.stderr)


def _serve_lines(readline, name, q):
    """把一行行指令塞进队列，**不在自己这条线程上执行**。

    为什么必须这样：引擎是按"主线程驱动"写的（Tk 版就是在主循环里调它）。实测把
    device.connect 放到工作线程上执行会直接挂死 —— 桥不崩、不报错、不回包，
    之后所有请求排队超时。所以读线程只负责收字节。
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
        q.put(line)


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
        while not _cmd_connected:
            try:
                conn, _addr = srv.accept()
            except OSError as e:
                _note_exit("命令 socket accept 失败：%r" % (e,))
                return
            try:
                f = conn.makefile("rb")
                if f.readline().strip() != token.encode():
                    _note_exit("命令通道 token 不匹配，拒掉这个连接")
                    conn.close()
                    continue
                _cmd_connected = True
                _note_exit("命令通道已鉴权，开始收指令")
                srv.close()              # 鉴权过了就不再收别的连接
                _serve_lines(f.readline, "命令socket", _cmd_q)
            except OSError as e:
                _note_exit("命令 socket 出错：%r" % (e,))
            finally:
                _cmd_closed.set()
                try:
                    conn.close()
                except OSError:
                    return

    th = threading.Thread(target=serve, daemon=True, name="CmdSocket")
    th.start()
    return port, token, th


def stdin_reader():
    """stdin 仍然收指令：手动跑桥（没有 WOA_UI_PID）时它是唯一通道。

    有前端时它退化成备用 —— 前端单方面关掉写端并不等于 UI 走了，那种情况下必须继续
    活着，否则挂机中的引擎会因为一条管道的生命周期而消失（这正是本 bug 的原始症状）。
    """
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
    global sink, _instance_id
    _instance_id = int(os.environ.get("WOA_INSTANCE", "1"))
    sink = ProtocolSink(REAL_STDOUT, qmax=int(os.environ.get("WOA_QMAX", "4000")))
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

    sink.notify("engine_ready", {"proto": PROTO, "pid": os.getpid(),
                                 "instance": _instance_id, "job_object": jr,
                                 "cmd_port": port, "cmd_token": token,
                                 "config_path": _config_path(),
                                 "config_exists": os.path.exists(_config_path())})
    threading.Thread(target=stdin_reader, daemon=True, name="StdinReader").start()

    # 指令在**主线程**上执行（引擎就是按主线程驱动写的，挪到工作线程会挂死，
    # 见 _serve_lines）。读线程只往 _cmd_q 里塞。
    # 什么时候算"没人要我了"：带前端时看命令 socket（stdin 可能被前端单方面关掉，
    # 那不代表 UI 走了 —— UI 真走了由看门狗负责，1 秒内到点）；手动跑时看 stdin。
    ui = _ui_pid()
    reason = ""
    while True:
        try:
            line = _cmd_q.get(timeout=0.5)
        except queue.Empty:
            if (ui and _cmd_closed.is_set()) or (not ui and _stdin_done.is_set()):
                break
            continue
        _handle_line(line)
    reason = "stdin closed" if not ui else (
        "command socket closed" if _cmd_connected else "no front-end on cmd socket")
    _note_exit("%s 后自己退出" % reason)
    sink.notify("engine_died", {"reason": reason})
    sink.close()
    os._exit(0)


if __name__ == "__main__":
    main()

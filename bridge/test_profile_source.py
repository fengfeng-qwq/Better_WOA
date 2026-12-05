# -*- coding: utf-8 -*-
"""配置档 beta 步 2：`airports.json` 是唯一真源（切档不镜像 + 启动重放）。

翻掉的行为：以前 `_airport_switch` 会把这一档的覆盖键**镜像写进 config.json**，而
`m_bot_start` 只对齐 `airport_current`、**不重放**该档 —— 于是同一个值有两个来源，
重启后以 config.json 为准，备忘录变成只写不读；Tk 那边整份保存一次还会把它悄悄推翻。

三段，每段都带反向对照（不然断言可能在空转）：
  §1 切档：新版 config.json 逐字节不变；旧版（238d80a）放临时进程里跑，它确实会变
  §2 启动重放：有档 → 打到活对象的是档里的值；无档 → 用的是 config.json 的值
  §3 生效值口径：`_cfg_with_profile` 三种情形（无档 / 有档 / 档里缺键）

跑法：python bridge/test_profile_source.py（非零退出码 = 用例失败）
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
import history_fixtures  # noqa: E402  （同目录兄弟模块，脚本目录天然在 sys.path[0]）
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
from core import paths  # noqa: E402

# 临时沙箱一律开在工作区的 tmp/（PATH 约定见 core/paths.py；没有就退回系统临时目录）
TMP_ROOT = paths.tmp_dir()
os.environ["WOA_DATA_DIR"] = ""
import bridge  # noqa: E402
from core.airport_id import AirportStore  # noqa: E402

fails = []
OLD_REV = "238d80a"          # 步 2 之前：镜像还在、启动不重放
OLD_FIXTURE = "profile_source_bridge.py"   # 固定基线，公开快照不含旧 Git 历史


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


class FakeBot(object):
    """记录每一次 setter；`set_*` 之外的属性一律按"没有"处理（getattr 带默认值才拿得到）。"""

    def __init__(self):
        self.calls = []
        self.started = False
        self.running = False
        self.paused = False

    def start(self):
        self.started = True

    def set_device(self, serial):
        self.calls.append(("set_device", (serial,), ()))

    def __getattr__(self, name):
        if name.startswith("set_"):
            def rec(*a, **kw):
                self.calls.append((name, a, tuple(sorted(kw.items()))))
            return rec
        raise AttributeError(name)

    def value_of(self, setter):
        last = None
        for n, a, _kw in self.calls:
            if n == setter and a:
                last = a[0]
        return last


class patched(object):
    """临时换掉几个属性，退出时原样装回去 —— 包括"这个属性本来不存在"那种情况。

    §3/§4 要把 get_bot / emit_state / 两个 glue 函数换成假的，不装回去就会污染
    同一进程里后面的用例（桥是模块级单例，这个文件里到处是 bridge._bot = ...）。
    """

    def __init__(self, *pairs):
        self.pairs = pairs
        self.saved = []

    def __enter__(self):
        for obj, name, val in self.pairs:
            had = hasattr(obj, name)
            self.saved.append((obj, name, had, getattr(obj, name, None)))
            setattr(obj, name, val)
        return self

    def __exit__(self, *a):
        for obj, name, had, val in reversed(self.saved):
            if had:
                setattr(obj, name, val)
            else:
                try:
                    delattr(obj, name)
                except AttributeError:
                    pass
        return False


def sandbox(seed_overrides=None, current="ZRH", cfg=None):
    """换一个 WOA_DATA_DIR：config.json + airports.json 各写一份，桥的单例复位。"""
    d = tempfile.mkdtemp(prefix="profile_src_", dir=TMP_ROOT)
    os.environ["WOA_DATA_DIR"] = d
    with open(os.path.join(d, "config.json"), "w", encoding="utf-8") as f:
        json.dump(cfg or {"bonus_staff": False, "auto_delay_enabled": False,
                          "auto_delay_units": 3, "route_back_minutes": 5,
                          "speed_mode": True}, f, indent=4, ensure_ascii=False)
    s = AirportStore(os.path.join(d, "airports.json"))
    if seed_overrides:
        s.put_profile(current, note="当前档", overrides=seed_overrides)
        s.set_current(current)
    bridge._airports = s
    bridge._bot = None
    return d


def cleanup(d):
    shutil.rmtree(d, ignore_errors=True)
    bridge._airports = None
    bridge._bot = None
    os.environ["WOA_DATA_DIR"] = ""


def read_cfg(d):
    return open(os.path.join(d, "config.json"), "rb").read()


print("=== 1) 切档不再镜像：新版 config.json 逐字节不变")
d = sandbox(seed_overrides={"auto_delay_enabled": False, "auto_delay_units": 7}, current="HKG")
try:
    before = read_cfg(d)
    bot = FakeBot()
    bot.running = True
    bridge._bot = bot
    real_emit, bridge.emit_state = bridge.emit_state, (lambda **kw: None)
    try:
        r = bridge._airport_switch("HKG", "ZRH")
    finally:
        bridge.emit_state = real_emit
    check(r.get("error") is None, "切档本身不该报错（实得 %r）" % (r,))
    check(sorted(r["applied"]) == ["auto_delay_enabled", "auto_delay_units"],
          "档里带的两个键都要被算成 applied（值没变那个由 setter 自己早退，"
          "不是 apply_one 的判断）（实得 %r）" % (r.get("applied"),))
    check(read_cfg(d) == before,
          "config.json 一个字节都不该被切档动到 —— 真源已经是 airports.json（实得变了）")
    check(bot.value_of("set_auto_delay_units") == 7,
          "值要打到活的对象上（实得 %r）" % (bot.value_of("set_auto_delay_units"),))
    check(bridge._cfg_now().get("auto_delay_units") == 3,
          "盘上的全局值仍是 3：档的 7 只活在内存里这一次生效")
finally:
    cleanup(d)

print("=== 2) 反证：旧版（%s）同样的切档确实会写进 config.json" % OLD_REV)
tmpd = tempfile.mkdtemp(prefix="ab_mirror_", dir=TMP_ROOT)
try:
    src = history_fixtures.read_text(OLD_FIXTURE).encode("utf-8")
    os.makedirs(os.path.join(tmpd, "bridge"))
    with open(os.path.join(tmpd, "bridge", "bridge.py"), "wb") as fh:
        fh.write(src)
    old_dir = os.path.join(tmpd, "data")
    os.makedirs(old_dir)
    script = os.path.join(tmpd, "run_old.py")
    with open(script, "w", encoding="utf-8") as fh:
        fh.write(u"""
# -*- coding: utf-8 -*-
import json, os, sys
sys.path.insert(0, %r)                       # 旧版 bridge.py 优先
sys.path.insert(1, %r)                       # engine_glue 等仍用当前版
sys.path.append(%r)
os.environ['WOA_DATA_DIR'] = %r
with open(os.path.join(%r, 'config.json'), 'w', encoding='utf-8') as f:
    json.dump({'auto_delay_enabled': False, 'auto_delay_units': 3,
               'bonus_staff': False}, f)
import bridge
from core.airport_id import AirportStore
s = AirportStore(os.path.join(%r, 'airports.json'))
s.put_profile('HKG', note='香港', overrides={'auto_delay_units': 7})
s.set_current('ZRH')
bridge._airports = s
bridge.emit_state = lambda **kw: None


class B(object):
    running = True
    paused = False
    calls = []

    def __getattr__(self, n):
        def rec(*a, **k):
            B.calls.append((n, a))
        return rec


bridge._bot = B()
r = bridge._airport_switch('HKG', 'ZRH')
after = json.load(open(os.path.join(%r, 'config.json')))
sys.stdout.write('WROTE=%%s UNITS=%%s\\n' %% (after.get('auto_delay_units') == 7,
                                             after.get('auto_delay_units')))
""" % (os.path.join(tmpd, "bridge"), os.path.join(ROOT, "bridge"),
       os.path.join(ROOT, "engine"), old_dir, old_dir, old_dir, old_dir))
    out = subprocess.check_output([sys.executable, script], cwd=ROOT,
                                  env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    line = out.decode("utf-8", "replace").strip().splitlines()[-1]
    check("WROTE=True" in line,
          "反证成立：旧版确实把档里的 7 镜像写进了 config.json（%s）—— §1 那条不是空断言" % line)
finally:
    cleanup(d)
    shutil.rmtree(tmpd, ignore_errors=True)

print("=== 3) 启动重放：m_bot_start 按当前档把值盖上去")
d = sandbox(seed_overrides={"bonus_staff": True, "auto_delay_units": 5}, current="HKG")
fb = FakeBot()
try:
    with patched((bridge, "get_bot", lambda: fb),
                 (bridge, "emit_state", lambda **kw: None),
                 (bridge.glue, "connect_public_targets", lambda x: None),
                 (bridge.glue, "try_mumu_adb", lambda s, c: None)):
        r = bridge.m_bot_start({"serial": "127.0.0.1:16384"})
    check(r.get("error") is None, "启动不该报错（实得 %r）" % (r.get("error"),))
    check(fb.value_of("set_bonus_staff_feature") is True,
          "config.json 里 bonus_staff=False，但 HKG 档写的是 True → 启动要打到 True（实得 %r）"
          % (fb.value_of("set_bonus_staff_feature"),))
    check(fb.value_of("set_auto_delay_units") == 5,
          "续延档位按档里的 5（实得 %r）" % (fb.value_of("set_auto_delay_units"),))
    check(fb.value_of("set_auto_delay_enabled") is False,
          "硬约束：档里没写它就必须是关（实得 %r）" % (fb.value_of("set_auto_delay_enabled"),))
    check(fb.started is True,
          "m_bot_start 要真的走到 start()（假 bot 的 running 不会自己置位，"
          "真 WoaBot 在 start() 里设）started=%r" % (fb.started,))
    check(fb.value_of("set_speed_mode") is True,
          "被踢出白名单的键仍照 config.json 走（True）—— 重放不该顺手改它")
finally:
    cleanup(d)

print("=== 4) 反向：当前机场没有档 → 用的就是 config.json 那份")
d = sandbox(seed_overrides=None, current=None)
fb = FakeBot()
try:
    with patched((bridge, "get_bot", lambda: fb),
                 (bridge, "emit_state", lambda **kw: None),
                 (bridge.glue, "connect_public_targets", lambda x: None),
                 (bridge.glue, "try_mumu_adb", lambda s, c: None)):
        bridge.m_bot_start({"serial": "127.0.0.1:16384"})
    check(fb.value_of("set_bonus_staff_feature") is False,
          "没档时 bonus_staff 该用全局的 False（实得 %r）—— §3 那条断言才有对照"
          % (fb.value_of("set_bonus_staff_feature"),))
    check(fb.value_of("set_auto_delay_units") == 3, "没档时续延档位用全局的 3（实得 %r）"
          % (fb.value_of("set_auto_delay_units"),))
finally:
    cleanup(d)

print("=== 5) 生效值口径：`_cfg_with_profile` 三种情形")
d = sandbox(seed_overrides={"auto_delay_units": 9}, current="HKG")
try:
    c = bridge._cfg_with_profile("HKG")
    check(c["auto_delay_units"] == 9 and c["bonus_staff"] is False,
          "有档：档里的盖上去、档里没写的跟全局（实得 %r）" % ({k: c[k] for k in ("auto_delay_units", "bonus_staff")},))
    check(bridge._cfg_now()["auto_delay_units"] == 3,
          "算生效值不许把全局那份改掉（盘上/内存都该还是 3）")
    check(bridge._cfg_with_profile("TNA")["auto_delay_units"] == 3,
          "没建档的机场（TNA）原样用全局")
    check(bridge._cfg_with_profile()["auto_delay_units"] == 9,
          "不传 code 就按当前档（current=HKG）")
    # 白名单外的键即使在档里也不许盖上去（切档与重放共用同一个 split_overrides）
    st = bridge.airports()
    st.data["profiles"]["HKG"]["overrides"]["adb_path"] = r"X:\坏\adb.exe"
    st._write()
    c2 = bridge._cfg_with_profile("HKG")
    check("adb_path" not in c2,
          "档里塞了白名单外的键也不许参与重放（沙箱 config 本来就没这个键，"
          "它一出现就说明档里的坏值混进来了）实得 keys=%r"
          % sorted(k for k in c2 if "adb" in k))
finally:
    cleanup(d)

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

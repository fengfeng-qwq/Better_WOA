# -*- coding: utf-8 -*-
"""T7 机场档：认得出来、切得过去、只动覆盖键、认不出就不动（不碰设备）。

规格里的验收口径逐条对上：
  · 识别（真帧 ZRH/HKG/INN + 假 ocr 的判据表）
  · 同一机场不重复切
  · 换帧触发一次切档事件
  · 切档**不回写 config.json**（真源是 airports.json），值只打到活的 bot 对象上
  · 识别失败不切档
  · 暂停中不切档
  · 日志行不许带 ⚠️/超时 —— 那两个串会喂防卡死计数，诊断行写错字符就是真打设备

真帧在仓库外（含账号信息，绝不进 git）：E:\\Better_WOA\\tmp\\airport_probe。
模型或帧不在时对应段落打 SKIP，不算失败 —— 但会大声打出来。

跑法：python bridge/test_airport_profile.py（非零退出码 = 用例失败）
"""
import json
import os
import shutil
import sys

import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
from core import paths  # noqa: E402

# 沙箱一律开在 E:（C: 只剩几十 GB），每个用例换一个 WOA_DATA_DIR
TMP = paths.tmp_dir()
SANDBOX_ROOT = os.path.join(TMP, "airport_test")
FRAMES_DIR = os.path.join(TMP, "airport_probe")
os.environ["WOA_DATA_DIR"] = ""
import bridge  # noqa: E402
from core.airport_id import (AirportStore, read_airport, REGION_AIRPORT_CODE,  # noqa: E402
                             CODE_RE)
from core.textocr import TextOcr  # noqa: E402
from main_adb import WoaBot  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


class FakeOcr(object):
    """按帧回文本的假 rec。记 pad，好把"外扩只给 2"这条护栏钉住。"""

    def __init__(self, by_frame=None, text="", ok=True):
        self.by_frame = by_frame or {}
        self.text = text
        self.ok = ok
        self.pads = []
        self.rois = []

    def read_text(self, frame, roi, pad=6, do_trim=True):
        key = self.by_frame.get(id(frame), self.text)
        self.pads.append(pad)
        self.rois.append(roi)
        return key, (0.99 if key else 0.0)

    def available(self):
        return self.ok


class FakeAdb(object):
    def __init__(self, frame):
        self.frame = frame
        self.clicks = []

    def get_screenshot(self):
        return self.frame

    def locate_image(self, *a, **k):
        return None

    def click(self, x, y, **k):
        self.clicks.append((x, y))


def frame(name):
    p = os.path.join(FRAMES_DIR, name)
    return cv2.imread(p) if os.path.exists(p) else None


print("=== 1) read_airport 判据：形状说了算，不是置信度")
for text, want in [("ZRH", "ZRH"), ("HKG", "HKG"), ("INN", "INN"),
                   (" ZRH ", "ZRH"), ("zrh", None), ("ZR", None), ("ZRRH", None),
                   ("7RH", None), ("f", None), ("fe", None), ("ZRH 432", None),
                   ("", None)]:
    o = FakeOcr(text=text)
    code, conf, raw = read_airport(o, object(), REGION_AIRPORT_CODE)
    check(code == want, "%r → %r（实得 %r）" % (text, want, code))
    check(raw == text.strip(), "%r 的原始文本要一起交回（实得 %r）" % (text, raw))
    check(o.pads == [2] and o.rois == [REGION_AIRPORT_CODE],
          "必须按 pad=2 和徽章 ROI 去读（实得 pad=%r roi=%r）" % (o.pads, o.rois))
check(read_airport(None, object())[0] is None, "没有 ocr 时返回 None 而不是抛")
check(read_airport(FakeOcr(), None)[0] is None, "没有帧时返回 None 而不是抛")
check(bool(CODE_RE.match("ZRH")) and not CODE_RE.match("ZRHH"), "判据本身")

print("=== 2) 真帧：ZRH / HKG / INN 要认对，非主界面帧要被挡掉")
real = TextOcr()
shots = {"ZRH": frame("_o0.png"), "HKG": frame("load_1.png"), "INN": frame("inn_1.png")}
neg = frame("_a0.png")
if real.missing() is not None or not all(v is not None for v in shots.values()):
    print("     SKIP：模型不在（%s）或真帧缺失 —— 这一段要真模型 + 实机帧"
          % real.missing())
    check(True, "缺依赖不算失败")
else:
    for want, im in sorted(shots.items()):
        code, conf, raw = read_airport(real, im, REGION_AIRPORT_CODE)
        check(code == want, "真帧应读出 %s（实得 %r conf %.2f）" % (want, code, conf))
    ncode, nconf, nraw = read_airport(real, neg, REGION_AIRPORT_CODE)
    check(ncode is None, "非主界面帧（读到 %r）必须判成认不出来，实得 %r" % (nraw, ncode))
    p2 = read_airport(real, shots["ZRH"], REGION_AIRPORT_CODE, pad=2)[0]
    p6 = read_airport(real, shots["ZRH"], REGION_AIRPORT_CODE, pad=6)[0]
    print("     pad 对照：pad=0 %r / pad=2 %r / pad=6 %r（21 张真帧上三者一致）"
          % (read_airport(real, shots["ZRH"], REGION_AIRPORT_CODE, pad=0)[0], p2, p6))
    check(p2 == p6 == "ZRH", "pad 从 2 放到 6 不许改变结论（否则护栏是假的）")

print("=== 3) AirportStore：坏文件不许拖死引擎，写盘只动自己那部分")
d = os.path.join(SANDBOX_ROOT, "store_%d" % os.getpid())
shutil.rmtree(d, ignore_errors=True)
os.makedirs(d)
ap = os.path.join(d, "airports.json")
s = AirportStore(ap)
check(s.load()["current"] is None, "文件不存在时 current=None、不抛")
check(s.overrides("ZRH") == {}, "没有档就没有覆盖键（不许凭空造一档）")
s.put_profile("ZRH", note="苏黎世", overrides={"auto_delay_enabled": False})
s.put_profile("HKG", note="香港", overrides={"auto_delay_enabled": True,
                                             "auto_delay_units": 5})
check(s.set_current("ZRH")["current"] == "ZRH", "set_current 要落盘")
# 外部改过文件（Tk 或人手）之后 set_current 不许把人家那一档抹掉
raw = json.load(open(ap, encoding="utf-8"))
raw["profiles"]["TNA"] = {"note": "济南", "overrides": {}}
json.dump(raw, open(ap, "w", encoding="utf-8"), ensure_ascii=False)
s.set_current("HKG")
back = json.load(open(ap, encoding="utf-8"))
check(back["current"] == "HKG", "current 写进去了（实得 %r）" % back["current"])
check("TNA" in back["profiles"] and "ZRH" in back["profiles"],
      "写 current 不许丢掉别人加的一档（实得 %r）" % sorted(back["profiles"]))
check(back["profiles"]["ZRH"]["overrides"] == {"auto_delay_enabled": False},
      "覆盖键原样（实得 %r）" % (back["profiles"]["ZRH"]["overrides"],))
check(not [f for f in os.listdir(d) if ".tmp-" in f], "临时文件要被 replace 掉，不许留残骸")
try:
    s.put_profile("zrh", overrides={})
    check(False, "小写三字码该被拒（居然写成了）")
except ValueError:
    check(True, "非法三字码 put_profile 直接 ValueError，不静默写一个认不出的档")
with open(ap, "w", encoding="utf-8") as f:
    f.write("{这不是 json")
bad = AirportStore(ap)
check(bad.load()["current"] is None and bad.error, "坏文件按空档继续并留下原因（%r）"
      % bad.error)

print("=== 4) 切档：config.json 一个字节都不许多改（真源是 airports.json）")
seed = {
    # 这些值就是"切档后必须原样还在盘上"的那一份：切到 HKG 只把档里的值打到活对象上，
    # 不再回写 config.json（配置档 beta 决定 1）。所以这里的 False/3 是断言的基准，
    # 不是"和 ZRH 档对齐"——对齐那套理由随着镜像一起作废了。
    #
    # 这里不放 `modules`：它已退役，而切档会经 _cfg_with_profile → _cfg_now 走到
    # config.load，那里的退役键迁移会当场写一次盘 —— 与本段"逐字节不许改"的前提冲突。
    # 删键本身由 test_config_merge.py 的 case_retired_modules_* 覆盖；这里要保的是
    # "切档不回写"这条契约，子映射的样本交给同构的 category_selection。
    "auto_delay_enabled": False, "auto_delay_units": 3, "speed_mode": False,
    "skip_unassigned": True, "anti_stuck_threshold": 6, "route_back_minutes": 5,
    "bonus_staff": True, "vehicle_buy": False, "thinking_mode": 2,
    "category_selection": {"cargo": True, "general": False},
    "adb_path": r"E:\somewhere\adb.exe", "public_adb_targets": "",
}


class sandbox(object):
    def __enter__(self):
        self.dir = os.path.join(SANDBOX_ROOT, "case_%d" % os.getpid())
        shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(self.dir)
        os.environ["WOA_DATA_DIR"] = self.dir
        bridge._airports = None
        with open(os.path.join(self.dir, "config.json"), "w", encoding="utf-8") as f:
            json.dump(seed, f, indent=4, ensure_ascii=False)
        store = AirportStore(os.path.join(self.dir, "airports.json"))
        store.put_profile("ZRH", note="苏黎世", overrides={"auto_delay_enabled": False})
        store.put_profile("HKG", note="香港",
                          overrides={"auto_delay_enabled": True, "auto_delay_units": 5})
        store.put_profile("INN", note="济南", overrides={})
        # 白名单外的键：手滑（或 T9 的编辑器写错）把只在启动时读的键放进档里，
        # 切档必须跳过它，而不是把它写进 config.json 等下一次重启再炸。
        store.put_profile("SYD", note="悉尼", overrides={
            "auto_delay_enabled": True, "adb_path": r"X:\bad\adb.exe"})
        store.set_current("ZRH")
        bridge._airports = store
        self.events = []
        self.real_emit = bridge.emit_state
        bridge.emit_state = lambda **kw: self.events.append(kw)
        return self

    def __exit__(self, *a):
        bridge.emit_state = self.real_emit
        bridge._airports = None
        bridge._bot = None
        os.environ["WOA_DATA_DIR"] = ""
        shutil.rmtree(self.dir, ignore_errors=True)
        return False


def mkbot():
    b = WoaBot(log_callback=lambda m: None, config_callback=None, instance_id=1)
    b.running = True
    b.paused = False
    b.sleep = lambda s: None
    return b


with sandbox() as sb:
    bot = mkbot()
    bot.enable_auto_delay = False          # 与 ZRH 档一致（当前就在 ZRH）
    bridge._bot = bot
    cfg_path = os.path.join(sb.dir, "config.json")
    before_raw = open(cfg_path, "rb").read()
    r = bridge._airport_switch("HKG", "ZRH")
    after_raw = open(cfg_path, "rb").read()
    after = json.loads(after_raw.decode("utf-8"))
    check(r.get("error") is None, "切档不该带错误（%r）" % r.get("error"))
    check(sorted(r["applied"]) == ["auto_delay_enabled", "auto_delay_units"],
          "两个覆盖键都要判成 applied（实得 %r）" % (r,))
    check(after_raw == before_raw,
          "切档不再回写 config.json —— 逐字节都要一样（实得变了）")
    check(after["auto_delay_enabled"] is False and after["auto_delay_units"] == 3,
          "盘上仍是全局的 False/3：档里的 True/5 只活在内存与 airports.json（%r / %r）"
          % (after["auto_delay_enabled"], after["auto_delay_units"]))
    check(bot.enable_auto_delay is True,
          "值必须打到活的 bot 对象上 —— 不回写盘不等于不生效")
    check(after["category_selection"] == seed["category_selection"],
          "子映射不许被整份覆盖写冲掉（%r）" % (after["category_selection"],))
    cur = json.load(open(os.path.join(sb.dir, "airports.json"), encoding="utf-8"))
    check(cur["current"] == "HKG", "airports.json 的 current 要跟过去（%r）" % cur["current"])
    check(any(e.get("switched") and e.get("airport") == "HKG" for e in sb.events),
          "必须发一次切档事件给 UI（实得 %r）" % (sb.events,))
    check(r.get("note") == "香港" and r.get("prev_note") == "苏黎世",
          "备注要一起交回，日志才写得出「苏黎世→香港」（实得 %r/%r）"
          % (r.get("prev_note"), r.get("note")))

with sandbox() as sb:
    bot = mkbot()
    bridge._bot = bot
    before = json.load(open(os.path.join(sb.dir, "config.json"), encoding="utf-8"))
    r = bridge._airport_switch("INN", "ZRH")        # 这一档一个覆盖键都没有
    after = json.load(open(os.path.join(sb.dir, "config.json"), encoding="utf-8"))
    check(r.get("applied") == [] and before == after,
          "新机场没配档 → config.json 一个字节都不许多改（实得 %r）"
          % [k for k in before if before[k] != after.get(k)])
    check(json.load(open(os.path.join(sb.dir, "airports.json"), encoding="utf-8")
                    )["current"] == "INN", "没覆盖键也要记下现在在哪个机场")

with sandbox() as sb:
    bot = mkbot()
    bot.enable_auto_delay = False
    bridge._bot = bot
    r = bridge._airport_switch("SYD", "ZRH")
    after = json.load(open(os.path.join(sb.dir, "config.json"), encoding="utf-8"))
    check(r.get("refused") == ["adb_path"],
          "白名单外的键要报成 refused（实得 %r）" % (r.get("refused"),))
    check(r.get("applied") == ["auto_delay_enabled"],
          "白名单内的那个键照旧打上（实得 %r）" % (r.get("applied"),))
    check(after["adb_path"] == seed["adb_path"],
          "adb_path 一个字节都不许被切档写进 config.json（实得 %r）" % after["adb_path"])
    check(after["auto_delay_enabled"] is False,
          "白名单内那个键也不回写盘：它只打到活对象，盘上仍是全局的 False（实得 %r）"
          % after["auto_delay_enabled"])
    check(bot.enable_auto_delay is True, "被拒之外的那一项要真的打到对象上（不打等于档白建）")
    b2 = WoaBot(log_callback=lambda m: None, config_callback=None, instance_id=1)
    lg = []
    b2.log_callback = lambda m: lg.append(m)
    b2.running = True
    b2.paused = False
    b2.sleep = lambda s: None
    b2.textocr = FakeOcr(by_frame={})
    b2.textocr.text = "SYD"
    b2.airport_callback = lambda code, prev: dict(r)
    b2.airport_current = "ZRH"
    b2._next_airport_check = 0.0
    b2._airport_identity_check(object())
    check(any("adb_path" in l and "白名单" in l for l in lg),
          "refused 要在日志里点名，否则那一档为什么没生效没人说得清：%r" % (lg,))

print("=== 5) bot 侧节拍与三条「不做」")
zf, hf, nf = frame("_o0.png"), frame("load_1.png"), frame("_a0.png")
if any(x is None for x in (zf, hf, nf)):
    print("     SKIP：真帧不在 %s" % FRAMES_DIR)
    check(True, "缺帧不算失败")
else:
    logs = []
    calls = []
    b = WoaBot(log_callback=lambda m: logs.append(m), config_callback=None, instance_id=1)
    b.running = True
    b.paused = False
    b.sleep = lambda s: None
    b.adb = FakeAdb(zf)
    b._main_anchor_on = lambda screen=None: True
    b._ensure_view_mode = lambda s: None
    b._ensure_filter_menu_open = lambda s: None
    b.textocr = FakeOcr(by_frame={id(zf): "ZRH", id(hf): "HKG", id(nf): "f"})
    b.airport_callback = lambda code, prev: calls.append((code, prev)) or {}
    b._next_airport_check = 0.0

    def tick(screen):
        # _periodic_15s_check 自己还有一道 8s 闸门，两重节拍都要放行才测得到机场这段
        b.last_periodic_check_time = 0.0
        b._next_airport_check = 0.0
        b._periodic_15s_check(screen=screen)

    tick(zf)
    check(calls == [("ZRH", None)], "主界面上认出来就该报一次（实得 %r）" % (calls,))
    tick(zf)
    check(len(calls) == 1, "同一个机场不许重复切（实得 %r）" % (calls,))
    tick(hf)
    check(calls == [("ZRH", None), ("HKG", "ZRH")], "换帧要带上前一档（实得 %r）" % (calls,))
    tick(nf)
    check(len(calls) == 2, "认不出来绝不切档（实得 %r）" % (calls,))
    check(any("没认出来" in l and "保持 HKG 档" in l for l in logs),
          "认不出来要留一行说清读到什么、保持哪档：%r" % (logs[-2:],))
    b.paused = True
    b.airport_current = None
    tick(zf)
    check(len(calls) == 2, "暂停中不切档（实得 %r）" % (calls,))
    check(not [l for l in logs if "⚠️" in l or "超时" in l],
          "机场这几行不许带 ⚠️/超时 —— 那会喂防卡死计数并真打设备：%r" % logs)
    # 30s 节拍：没到点就连着调也不许多读一次
    b.paused = False
    n0 = len(b.textocr.pads)
    b.last_periodic_check_time = 0.0
    b._periodic_15s_check(screen=zf)          # 到点：读一次
    b.last_periodic_check_time = 0.0
    b._periodic_15s_check(screen=zf)          # 没到 30s：一次都不许多读
    check(len(b.textocr.pads) - n0 == 0, "30s 节拍内两次调用都不该再去读图（多读 %d 次）"
          % (len(b.textocr.pads) - n0))
    # 没桥（callback 为 None）时只更新缓存，一个文件都不碰
    b.airport_callback = None
    tick(hf)
    check(b.airport_current == "HKG", "没桥时缓存照样要跟到 HKG（实得 %r）" % b.airport_current)

    # 没装 OCR/onnxruntime 的机器：这一段必须完全静默，否则每 30s 一行"读到 ''"
    b.textocr = FakeOcr(by_frame={id(zf): "ZRH"}, ok=False)
    b.airport_current = None
    b.paused = False
    n_log = len(logs)
    tick(zf)
    check(len(b.textocr.pads) == 0 and len(logs) == n_log,
          "OCR 不可用时不许读图也不许多写行（读了 %d 次、多写 %d 行）"
          % (len(b.textocr.pads), len(logs) - n_log))
    check(b.airport_current is None, "静默时连去重缓存都不许动")

print("=== 6) 切档事件带的日志行（🛫 那一条由 bot 写）")
logs = []
b = WoaBot(log_callback=lambda m: logs.append(m), config_callback=None, instance_id=1)
b.running = True
b.paused = False
b.sleep = lambda s: None
b.adb = FakeAdb(zf) if zf is not None else None
b.textocr = FakeOcr(by_frame={id(zf): "HKG"})
b.airport_callback = lambda code, prev: {
    "applied": ["auto_delay_enabled", "auto_delay_units"], "needs_restart": ["adb_path"],
    "unknown": [], "errors": {}, "note": "香港", "prev_note": "苏黎世"}
b.airport_current = "ZRH"
b._next_airport_check = 0.0
b._airport_identity_check(zf)
if zf is None:
    # 这三条要真帧：没有帧时 bot 走不到写 🛫 那一步，logs 恒空，
    # 对空列表断言既不是通过也不是失败，只是把"这台机器没有样本"伪装成回归。
    print("     SKIP：真帧不在 %s —— 这三条要真帧才有 🛫 那行" % FRAMES_DIR)
else:
    check(any("已切到 HKG（苏黎世→香港）覆盖 2 键" in l for l in logs),
          "🛫 那一行要照规格写出来：%r" % (logs,))
    check(any("adb_path" in l and "重启脚本后才生效" in l for l in logs),
          "needs_restart 的键要如实说出来，不许假装已生效：%r" % (logs,))
    check(all("⚠️" not in l and "超时" not in l for l in logs),
          "切档日志同样不许带 ⚠️/超时：%r" % (logs,))

shutil.rmtree(SANDBOX_ROOT, ignore_errors=True)
print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

# -*- coding: utf-8 -*-
"""ONNX 文字识别：缺模型要能装死，有模型要读对（不碰设备）。

模型不进仓库（15MB，单独下到 E:\\Better_WOA\\models\\ppocrv4_onnx）。所以这个用例分两段：
  · 没有模型时 —— 必须 available()=False、read() 安静返回 ('',0)、不许抛，
    这一条保证"没装 OCR 的机器"照样跑（模板阶梯还在）；
  · 有模型时 —— 用仓库里的数字胶囊夹具（真机截的 49/68，只有数字、无账号信息）断言读对，
    并量一次耗时（红线：单次 <120ms，远小于模板阶梯一个区的 1.0~2.7s）。

跑法：python bridge/test_textocr.py（非零退出码 = 用例失败）
"""
import os
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
from core import paths  # noqa: E402
from core.textocr import TextOcr, DEFAULT_MODEL_DIR  # noqa: E402

# 影子失败裁片必须落在测试自己的目录。不重定向的话用例里的黑帧会混进真机样本：
# 10-17 04:27/04:29 那两张全黑帧就是这么来的，它们把「新增失败裁片」从 5 张污染成 7 张。
# 带 pid 开新目录，好让「这次到底写了几张」是个准数。
import shutil as _shutil  # noqa: E402
FAILDIR = os.path.join(paths.tmp_dir(), "ocr_fail_test", "%d" % os.getpid())
_shutil.rmtree(FAILDIR, ignore_errors=True)
os.environ["WOA_OCR_FAIL_DIR"] = FAILDIR

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


PILL = os.path.join(HERE, "fixtures", "digits_pill_4968.png")

print("=== 1) 缺模型/缺库：必须安静地不可用")
gone = TextOcr(model_dir=paths.workspace_path("models", "__does_not_exist__"))
check(gone.available() is False, "目录不存在时 available() 必须 False")
check("模型目录" in (gone.missing() or ""), "missing() 要说清缺什么：%r" % gone.missing())
check(gone.read(cv2.imread(PILL)) == ("", 0.0), "read() 要返回空串而不是抛")
check(gone.why() is None or isinstance(gone.why(), str), "why() 不许崩")

bogus = TextOcr(model_dir=os.path.dirname(DEFAULT_MODEL_DIR.rstrip("\\/")) or ".")
check(bogus.available() is False, "指到没有模型的目录也不许当可用（%r）" % bogus.missing())

print("=== 2) 喂进去的东西再烂也不许抛")
t = TextOcr()
for bad in (None, np.zeros((0, 0, 3), np.uint8), np.zeros((2, 2, 3), np.uint8),
            np.zeros((38, 96), np.uint8)):
    try:
        txt, conf = t.read(bad)
        ok = isinstance(txt, str) and isinstance(conf, float)
    except Exception as e:
        ok = False
        txt = "%s" % e
    check(ok, "read(%r) 必须返回 (str,float)，实得 %r" % (getattr(bad, 'shape', None), txt))

print("=== 3) 有模型时：真机数字胶囊要读对")
if not t.available():
    print("     SKIP：模型不在 %s（%s）——装好模型再跑这一段"
          % (DEFAULT_MODEL_DIR, t.missing()))
    check(True, "缺模型不算失败")
else:
    pill = cv2.imread(PILL)
    check(pill is not None and pill.shape[:2] == (38, 96), "夹具读不到或尺寸变了")
    txt, conf = t.read(pill)
    check(txt == "49/68", "应读成 '49/68'，实得 %r（conf %.3f）" % (txt, conf))
    check(conf > 0.5, "置信度应 >0.5（实得 %.3f）" % conf)
    # 放大倍率不该把数字读成别的（模板阶梯最怕这种抖）
    for up in (1, 2, 4, 6):
        t2 = TextOcr(upscale=up)
        s, _c = t2.read(pill)
        check(s == "49/68", "upscale=%d 也应读对（实得 %r）" % (up, s))
    t0 = time.perf_counter()
    for _ in range(5):
        t.read(pill)
    ms = (time.perf_counter() - t0) / 5 * 1000
    check(ms < 120.0, "单次识别 %.1fms（红线 120ms；模板阶梯一个区就要 1000~2700ms）" % ms)
    # 三字码：把夹具当成"任意一行白字"也要能读（拿数字胶囊裁一半当负例，不许读出数字）
    half = cv2.imread(PILL)[:, :20]
    s2, _c2 = t.read(half)
    check("49/68" not in s2, "只给左半边不该读成完整数字（实得 %r）" % s2)

print("=== 3b) 宽暗边会吃掉斜杠：裁边必须把它找回来")
if not t.available():
    print("     SKIP：没有模型")
    check(True, "跳过不算失败")
else:
    pill = cv2.imread(PILL)
    # 真机存下来的失败裁片就是这个形状：92px 宽的框里字只占 28px。缩到 28px 高再贴进
    # 150px 宽的黑底，就能在没有模型以外的依赖下复现"数字对、斜杠丢"。
    small = cv2.resize(pill, (70, 28), interpolation=cv2.INTER_AREA)
    canvas = np.full((42, 150, 3), 30, np.uint8)
    canvas[7:35, 60:130] = small
    raw, raw_conf = t.read(canvas, do_trim=False)
    cut, cut_conf = t.read(canvas, do_trim=True)
    print("     不裁=%r(%.2f)  裁完=%r(%.2f)" % (raw, raw_conf, cut, cut_conf))
    check(cut == "49/68", "裁边后必须读回 '49/68'（实得 %r）" % cut)
    check("/" not in raw, "这条用例的前提是不裁会丢斜杠（实得 %r）—— 若哪天不裁也对了，"
                          "就该换一种方式复现失败态" % raw)
    check(cut_conf > raw_conf, "裁边后置信度要更高（%.2f → %.2f）" % (raw_conf, cut_conf))
    # 默认路径必须开裁边（否则真机那 30/30 张失败裁片还是读不出）
    d_txt, _d = t.read(canvas)
    check(d_txt == "49/68", "read() 默认就要带裁边（实得 %r）" % (d_txt,))
    # 裁边不许把已经紧的图裁坏
    check(t.read(pill)[0] == "49/68", "本来就紧的夹具裁完仍要读对")
    flat = np.full((40, 120, 3), 20, np.uint8)
    check(t.read(flat)[0] == "", "全暗图裁边不该凭空造出字（不许抛）")

print("=== 3c) 邻居胶囊的数字混进裁片：必须只取中心那一组")
if not t.available():
    check(True, "SKIP：没有模型")
else:
    pill = cv2.imread(PILL)
    for side, dx in (("右", 165), ("左", 6)):
        c = np.full((42, 200, 3), 30, np.uint8)
        c[4:38, 52:148] = cv2.resize(pill, (96, 34), interpolation=cv2.INTER_AREA)
        cv2.putText(c, "432" if side == "右" else "1/9", (dx, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (230, 230, 230), 2)
        raw, _rc = t.read(c, do_trim=False)
        cut, cc = t.read(c)
        print("     %s边邻居：不裁=%r 裁完=%r" % (side, raw, cut))
        check(cut == "49/68", "%s边有邻居时也要只读中心那组（实得 %r）" % (side, cut))
    # 判据本身：中心优先，不是"最宽优先"（先用最宽时这条会挑中邻居）
    wide = np.full((42, 200, 3), 30, np.uint8)
    wide[4:38, 52:148] = cv2.resize(pill, (96, 34), interpolation=cv2.INTER_AREA)
    cv2.putText(wide, "8888888", (150, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (240, 240, 240), 3)
    check(t.read(wide)[0] == "49/68", "邻居更粗更大也不许选它（实得 %r）" % (t.read(wide)[0],))

print("=== 4) 接进引擎的双跑：只许记账、不许改判定；模型不在要完全静默")
from main_adb import WoaBot  # noqa: E402


class StubOcr(object):
    """模板阶梯的答案由 yields 给；ONNX 的答案由 onnx_text 给。"""

    def __init__(self, yields, onnx_text):
        self.yields = yields
        self.onnx_text = onnx_text
        self.calls = 0

    def recognize_number(self, region, mode='global', screen_image=None):
        self.calls += 1
        return self.yields

    def parse_staff_count(self, text):
        if not text or "/" not in text:
            return None
        a, b = text.split("/")[:2]
        try:
            return (int(a), int(b), int(b) - int(a))
        except ValueError:
            return None

    def parse_cost(self, text):
        try:
            return int(text)
        except (TypeError, ValueError):
            return None


class StubTextOcr(object):
    def __init__(self, text, ok=True):
        self.text = text
        self.ok = ok
        self.reads = 0

    def available(self):
        return self.ok

    def read(self, crop):
        self.reads += 1
        return self.text, 0.9

    def read_text(self, frame, roi, pad=6, do_trim=True):
        # decider 默认 on 后 check_global_staff 会先走 read_text：
        # 与 read() 同源计数，断言「不可用时不许读」的口径保持不变。
        self.reads += 1
        return self.text, 0.9


def mkbot(yields, onnx_text, logs, ok=True):
    b = WoaBot(log_callback=lambda m: logs.append(m), config_callback=None, instance_id=1)
    b.running = True
    b.paused = False
    b.sleep = lambda s: None
    b.adb = None
    b.ocr = StubOcr(yields, onnx_text)
    b.textocr = StubTextOcr(onnx_text, ok)
    # 本节钉的是「双跑对账」的影子语义（记账、不改判定）；decider 默认已是 on
    # （高置信直过，由 test_staff_shortcut 覆盖），这里显式回 shadow 才能走到对账路径。
    b.staff_decider_mode = 'shadow'
    return b


FRAME = np.zeros((900, 1600, 3), np.uint8)

logs = []
b = mkbot(None, "49/68", logs)                 # 模板读不出，ONNX 读得出
v = b.check_global_staff(screen_image=FRAME)
line = [l for l in logs if "OCR双跑" in l]
check(v is None, "双跑不许改判定：模板没读出就还是 None（实得 %r）" % (v,))
check(len(line) == 1 and "模板没读出" in line[0] and "onnx 读出 19" in line[0]
      and "'49/68'" in line[0],
      "要写下「模板没读出、onnx 读出」这一行：%r" % (line,))
check(b._shadow["onnx_only"] == 1 and b._shadow["n"] == 1,
      "计数落账（%r）" % (b._shadow,))

logs = []
b = mkbot("40/68", "40/68", logs)              # 两边一致
v2 = b.check_global_staff(screen_image=FRAME)
check(v2 == 28 and b._shadow["agree"] == 1 and not [l for l in logs if "OCR双跑" in l],
      "一致时不该刷屏（值 %r 计数 %r 行 %r）" % (v2, b._shadow["agree"],
                                          [l for l in logs if "OCR双跑" in l]))

logs = []
b = mkbot("40/68", "49/68", logs)              # 两边不一致
v3 = b.check_global_staff(screen_image=FRAME)
line = [l for l in logs if "不一致" in l]
check(v3 == 28 and len(line) == 1 and "模板=28" in line[0] and "onnx=19" in line[0],
      "不一致要立刻点名，但判定仍跟模板：%r" % (line,))
# 不一致更要存证：事后拿同一个 ROI 重截已经不是这一帧了
# 自上下文裁片落地后每次存证附带一张 _ctx.png，计数只看精确裁片
written = [f for f in (os.listdir(FAILDIR) if os.path.isdir(FAILDIR) else [])
           if not f.endswith("_ctx.png")]
check(len(written) == 1 and "_staff_" in written[0],
      "不一致那一次必须往 WOA_OCR_FAIL_DIR 存一张（实得 %r）" % (written,))

logs = []
b = mkbot(None, "", logs)                      # 模型不可用 → 完全静默
b.textocr.ok = False
v4 = b.check_global_staff(screen_image=FRAME)
check(v4 is None and not [l for l in logs if "OCR双跑" in l] and b._shadow["n"] == 0,
      "ONNX 不可用时一行都不许多写，也不许多读：%r" % (b.textocr.reads,))
check(b.textocr.reads == 0, "不可用时连 read() 都不该被调到（实得 %d 次）" % b.textocr.reads)

logs = []
b = mkbot(None, "", logs)                      # 非图像帧不许崩（老测试传 object()）
b.check_global_staff(screen_image=object())
check(b._shadow["n"] == 0, "拿到非图像帧时不该记账（实得 %r）" % (b._shadow["n"],))

logs = []
b = mkbot(None, "40/68", logs)                 # 每 20 次一条汇总
for _ in range(20):
    b.check_global_staff(screen_image=FRAME)
summ = [l for l in logs if "20 次" in l]
check(len(summ) == 1 and "onnx读不出 0" in summ[0] and "只有onnx 20" in summ[0],
      "汇总行要能算失败率：%r" % (summ,))

logs = []
b = mkbot(None, "", logs)                      # 两边都读不出 → 单独一类，不许混进失败率
for _ in range(3):
    b.check_global_staff(screen_image=FRAME)
bl = [l for l in logs if "两边都读不出" in l]
check(len(bl) == 3 and b._shadow["both_none"] == 3,
      "两边都读不出要单独计数并写行（%d 行，计数 %r）" % (len(bl), b._shadow["both_none"]))
check(b._shadow["tmpl_only"] == 0 and b._shadow["onnx_none"] == 3,
      "这一类算 onnx 读不出、但不算只有模板：%r" % (b._shadow,))

print("=== 5) 光标压在 ROI 上时 rec 会前缀一个符号，影子解析要能剥掉")
# 真机人工核对 24 例里就有 1 例：飞机光标压在读取区上，rec 交回 '¥41/71'。
# 这里直接喂字符串给解析器 —— 合成图复现不出那个 '¥'（试过了，rec 交回干净的
# '49/68'），拿字符串测才真正走到剥前缀那段代码。
logs5 = []
b5 = mkbot("49/68", "¥41/71", logs5)
check(b5._parse_staff_val("¥41/71") == 30, "剥掉 '¥' 后应解析出 71-41=30（实得 %r）"
      % (b5._parse_staff_val("¥41/71"),))
check(b5._parse_staff_val("49/68") == 19, "干净串照旧 19（实得 %r）" % (b5._parse_staff_val("49/68"),))
check(b5._parse_staff_val("¥#49/68") == 19, "多个前缀也要剥（实得 %r）" % (b5._parse_staff_val("¥#49/68"),))
check(b5._parse_staff_val("¥") is None and b5._parse_staff_val("") is None,
      "全是杂点时照旧返回 None，不许蒙一个数")

print("\n=== 6) 分母后面挂杂点：能判的判、含糊的交回 None，不许造出假不一致")
# 真机 19 条不一致离线重放：4 条其实一致、5 条本就含糊，只有 10 条是真的（全是同一件事）。
# 前 9 条根因同一个：rec 把邻居胶囊/飞机光标一起吞进来，而 ocr.parse_staff_count 把
# '/' 后面的整串数字都当分母 → '40/71 4' 变成 40 与 714 → 674。模板同一帧读的是 31，
# 一次本来一致的读取就这么被记成了不一致。
logs6 = []
b6 = mkbot("40/71", "40/71 4", logs6)
check(b6._parse_staff_val("40/71 4") == 31, "'40/71 4' 应只取 71 作分母 → 31（实得 %r）"
      % (b6._parse_staff_val("40/71 4"),))
v6 = b6.check_global_staff(screen_image=FRAME)
check(v6 == 31 and b6._shadow["agree"] == 1 and b6._shadow["diff"] == 0,
      "这一帧两边都是 31，必须记成一致（计数 %r）" % (dict(b6._shadow),))
check(not [l for l in logs6 if "不一致" in l], "不该再刷不一致：%r" % logs6)

for t, want in [("68/714", None), ("45/7121", None), ("41/71838", None),
                ("35/71320", None), ("39/71A2", 32), ("-‘61/71", 10),
                ("44371", None), ("71/40", None), ("49/68", 19)]:
    got = b6._parse_staff_val(t)
    check(got == want, "%r 应解析成 %r（实得 %r）" % (t, want, got))

# 反证：旧解析器（引擎那份 simple_ocr.parse_staff_count，会把非数字非斜杠全剥掉、
# 于是把尾巴杂点并进分母）在这批串上必须给出一个像样的假数字，否则这个对照没区分度。
from simple_ocr import SimpleOCR as _RealOcr  # noqa: E402


def old_parse(text):
    r = _RealOcr.parse_staff_count(None, text)
    return r[2] if r else None


olds = [(t, old_parse(t), b6._parse_staff_val(t)) for t in
        ("40/71 4", "68/714", "45/7121", "41/71838", "35/71320")]
check(all(o is not None and o != n for _, o, n in olds),
      "旧路径在这 5 条上都得给出一个像样的假数字，否则这个反证没区分度：%r" % (olds,))
check([n for _, _, n in olds] == [31, None, None, None, None],
      "新路径只该把'分母后是分隔符'的那一条判回来，含糊的一律 None：%r" % (olds,))
print("     旧→新对照：%s" % "  ".join("%r %r→%r" % (t, o, n) for t, o, n in olds))

# 文件名只许 ASCII：rec 交回汉字时 isalnum() 也算 True，写出去就是捞不回来的乱码名
logs7 = []
b7 = mkbot("40/71", "40/71", logs7)
b7._save_ocr_fail_crop("地勤", FRAME[100:142, 200:292], "蹇僟", 0.55, 31)
names = sorted(os.listdir(FAILDIR))
check(all(all(ord(c) < 128 for c in f) for f in names),
      "存下来的文件名必须纯 ASCII（实得 %r）" % (names,))
check(any("staff_empty_m31" in f for f in names),
      "全是汉字的文本要落成 empty 而不是乱码：%r" % (names,))

print("\n=== 7) 不一致的裁片不许被 1/2 节流隔条丢掉")
# 10-17 05:57:38 模板=664 / onnx=24 那条就是这么丢的：不一致和「onnx 没读出」共用一个
# n%2 计数器，于是最该留证的那一类反而有一半没图。
# 计数一律排除 _ctx.png 伴生文件，只数精确裁片。
def exact_crops():
    return [f for f in os.listdir(FAILDIR) if not f.endswith("_ctx.png")]

before = len(exact_crops())
logs8 = []
b8 = mkbot("40/71", "49/68", logs8)          # 每一次都判成不一致
for _ in range(3):
    b8.check_global_staff(screen_image=FRAME)
after = len(exact_crops())
check(b8._shadow["diff"] == 3 and after - before == 3,
      "三次不一致要存三张（计数 %d 新增 %d）" % (b8._shadow["diff"], after - before))

before2 = after
logs9 = []
b9 = mkbot("40/71", "", logs9)               # 每一次都是「onnx 没读出」→ 仍按 1/2 节流
for _ in range(4):
    b9.check_global_staff(screen_image=FRAME)
check(b9._shadow["tmpl_only"] == 4 and len(exact_crops()) - before2 == 2,
      "onnx 没读出仍按每 2 次存一张（计数 %d 新增 %d）"
      % (b9._shadow["tmpl_only"], len(exact_crops()) - before2))

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

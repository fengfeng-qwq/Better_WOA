"""用真实通宵日志回放摘要器。

三件事必须**独立**核对，不信摘要器自己的报表：
 1) 关键行一条都不许丢 —— 直接对原文做 KEY 匹配，数量和摘要器写出的逐字行数要比得上；
 2) 摘要里每个计数必须等于原文里直接 grep 出来的数目；
 3) 总行数从 13k 降到几百，且"循环在干活"这件事仍然看得境（摘要行里有次数）。

日志不存在时（换机器/清理过）跳过而不是假通过。
"""
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from log_digest import Digest, KEY, COUNTERS  # noqa: E402

RUN_LOG = os.path.join(os.path.dirname(HERE), "..", "tmp", "overnight", "engine_run.log")
TS = re.compile(r"^\S+ \S+ ")

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def main():
    if not os.path.isfile(RUN_LOG):
        print("跳过：没有 %s（这份回放测试依赖通宵实测的原始日志）" % RUN_LOG)
        return 0
    raw = [TS.sub("", l.rstrip("\n")) for l in
           io.open(RUN_LOG, encoding="utf-8", errors="replace") if l.strip()]
    print("原始行数 %d" % len(raw))

    # 用假时钟，一分钟走一格，让窗口真的滚动（否则 8 小时的数据全挤在同一个 now 上，
    # 摘要行一条都不会产生 —— 那就是个假测试）
    clk = [0.0]
    step = 8 * 3600.0 / len(raw)
    d = Digest(window_sec=300, clock=lambda: clk[0])
    out = []
    for body in raw:
        clk[0] += step
        out += d.feed(body)
    out += d.flush()

    is_digest = lambda l: l.startswith("[摘要 ")
    n_digest = len([l for l in out if is_digest(l)])
    n_key = len([l for l in out if not is_digest(l)])
    print("摘要行 %d  逐字保留 %d  合计 %d  （压缩 %.1fx）"
          % (n_digest, n_key, len(out), len(raw) / max(1, len(out))))

    check(len(out) < 1200, "总行数降到 1200 以内（实得 %d）" % len(out))
    check(n_digest >= 80, "8 小时至少 80 条摘要（实得 %d）" % n_digest)

    # ── 1) 关键行不许丢 ────────────────────────────
    want_key = [l for l in raw if KEY.search(l)]
    kept_key = [l for l in out if not is_digest(l)]
    check(len(kept_key) == len(want_key),
          "逐字保留 %d 行 == 原文 KEY 命中 %d 行" % (len(kept_key), len(want_key)))
    check(kept_key == want_key, "保留下来的关键行与原文逐条一致（顺序也一致）")
    # 具体盯几条：配置回显和塔台里程碑丢了就等于把验收证据丢了
    for pat, name in [(r">>> \[配置\]", "配置回显"),
                      (r"下一次续延排在|全部激活完成", "塔台里程碑"),
                      (r"已跨 0 点|\[统计\]", "统计行")]:
        a = len([l for l in raw if re.search(pat, l)])
        b = len([l for l in kept_key if re.search(pat, l)])
        check(a == b, "%s：原文 %d 条全部保留（实得 %d）" % (name, a, b))

    # ── 2) 计数与原文独立对账 ──────────────────────
    # 摘要行里的计数加起来，必须等于直接 grep 原文的数目
    totals = {}
    for l in out:
        if not is_digest(l):
            continue
        for m in re.finditer(r"(\S+?)=(\d+)", l):
            k, v = m.group(1), int(m.group(2))
            if not k.endswith("均值") and ".." not in m.group(2):
                totals[k] = totals.get(k, 0) + v
    for name, rx in COUNTERS:
        want = sum(1 for l in raw if rx.search(l))
        got = totals.get(name, 0)
        check(want == got, "计数器『%s』：原文 %d == 摘要累计 %d" % (name, want, got))

    # ── 3) 均值字段确实算出来了 ────────────────────
    durs = [int(m.group(1)) for l in raw if (m := re.search(r"耗时[:：](\d+)ms", l))]
    if durs:
        check(any("滑块均值=" in l for l in out if is_digest(l)),
              "摘要里带滑块耗时均值（原文 %d 个样本）" % len(durs))
    avail = [int(m.group(1)) for l in raw if (m := re.search(r"可用[:：](\d+)", l))]
    if avail:
        check(any("地勤可用=" in l for l in out if is_digest(l)),
              "摘要里带地勤可用区间（原文 %d 个样本）" % len(avail))

    print("摘要行样例:")
    for l in [x for x in out if is_digest(x)][:3]:
        print("  " + l[:150])

    check_sink_wiring()

    print("\n%s" % ("全部通过" if not fails
                    else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
    return 1 if fails else 0


class _Real:
    """假装是 stdout：协议流这一路必须**一行不少**，摘要只许影响文件。"""

    def __init__(self):
        self.buf = []

    def write(self, s):
        self.buf.append(s)
        return len(s)

    def flush(self):
        pass


def check_sink_wiring():
    """上面是纯算法回放，这一段证的是**接线**：ProtocolSink 真的走摘要，
    而且 stdout 那一路一个字都不少（界面上的日志不能被降噪吃掉）。"""
    print("=== 4) ProtocolSink 接线 ===")
    import json
    import tempfile

    from protocol_sink import ProtocolSink

    lines = [">>> [配置] 塔台自动续延: 已关闭",
             "识别结果: pending_stand.png (分数: 0.93)",
             "   -> 分配机位 @ (490,770)",
             "⚠️ 离场任务扫描超时"] * 20

    def run(env_extra):
        fd, path = tempfile.mkstemp(suffix=".log", dir=HERE)
        os.close(fd)
        os.unlink(path)                      # sink 是 append，先清掉临时文件
        saved = dict(os.environ)
        os.environ.update(env_extra, WOA_LOG_FILE=path, WOA_LOG_WINDOW_SEC="0")
        try:
            real = _Real()
            sink = ProtocolSink(real)
            for l in lines:
                sink.write(l + "\n")
            sink.close()
            disk = [TS.sub("", x.rstrip("\n")) for x in io.open(path, encoding="utf-8")]
        finally:
            os.environ.clear()
            os.environ.update(saved)
            try:
                os.unlink(path)              # 漏过 114 个：dir=HERE 就在仓库里
            except OSError:
                pass
        stdout_lines = []
        # sink 是"整批 join 成一次 write"，不是一帧一次，所以要按行切再逐行解析
        for chunk in "".join(real.buf).split("\n"):
            if not chunk.strip():
                continue
            try:
                m = json.loads(chunk)
            except json.JSONDecodeError:
                continue
            if m.get("method") == "log":
                stdout_lines.append(m["params"]["text"])
        return disk, stdout_lines

    disk, out_lines = run({})
    n_d = len([l for l in disk if l.startswith("[摘要 ")])
    n_k = len([l for l in disk if not l.startswith("[摘要 ")])
    check(n_d > 0, "文件里有摘要行（实得 %d 条）" % n_d)
    check(n_k < len(lines), "文件被折短了：逐字 %d < 输入 %d" % (n_k, len(lines)))
    check(len([l for l in disk if ">>> [配置]" in l]) == 20,
          "关键行 20 条全部逐字进文件")
    check(len(out_lines) == len(lines),
          "stdout 一条不少：%d == 输入 %d（界面日志不受降噪影响）"
          % (len(out_lines), len(lines)))

    raw_disk, _ = run({"WOA_LOG_RAW": "1"})
    check(len(raw_disk) == len(lines),
          "WOA_LOG_RAW=1 时整份原样落盘：%d == %d" % (len(raw_disk), len(lines)))
    check(not [l for l in raw_disk if l.startswith("[摘要 ")],
          "WOA_LOG_RAW=1 时不产生摘要行")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())

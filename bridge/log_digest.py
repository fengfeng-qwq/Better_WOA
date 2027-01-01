"""日志摘要器：只在**写盘 tee 这一层**减，stdout 和 UI 那一行都不动。

动机：通宵实测一轮 13,163 行里只有约 960 行是关键事件，剩下的
`识别结果:` / `-> [动作] 拟人滑块` / `>>> [任务]` / `📊 [状态监测]` 都是流水。
但这些流水是"循环确实在干活"的唯一证据 —— 直接丢掉就等于把"卡死"和"在跑但
没产出"这两种情况长得一模一样。所以不是丢弃，是**换成计数**：
每 5 分钟一条摘要，把各类流水的次数和均值写出来。

放在 tee 而不是引擎里，是因为引擎零改动是这条路线的前提；`_tee()` 只有文件
那一路走得到，stdout/通知流完全不受影响，界面上看到的还是原始日志。

分类依据是从真实通宵日志里数出来的，不是猜的：
    识别结果 1953 / 动作明细 2527 / 任务头 2171 / 状态监测 1363
    地勤明细 1696 / 调度 783 / 跳过本架 232 / 离场超时 324
    验证失败 102 / 人力不足 284 / 分配机位 34
"""
import os
import re
import time

#: 摘要窗口（秒）。可以用 WOA_LOG_WINDOW_SEC 覆盖，短窗口在测试里才有办法验证滚窗。
WINDOW_SEC = 300


def window_from_env():
    v = os.environ.get("WOA_LOG_WINDOW_SEC")
    try:
        return float(v) if v else WINDOW_SEC
    except ValueError:
        return WINDOW_SEC

#: 逐字保留的行 —— 里程碑与状态改变。这些出现次数少、信息量大，不能折。
KEY = re.compile(
    r">>> \[配置\]"                    # 配置真的灌进引擎的回显
    r"|>>> \[模式\]"                   # 触控/截图方案及其回退
    r"|引擎预热|\[底层\] ADB|OCR 模块已加载|画面正常|连接设备"
    r"|⏸️|\u25b6 \[|已自动暂停|恢复运行"
    r"|\u2705 全部激活完成|下一次续延排在|本次延长|重新初始化失败"
    r"|自动重启|重启游戏|已跨 0 点|\[统计\]"
    r"|❌|Traceback|\u5f02\u5e38\u9000\u51fa"           # 错误一律留
    r"|\[金币\]"                       # 自动领金币：低频里程碑（进店/校准/成败），整段折掉就查不到现场
    r"|^\u2550|^\u2551"                            # 启动横幅
)

#: 计数器：名字 → 匹配式。命中即计数，不再逐字写盘。
COUNTERS = [
    ("任务轮", re.compile(r"^>>> \[任务\]")),
    ("OCR帧", re.compile(r"^识别结果:")),
    ("滑块", re.compile(r"-> \[动作\] 拟人滑块")),
    ("状态", re.compile(r"\[状态监测\]")),
    ("调度", re.compile(r"\[调度\]")),
    ("分配", re.compile(r"分配机位 @")),
    ("地勤足", re.compile(r"-> ✅ 地勤")),
    ("跳过", re.compile(r"跳过本架|跳过本次")),
    ("离场超时", re.compile(r"离场任务扫描超时")),
    ("验证失败", re.compile(r"验证失败")),
]

_DUR = re.compile(r"耗时[:：]\s*(\d+)\s*ms")
_AVAIL = re.compile(r"可用[:：]\s*(\d+)")
_TOWER = re.compile(r"估算剩余\s*(\d+)\s*分钟")


class Digest:
    """有状态的摘要器。`feed` 每行一次，返回**这次要写盘的若干行**。

    不持锁：唯一的调用点是写线程（`_pump` → `_tee`），本来就是单线程顺序。
    """

    def __init__(self, window_sec=None, clock=time.time):
        self.window = float(window_from_env() if window_sec is None else window_sec)
        self._clock = clock
        self._win_start = self._clock()
        self._counts = {name: 0 for name, _ in COUNTERS}
        self._durs = []          # 滑块耗时样本，用来算均值
        self._avail = []         # 地勤可用人数样本
        self._tower = []         # 塔台续延后的剩余分钟
        self._first_ts = None    # 本窗口第一行的时刻，摘要里标区间用

    # ---------- 主入口 ----------
    def feed(self, body):
        out = []
        ts = self._clock()
        if self._first_ts is None:
            self._first_ts = ts
        self._sample(body)
        if KEY.search(body):
            out.append(body)
        if ts - self._win_start >= self.window:
            out.append(self._summary_line(ts))
            self._reset(ts)
        return out

    def flush(self):
        """收尾：把最后一个不满一整窗的计数吐出来，否则最后几分钟的数据就没了。"""
        if any(self._counts.values()) or self._durs or self._avail:
            return [self._summary_line(self._clock())]
        return []

    # ---------- 内部 ----------
    def _sample(self, body):
        for name, rx in COUNTERS:
            if rx.search(body):
                self._counts[name] += 1
        m = _DUR.search(body)
        if m:
            self._durs.append(int(m.group(1)))
        m = _AVAIL.search(body)
        if m:
            self._avail.append(int(m.group(1)))
        m = _TOWER.search(body)
        if m:
            self._tower.append(int(m.group(1)))

    def _reset(self, ts):
        self._win_start = ts
        self._first_ts = None
        self._counts = {name: 0 for name, _ in COUNTERS}
        self._durs = []
        self._avail = []
        self._tower = []

    def _summary_line(self, ts):
        span = "%s–%s" % (time.strftime("%H:%M", time.localtime(self._first_ts or ts)),
                          time.strftime("%H:%M", time.localtime(ts)))
        parts = ["%s=%d" % (n, self._counts[n]) for n, _ in COUNTERS if self._counts[n]]
        if self._durs:
            parts.append("滑块均值=%dms" % (sum(self._durs) // len(self._durs)))
        if self._avail:
            parts.append("地勤可用=%d..%d" % (min(self._avail), max(self._avail)))
        if self._tower:
            parts.append("塔台续延后剩余=%s分钟" % ",".join(str(v) for v in self._tower))
        # 前缀固定是 "[摘要 "：回看时 `grep '^\S+ \S+ \[摘要 '` 就能只看摘要，
        # 测试也靠这个前缀分辨摘要行和逐字行，不用再猜格式。
        return "[摘要 %s] %s" % (span, " ".join(parts) if parts else "无流水行")

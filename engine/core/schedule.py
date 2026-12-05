# -*- coding: utf-8 -*-
"""机场轮转计划（纯逻辑，不碰设备、不读全局时钟）。

口径（用户已定）：**每段"运行 N 分钟"**，不是绝对时刻表。所以这里没有"每天 08:00
去 HKG"这种东西，只有"在 ZRH 待够 45 分钟，然后去下一个"。

三条容易写错的语义，逐条钉在 test_rotation_plan.py 里：

1. **暂停/停止不推进计时。** 用挂钟算的话，用户按 20 分钟暂停，回来就被要求立刻
   切档。所以暂停期间把 `_next_switch_at` 整段往后挪，等于这段时间不存在。
2. **到点只触发一次。** 主循环每圈都会问一次 `due()`，如果它每次都答"该切了"，
   切档就会连着点好几遍菜单。触发之后要等这一段的计时重新武装起来才会再答一次。
3. **失败也推进一格。** 切不过去（点不到、OCR 没确认上）时不许原地重试到把整晚
   耗光 —— 重新按当前段的时长计时，下一轮到点再试一次。
4. **不知道在哪个机场就什么都不做。** `current` 为 None（引擎刚起来还没认过徽章，
   或这台机器没装 OCR）时既不计时也不触发：这一段计的是"在某机场待了多久"。

`current` 由调用方（引擎）传进来，它来自 T7 的徽章识别，不是这里自己记的。所以
用户手动换机场、或者切档之后没切成，这里都会从 `current` 上自适应过来。
"""
import re

_CODE = re.compile(r"^[A-Z]{3}$")

#: 一段最短多久。真机一轮架次就要几分钟，给 1 分钟只会让切档把主循环占满。
MIN_MINUTES = 5
#: 一段最长多久。再长就该用"不轮转"，而不是把轮转当摆设。
MAX_MINUTES = 24 * 60


def _valid_code(x):
    return isinstance(x, str) and bool(_CODE.match(x))


def parse_segments(raw):
    """把配置里的轮转表洗成 [{"airport","minutes"}]。

    这张表是用户在界面上填的，也是手改 config.json 会碰到的东西，所以什么都可能
    进来：小写码、字符串分钟、缺字段、负数、整张表是 dict。洗掉不合法的条目，
    而不是抛异常 —— 一条写坏的段落不该把整个引擎的启动带走。
    """
    out = []
    if not isinstance(raw, (list, tuple)):
        return out
    for item in raw:
        if not isinstance(item, dict):
            continue
        code = item.get("airport")
        code = code.strip().upper() if isinstance(code, str) else code
        if not _valid_code(code):
            continue
        try:
            minutes = int(item.get("minutes"))
        except (TypeError, ValueError):
            continue
        if minutes < MIN_MINUTES:
            continue
        out.append({"airport": code, "minutes": min(minutes, MAX_MINUTES)})
    return out


class RotationPlan(object):
    """按"每段运行 N 分钟"轮转一串机场。

    用法（引擎主循环里，每圈一次）::

        target = plan.due(time.time(), paused=bot.paused, current=bot.airport_current)
        if target:
            ok = bot._switch_airport(target)
            plan.finish(time.time(), ok)

    `now` 一律由调用方传：可测、而且不许在这里读 time.time() 让测试没法推进时钟。
    """

    def __init__(self, segments=None, enabled=False):
        self.enabled = bool(enabled)
        self.segments = parse_segments(segments)
        self._i = 0
        self._armed_for = None      # 当前计时是为哪个三字码武装的
        self._next_switch_at = None
        self._paused_from = None
        self._fired = False
        # 下面两个只为日志服务：「上一段实际跑了多少分钟」是核对轮转有没有按口径
        # 走的唯一证据，而它没法从 _next_switch_at 反推（那个值会被暂停整段平移）。
        self._seg_start = None
        self._paused_total = 0.0    # 本段内被暂停抹掉的秒数

    # ── 构造 ──
    @classmethod
    def from_config(cls, cfg):
        cfg = cfg or {}
        return cls(cfg.get("airport_rotation"), bool(cfg.get("airport_rotation_enabled")))

    def reset(self):
        """清掉计时，段表与开关状态原样保留 —— 用户排好的表不是进度。

        脚本每次启动都调它：停机期间挂钟照走，不重置的话一按启动就"上一段早到期"，
        第一圈就把机场切走。"""
        self._i = 0
        self._armed_for = None
        self._next_switch_at = None
        self._paused_from = None
        self._fired = False
        self._seg_start = None
        self._paused_total = 0.0

    def __repr__(self):
        return "RotationPlan(enabled=%s, segments=%r, i=%d)" % (
            self.enabled, [(s["airport"], s["minutes"]) for s in self.segments], self._i)

    # ── 查询 ──
    @property
    def active(self):
        return bool(self.enabled and len(self.segments) >= 2)

    def minutes_for(self, code):
        for i, s in enumerate(self.segments):
            if s["airport"] == code:
                return s["minutes"], i
        return None, None

    def index_of(self, code):
        return self.minutes_for(code)[1]

    def next_target(self, code=None):
        """`code` 之后的那一段（回绕到表头）。不在表上就给表头。"""
        if not self.segments:
            return None
        i = self.index_of(code if code is not None else
                          self.segments[self._i]["airport"])
        j = 0 if i is None else (i + 1) % len(self.segments)
        return self.segments[j]["airport"]

    def due(self, now, paused, current):
        """到点该切去哪个机场；不该切就返回 None。可以每圈都问。"""
        if not self.active:
            return None
        if current is None:
            # 还不知道在哪个机场 —— 不计时、不触发。这一段计的是"在某机场待了多久"，
            # 不知道在哪就没法起算；猜一个起点更糟：会在第一次认出机场的那一拍立刻
            # 满足到点条件（引擎刚启动、或这台机器根本没装 OCR 时就是这个情形）。
            # 实测不挡这一层：`now < self._next_switch_at` 拿 float 比 None，
            # TypeError 直接把主循环打死；这条洞是接进引擎前发现的，见 §9 用例。
            return None
        # 暂停期间的时间整段抹掉：挂钟走多少不算多少
        if paused:
            if self._paused_from is None:
                self._paused_from = now
            return None
        if self._paused_from is not None:
            gap = now - self._paused_from
            if self._next_switch_at is not None:
                self._next_switch_at += gap
            self._paused_total += gap
            self._paused_from = None

        i = self.index_of(current)
        if current != self._armed_for:
            # 换档了（切成功、用户手动换、或第一次知道在哪个机场）—— 按新段重新计时。
            # 这一瞬不触发切换，否则"刚切进来就被要求切走"。
            self._armed_for = current
            self._i = 0 if i is None else i
            span = (self.segments[i if i is not None else 0]["minutes"])
            self._next_switch_at = now + span * 60
            self._seg_start = now
            self._paused_total = 0.0
            self._fired = False
            return None
        if self._fired or now < self._next_switch_at:
            return None
        self._fired = True
        return self.next_target(current)

    def elapsed_min(self, now):
        """当前这一段到 `now` 为止实际跑了多少分钟（暂停的时长不计）。没起算过返回 None。

        要在 `finish()` 之前取 —— 那一调用就把起点换成现在了。

        在途的暂停也要扣：`_paused_total` 只在恢复的那一次 `due()` 里结算，所以暂停
        正挂着的时候直接拿挂钟减起点会跟着时间一起涨 —— 问一句"这段跑了多久"就报一个
        越来越大的数，那才是日志最容易被读错的地方。
        """
        if self._seg_start is None:
            return None
        paused = self._paused_total
        if self._paused_from is not None:
            paused += now - self._paused_from
        return max(0.0, (now - self._seg_start - paused)) / 60.0

    def summary(self, now, current=None, paused=False, running=True):
        """给界面看的只读快照（轮转页左边那一栏）。

        刻意**只读**：这里一个字段都不改，`due()` 的计时状态原样保留。
        界面上那句"下一次几点切"是从 `_next_switch_at` 直接算的，所以暂停中一律给
        None —— 暂停时那个时刻会一直往后跑，写死一个钟点就是骗人。
        脚本没跑起来时同理：引擎根本不会去问 `due()`，这段时间**不该流逝**，
        所以钟点、剩余、已跑全部给 None，并用 `frozen="stopped"` 告诉界面原因。
        """
        enabled = bool(self.enabled)
        segs = [{"airport": s["airport"], "minutes": s["minutes"]} for s in self.segments]
        idx = self.index_of(current)
        nxt = self.next_target(current) if segs else None
        left = None
        at = None
        counting = bool(running) and not paused
        if counting and self._next_switch_at is not None:
            at = self._next_switch_at
            left = max(0.0, self._next_switch_at - now)
        return {
            "enabled": enabled,
            "active": bool(self.active),
            "segments": segs,
            "current": current,
            "index": idx,                 # 0 基；None = 不在表上
            "next_target": nxt,
            "next_at": at,
            "seconds_left": left,
            "paused": bool(paused),
            "running": bool(running),
            # None = 正常计时；"paused" = 暂停中；"stopped" = 脚本没启动
            "frozen": None if counting else ("paused" if paused else "stopped"),
            "elapsed_min": self.elapsed_min(now) if running else None,
            "fired": bool(self._fired),   # 已经到点、正在切
        }

    def finish(self, now, ok, target=None):
        """告诉计划这一次切换的结果。成没成都重新按段时长计时 —— 失败不许原地重试。

        成功时按**目标段**的时长计时；失败时按**当前段**的时长计时，也就是"跳过本段，
        下一轮再试"。不管哪种，`due()` 一旦发现 `current` 变了都会再校正一次，
        所以这里给的只是个兜底窗口，不会和真实换档打架。
        """
        if not self.active:
            return
        self._fired = False
        m = self.minutes_for(target if ok else self._armed_for)[0]
        self._next_switch_at = now + (m or MIN_MINUTES) * 60
        self._seg_start = now
        self._paused_total = 0.0

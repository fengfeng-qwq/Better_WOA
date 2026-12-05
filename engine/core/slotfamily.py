# -*- coding: utf-8 -*-
"""同槽位"分数族"归一：让"新按钮上线要不要重定阈值"这个问题不再需要回答。

参照 BetterGI 的 `TemplateMatchNormalizer`（GPL-3，只读语义、按我们自己的栈重写）：
它构造时吃一组模板的 best/worst，`Update()` 累积，`Confidence()` 吐校准后的置信度。

我们的病：底部动作区那六个黄底按钮同色同形，只有 CJK 文字不同，所以任何一个模板
打在别的按钮上都有 0.89~0.95。绝对阈值 0.96 是拿 176 张裁片的曲线定的 —— 每加一个
新按钮，那条"假点地板"就可能往上挪，于是每次都得重算一遍。

族内判据换掉的是这一层：**同一个槽位上，谁的分最高就是谁**。真「落地许可」自己的
模板是 0.9986，第二名 0.9551；反过来，别的按钮上的落地模板最多 0.9491，而那一帧
真正的赢家在 0.9586。所以赢家身份本身就把假点分掉了，不依赖那个会漂移的绝对刻度。

置信度定义（可解释优先）：

    conf = (s[target] - 族内第二好的分) / max(eps, 1 - 族内第二好的分)

就是"在离满分还剩的那段距离里，target 比第二名多占了多大比例"。target 是赢家且甩开
第二名 → 趋近 1；target 不是赢家 → 分子为负 → 夹到 0。

**冷启动**：`observe` 之前没有校准数据，`calibrated()` 返回 None，`decide()` 退回绝对
阈值兜底，并把用的是哪套判据写进返回值 —— 规格 §5 的"风险"那条就是要这句显式化。
"""
EPS = 1e-6


class SlotFamily(object):
    def __init__(self, name, templates, min_margin=0.02, min_obs=8):
        """name: 日志里认这条族的名字；templates: {逻辑名: 模板 Mat}。

        min_margin: 赢家要比第二名至少高出多少才算"这帧就是它"（176 张裁片上正样本
        最小余量 0.0435、负样本最深 -0.0095，取 0.02 落在两簇中间）。
        min_obs: 至少观察多少次才敢用族判据，没到就用绝对阈值兜底。
        """
        self.name = name
        self.templates = {k: v for k, v in templates.items() if v is not None}
        self.min_margin = float(min_margin)
        self.min_obs = int(min_obs)
        self.stats = {}          # 逻辑名 -> [best, worst, 看到多少次]
        self.observations = 0
        self._margins = []       # 胜出者的余量分布，只为报告用

    def rank(self, scores):
        """返回 (胜出者, 归一置信度)；分数为空返回 (None, 0.0)。

        置信度是按"整族第二名"归一的，不认 target 是谁 —— 所以这里先给赢家，
        具体某个逻辑名可不可信由 decide()/confidence() 再算。
        """
        items = sorted(((v, k) for k, v in scores.items() if v is not None), reverse=True)
        if not items:
            return None, 0.0
        top = items[0][0]
        second = items[1][0] if len(items) > 1 else 0.0
        return items[0][1], self._norm(top, second)

    @staticmethod
    def _norm(top, second):
        den = max(EPS, 1.0 - second)
        return min(1.0, max(0.0, (top - second) / den))

    def confidence(self, scores, target):
        """target 相对整族第二名的归一置信度（0~1）。target 不是赢家就是 0。"""
        if target not in scores or scores.get(target) is None:
            return 0.0
        others = [v for k, v in scores.items() if k != target and v is not None]
        second = max(others) if others else 0.0
        return self._norm(scores[target], second)

    def margin(self, scores, target):
        """target 减去族内第二名（有符号，负数就是它输给了别的按钮）。"""
        if target not in scores:
            return -1.0
        others = [v for k, v in scores.items() if k != target and v is not None]
        return scores[target] - (max(others) if others else 0.0)

    def observe(self, scores, winner):
        """累积族内每个成员的 best/worst；只有赢家被确认时才记一笔。"""
        if not scores:
            return
        self.observations += 1
        for k, v in scores.items():
            if v is None:
                continue
            rec = self.stats.get(k)
            if rec is None:
                self.stats[k] = [v, v, 1]
            else:
                rec[0] = max(rec[0], v)
                rec[1] = min(rec[1], v)
                rec[2] += 1
        if winner in scores and scores[winner] is not None:
            others = [v for k, v in scores.items() if k != winner and v is not None]
            self._margins.append(scores[winner] - (max(others) if others else 0.0))

    def calibrated(self, name=None):
        """校准是否够用（能不能用族判据）。给名字就只看这个成员。"""
        if self.observations < self.min_obs:
            return False
        if name is None:
            return len(self.stats) >= max(2, len(self.templates))
        rec = self.stats.get(name)
        return rec is not None and rec[2] >= self.min_obs

    def band(self, name):
        """该成员观察到的 [worst, best]；没数据返回 None。"""
        rec = self.stats.get(name)
        return None if rec is None else (rec[1], rec[0])

    def decide(self, scores, target, floor):
        """这一帧该不该点 target。返回 (accept, 说明串)。

        `floor` 是绝对阈值兜底（就是现在的 LANDING_PERMITTED_CONF）。冷启动期没有
        校准数据时必须走它 —— 族判据的前提是每个成员都被观察到过。
        """
        if target not in scores or scores.get(target) is None:
            return False, "%s 没有分数" % target
        winner, _ = self.rank(scores)
        m = self.margin(scores, target)
        if not self.calibrated(target):
            ok = scores[target] >= floor
            return ok, ("兜底阈值|obs=%d/%d|%s=%.4f>=%.2f→%s"
                        % (self.observations, self.min_obs, target, scores[target],
                           floor, "点" if ok else "不点"))
        ok = winner == target and m >= self.min_margin and scores[target] >= floor
        return ok, ("族判据|conf=%.3f|余量%+.4f|赢家=%s|本帧%s%.4f"
                    % (self.confidence(scores, target), m, winner, target, scores[target]))

    def report(self):
        """一行人类可读的族状态，给日志和验收用。"""
        if not self.stats:
            return "%s：还没观察到任何分数" % self.name
        parts = []
        for k in sorted(self.stats, key=lambda x: -self.stats[x][0]):
            b, w, n = self.stats[k]
            parts.append("%s 最高%.4f/最低%.4f/%d次" % (k, b, w, n))
        mg = "（未见胜出样本）" if not self._margins else ""
        if self._margins:
            srt = sorted(self._margins)
            mg = "（胜出余量 p50 %.4f 最小 %.4f）" % (srt[len(srt) // 2], srt[0])
        return "%s：观察到 %d 帧%s｜%s" % (self.name, self.observations, mg, " ".join(parts))

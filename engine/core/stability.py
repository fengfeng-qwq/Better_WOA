# -*- coding: utf-8 -*-
"""画面稳定性判定：连续几帧几乎不变，才认为这一帧"可读"。

借鉴 BetterGI 的 TemplateMatchStabilityDetector（GPL-3，只读语义、按我们自己的栈重写）：
降采样到 320x180（Area 插值）→ 与上一帧算归一化相关 → 相似度 ≥ 阈值**连续 need 次
比较**才算稳定（need=2 就是"第 3 帧才放行"）；上一帧只在"计数归零"或"达标"时替换，
计数中途不替换，否则两帧稍微漂一点就会被当成连续稳定。

为什么需要它：我们的截图有 0.4~1.4s 的长尾，而 `_verify_and_redirect` 现在只靠
"两次尝试 + sleep(0.08)" 硬重试 —— 游戏正在播动画/翻页时，那两帧都是半成品，
匹配分数落在中间地带，症状是"点了个没渲染完的按钮"和"进场超时"。
"""
import cv2
import numpy as np

SIZE = (320, 180)


def thumbnail(frame, size=SIZE):
    """降采样成 float32 小图 —— 比对用的"指纹"，比原帧小两个数量级。"""
    if frame is None:
        return None
    g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
    return cv2.resize(g, size, interpolation=cv2.INTER_AREA).astype(np.float32)


def similarity(a, b):
    """两张缩略图的归一化相关；任一张没有 → None（不许拿 0 冒充"很不像"）。"""
    if a is None or b is None:
        return None
    da = a - a.mean()
    db = b - b.mean()
    den = float(np.sqrt((da * da).sum() * (db * db).sum()))
    return 1.0 if den <= 1e-6 else float((da * db).sum() / den)


class FrameStability(object):
    def __init__(self, sim_threshold=0.98, need=2, size=SIZE):
        self.sim_threshold = float(sim_threshold)
        self.need = max(1, int(need))
        self.size = (int(size[0]), int(size[1]))
        self._prev = None
        self._count = 0
        self.last_similarity = None
        self.calls = 0

    def reset(self):
        self._prev = None
        self._count = 0
        self.last_similarity = None

    def _small(self, frame):
        return thumbnail(frame, self.size)

    def is_stable(self, frame):
        """True = 画面已经稳了，可以拿这一帧去匹配。

        阈值传 0 就是"不等待"：这是回滚开关，调用方不必自己写分支。
        """
        if frame is None:
            self.reset()
            return False
        if self.sim_threshold <= 0:
            return True
        self.calls += 1
        small = self._small(frame)
        if self._prev is None:
            self._prev = small
            self._count = 0
            return False
        sim = similarity(small, self._prev)
        self.last_similarity = sim
        if sim >= self.sim_threshold:
            self._count += 1
            if self._count >= self.need:
                self._prev = small          # 达标：换基准
                self._count = 0
                return True
            return False                    # 计数中途不换基准
        self._prev = small                  # 断了：重置并换基准
        self._count = 0
        return False

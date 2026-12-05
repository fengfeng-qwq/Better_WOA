# -*- coding: utf-8 -*-
"""三帧投票找出「坏掉的那一帧」。

参照 BetterGI 的 `Core/Recognition/OpenCv/ImageDifferenceDetector.cs` 里的
`FindMostDifferentImage()`（GPL-3，只读它的思路，按我们自己的栈重写）：每帧把票
投给「与自己差异最大」的那一帧，得票最多的那帧就是离群帧 —— 因为正常帧之间彼此
相似，只有坏帧会让所有正常帧都觉得"它最不一样"。它用 4 帧（要 3 票），我们用
**3 帧**：奇数、更便宜，2 票即判离群。

为什么只算「差异像素数」而不算相关系数：撕裂帧的特征是**局部**对不上（半屏新半屏旧），
全局相似度可能仍然很高，而块状差异像素数会直接把那块区域数出来。

`outlier_index` 判据之外没有副作用：判不出就返回 None，调用方照常用手上那帧。
"""
import cv2
import numpy as np


def _small(frame, size):
    """降采样成比较用的小灰度图；通道顺序在这里就被抹掉了。"""
    g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
    return cv2.resize(g, size, interpolation=cv2.INTER_AREA)


def usable(frames):
    """能不能投：至少 3 帧、一帧不缺、原始形状一致。

    截图方案会在 nemu_ipc / adb / uiautomator2 之间自降级，三者分辨率可能不同。
    降采样到同一尺寸后虽然"能比"，但那是缩放在比不是画面在比 —— 宁可拒投。
    缺帧也不许"筛掉再投"：返回的下标要和调用方给的那几帧对得上，否则日志里的
    「丢弃 k/3」指错帧。
    """
    if len(frames) < 3 or any(f is None or not getattr(f, 'size', 0) for f in frames):
        return False
    return len({f.shape[:2] for f in frames}) == 1


def diff_matrix(frames, size=(320, 180), thresh=12):
    """两两差异像素数（按 size 降采样后比）。不可投返回 None。"""
    if not usable(frames):
        return None
    sm = [_small(f, size) for f in frames]
    n = len(sm)
    dm = [[0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            d = int(np.count_nonzero(cv2.absdiff(sm[i], sm[j]) > thresh))
            dm[i][j] = dm[j][i] = d
    return dm


def outlier_index(frames, size=(320, 180), thresh=12, dm=None):
    """返回被多数派判为离群的那帧索引；无共识返回 None。

    `dm` 可以传 `diff_matrix` 已算好的矩阵，避免重复降采样。
    """
    if dm is None:
        dm = diff_matrix(frames, size=size, thresh=thresh)
    if dm is None:
        return None
    n = len(dm)
    votes = [0] * n
    for i in range(n):
        rivals = [(dm[i][j], j) for j in range(n) if j != i]
        mx = max(r[0] for r in rivals)
        if mx == 0:
            continue          # 完全相同的帧之间无从比较
        # 并列时不投票：三帧各差一样多时没有"谁坏"的共识
        tied = [j for d, j in rivals if d == mx]
        if len(tied) > 1:
            continue
        votes[tied[0]] += 1
    need = n // 2 + 1
    top = max(votes)
    if top < need or votes.count(top) != 1:
        return None
    return votes.index(top)

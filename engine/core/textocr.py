# -*- coding: utf-8 -*-
"""PP-OCRv4 识别（ONNX，CPU）——只认"已知 ROI 里的一行字"。

为什么要有它：自写的数字模板阶梯一旦读不出来就要跑满六个回退区 × 每区 ~1.0~2.7s
（真机 2026-10-17 01:38 那次连共识帧上六区全跑完都没读出），而这一套 rec 单行识别
实测 **17~25ms**，同一批真帧上和模板的结论逐帧对得上（`49/68`→可用 19、`40/68`→28、
`45/68`→23，与日志「可用地勤: 28 -> 19」「19 -> 23」完全一致）。

模型**不进仓库**（15MB，且要单独下载）：默认读仓库旁边的 `models/ppocrv4_onnx`
（约定见 `core/paths.py`），可用环境变量 `WOA_OCR_MODEL_DIR` / `WOA_MODEL_DIR` 改。缺 onnxruntime 或缺模型文件时 `available()` 返回
False，调用方必须退回模板阶梯 —— 这一条是整套东西能安全上线的前提：没有模型也照常跑。

预处理口径照 PaddleOCR 的 rec：等比缩到高 48、右侧补零到 320、`(x/255-0.5)/0.5`、RGB、
NCHW；输出已经是 softmax，CTC 贪心去重复去 blank。字典第 0 位是 blank，末位补空格。
"""
import os
import re
import threading

import cv2
import numpy as np

from core import paths

DEFAULT_MODEL_DIR = paths.models_dir()
REC_FILE = "ch_PP-OCRv4_rec.onnx"
KEYS_FILE = "ch_PP-OCR_keys_v1.txt"

#: 三字码判据。机场代码就是 3 个大写字母，多一个字符少一个字符都算没读出来 ——
#: 宁可返回 None 让调用方重试，也不要拿 "ZRH1" 或 "ZFIF" 去匹配档案。
CODE_RE = re.compile(r"^[A-Z]{3}$")


def context_crop(frame, region, pad=40):
    """把 ROI 往外扩一圈，留给人工看完整胶囊；越界就夹到画面内。

    失败裁片本身只有主 ROI + 6px，某些界面状态下胶囊底部会被切掉；人标时
    需要的是同一个 ROI 周围的上下文，而不是再猜被切掉的笔画。
    """
    if frame is None or not getattr(frame, "shape", None) or len(frame.shape) < 2:
        return None
    h, w = frame.shape[:2]
    x, y, rw, rh = [int(v) for v in region]
    x0 = max(0, x - int(pad))
    y0 = max(0, y - int(pad))
    x1 = min(w, x + rw + int(pad))
    y1 = min(h, y + rh + int(pad))
    if x1 <= x0 or y1 <= y0:
        return None
    out = frame[y0:y1, x0:x1]
    return out if getattr(out, "size", 0) else None


class TextOcr(object):
    def __init__(self, model_dir=None, threads=2, upscale=3, rec_h=48, max_w=320,
                 trim_edges=True):
        self.model_dir = model_dir or DEFAULT_MODEL_DIR
        self.threads = int(threads)
        self.upscale = int(upscale)
        self.rec_h = int(rec_h)
        self.max_w = int(max_w)
        self.trim_edges = bool(trim_edges)
        self._sess = None
        self._keys = None
        self._why_unavailable = None       # 只说一次，别把日志刷满
        # 可重入：read() 持锁时会调 available()，换成 Lock 就是自己锁死自己。
        # 加载会话和 run() 都要它 —— 塔台线程和机场识别线程各读各的，
        # 而 ort 的会话虽然能并发 run，我们这份"第一次用到才加载"不是原子的。
        self._lock = threading.RLock()

    # ── 可用性 ──
    def missing(self):
        """缺什么就说什么；返回 None 表示齐了。"""
        if not os.path.isdir(self.model_dir):
            return "模型目录不存在 %s" % self.model_dir
        for f in (REC_FILE, KEYS_FILE):
            if not os.path.exists(os.path.join(self.model_dir, f)):
                return "缺文件 %s" % f
        try:
            import onnxruntime  # noqa: F401
        except Exception:
            return "没装 onnxruntime"
        return None

    def available(self):
        """能不能用（第一次调用才会真去加载会话，加载一次用到底）。"""
        if self._sess is not None:
            return True
        with self._lock:
            if self._sess is not None:          # 等锁期间别人已经加载好了
                return True
            why = self.missing()
            if why:
                if self._why_unavailable is None:
                    self._why_unavailable = why
                return False
            try:
                import onnxruntime as ort
                so = ort.SessionOptions()
                so.intra_op_num_threads = self.threads
                so.inter_op_num_threads = 1
                self._sess = ort.InferenceSession(os.path.join(self.model_dir, REC_FILE), so,
                                                  providers=["CPUExecutionProvider"])
                self._keys = self._load_keys()
            except Exception as e:
                self._why_unavailable = "加载失败 %s: %s" % (type(e).__name__, e)
                self._sess = None
                return False
            return True

    def why(self):
        return self._why_unavailable

    def _load_keys(self):
        with open(os.path.join(self.model_dir, KEYS_FILE), encoding="utf-8") as f:
            return ["blank"] + [l.rstrip("\r\n") for l in f] + [" "]

    # ── 识别 ──
    def trim(self, img, thr=140, margin=2, bridge=9):
        """裁到"这一行字"的外接框（+2px），并且只取最宽的那一组。

        两件事都必须做，真机各有账：
        1) 不裁暗边 —— 92px 框里字只占 28px，等比缩到高 48 之后斜杠不到 1px 宽，
           交回 '4171'。存下来的 30 张失败裁片裁完 30/30 带回斜杠（0.82~0.89 → 1.00）。
        2) 只裁不行 —— 顶栏两颗胶囊挨着，裁片会同时框住 '35/71' 和邻居的 '432'，
           解析器就吐出 71397 这种鬼值（真机 6 次不一致里 4 次是这个）。所以先把
           亮像素按水平方向"架桥"连通（数字之间空隙 <bridge px 算同一行）分成几组，
           取离裁片中心最近的那一组 —— ROI 是围着目标画的，中心那组才是我们要的。

        只对"深底白字"有意义（我们的目标全是这种）；亮底图会整帧保留，等于不裁。
        """
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        mask = (g > thr).astype(np.uint8)
        if not bool(mask.any()):
            return img
        h, w = img.shape[:2]
        if bridge > 1:
            linked = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_RECT,
                                                                (bridge, 1)))
        else:
            linked = mask
        n, lab, stats, cent = cv2.connectedComponentsWithStats(linked, 8)
        # 取"离裁片中心最近"的那一组，不是最宽的：ROI 本来就是围着目标画的，中心那组
        # 才是我们要的。踩过一次 —— 先用最宽当判据，合成图里邻居那组字更粗就被挑中了。
        best, bestd = 0, 1e18
        for i in range(1, n):
            if stats[i][4] < 8:                 # 太碎的亮块（噪点/光标残影）不当候选
                continue
            d = abs(float(cent[i][0]) - w / 2.0)
            if d < bestd:
                best, bestd = i, d
        if best:
            keep = (lab == best).astype(np.uint8)
            sub = mask & keep
        else:
            sub = mask
        ys, xs = np.nonzero(sub)
        if not len(xs):
            return img
        x0 = max(0, int(xs.min()) - margin)
        x1 = min(w, int(xs.max()) + 1 + margin)
        y0 = max(0, int(ys.min()) - margin)
        y1 = min(h, int(ys.max()) + 1 + margin)
        if x1 - x0 < 4 or y1 - y0 < 4:
            return img
        return img[y0:y1, x0:x1]

    def _prep(self, img):
        c = img
        if c.ndim == 2:                       # 灰度 ROI 也接：先补成三通道再走同一条路
            c = cv2.cvtColor(c, cv2.COLOR_GRAY2BGR)
        if self.upscale > 1:
            c = cv2.resize(c, None, fx=self.upscale, fy=self.upscale,
                           interpolation=cv2.INTER_LINEAR)
        h, w = c.shape[:2]
        if not h or not w:
            return None
        nw = max(16, min(self.max_w, int(round(w * float(self.rec_h) / h))))
        r = cv2.resize(c, (nw, self.rec_h), interpolation=cv2.INTER_LINEAR)
        out = np.zeros((self.rec_h, self.max_w, 3), np.float32)
        out[:, :nw] = (cv2.cvtColor(r, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0 - 0.5) / 0.5
        return out.transpose(2, 0, 1)[None]

    def read(self, img, do_trim=None):
        """返回 (文本, 置信度)。没图/没加载/空 ROI 一律 ('', 0.0)，不抛异常。"""
        if img is None or not getattr(img, "shape", None) or img.shape[0] < 4 or img.shape[1] < 4:
            return "", 0.0
        if not self.available():
            return "", 0.0
        if self.trim_edges if do_trim is None else do_trim:
            img = self.trim(img)
            if img.shape[0] < 4 or img.shape[1] < 4:
                return "", 0.0
        x = self._prep(img)
        if x is None:
            return "", 0.0
        name = self._sess.get_inputs()[0].name
        with self._lock:
            logits = self._sess.run(None, {name: x})[0]
        idx = logits.argmax(axis=2)[0]
        chars, prev = [], -1
        probs = []
        for t, i in enumerate(idx):
            i = int(i)
            if i != 0 and i != prev:
                if i < len(self._keys):
                    chars.append(self._keys[i])
                probs.append(float(logits[0][t][i]))
            prev = i
        return "".join(chars), (sum(probs) / len(probs) if probs else 0.0)

    # ── 帧 + ROI 一把梭（T6）──
    @staticmethod
    def crop(frame, roi, pad=6):
        """roi=(x,y,w,h)，往外扩 pad px 后夹到画面内。取不到东西返回 None。

        夹边而不是断言越界：徽章贴着画面左上角，pad 一扩就出界，出界的那部分
        本来就没有像素，裁掉即可。
        """
        if frame is None or not getattr(frame, "shape", None) or frame.ndim < 2:
            return None
        x, y, w, h = roi
        if w <= 0 or h <= 0:
            return None
        fh, fw = frame.shape[:2]
        x0 = max(0, int(x) - pad)
        y0 = max(0, int(y) - pad)
        x1 = min(fw, int(x) + int(w) + pad)
        y1 = min(fh, int(y) + int(h) + pad)
        if x1 - x0 < 4 or y1 - y0 < 4:
            return None
        return frame[y0:y1, x0:x1]

    def read_text(self, frame, roi, pad=6, do_trim=True):
        """整帧 + ROI → (文本, 置信度)。模型不在、ROI 出界、裁片太小都返回 ('', 0.0)。

        这一层存在的理由：调用方不该各自 `frame[y-p:y+h+p, x-p:x+w+p]` 抄一遍负数下标
        —— 负数下标在 Python 里是从尾巴上数，抄错一次就是"读到了另一块画面"。
        """
        crop = self.crop(frame, roi, pad)
        if crop is None:
            return "", 0.0
        return self.read(crop, do_trim=do_trim)

    def read_code(self, frame, roi, pad=6):
        """读三字码：只认正好 3 个大写字母，其余一律 None（不猜、不修）。

        置信度不参与判据 —— 真机上 conf 1.00 读错过 '432'（见 [[woa-ocr-fallback-ladder-cost]]），
        能挡住误认的是形状，不是分数。
        """
        text, _conf = self.read_text(frame, roi, pad=pad)
        s = (text or "").strip()
        return s if CODE_RE.match(s) else None

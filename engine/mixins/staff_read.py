# -*- coding: utf-8 -*-
"""WoaBot 的 staff_read（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

from core import paths
from core.framevote import diff_matrix as _fdiff
from core.framevote import outlier_index as _foutlier
from core.framevote import usable as _fusabler
from core.stability import thumbnail as _thumb
from core.staff_decider import CONF_THRESHOLD
from core.staff_decider import choose_staff
from core.staff_decider import parse_staff_val
from core.textocr import context_crop
import cv2
import hashlib
import os
import time


class BotStaffReadMixin:
    def _frame_vote(self, frame):
        """三帧投票：手上这一帧是不是"坏的那张"。只在读不出来的时候才走。

        代价是两次截图 —— nemu_ipc 空闲 113ms、游戏负载下实测能到 1s，所以给
        `FRAME_VOTE_BUDGET` 硬上限；取不满 3 帧就如实写「帧未投成」而不是假装投过。
        同一帧只投一次：一圈里 `check_global_staff` 和 `_read_task_cost` 共用同一帧，
        两个都读不出时不该再截两轮（缓存键用的是降采样指纹，不是对象身份 —— 免得
        把一张 4MB 的原帧吊在内存里）。

        返回 (该用哪一帧, 写进日志的一句话)。
        """
        if frame is None or getattr(self, 'adb', None) is None \
                or not hasattr(frame, 'shape') or len(frame.shape) < 2:
            return frame, "无帧可比"
        try:
            key = hashlib.md5(_thumb(frame).tobytes()).hexdigest()[:12]
        except Exception:
            return frame, "帧不可比（降采样失败）"
        cache = getattr(self, '_vote_cache', None)
        if cache is not None and cache[0] == key:
            return cache[1], cache[2]
        frames = [frame]
        t0 = time.time()
        while len(frames) < 3:
            if time.time() - t0 >= self.FRAME_VOTE_BUDGET:
                break
            got = self.adb.get_screenshot()
            if got is None:
                break
            frames.append(got)
            # 一帧下去就已经超预算，就别再截第二次：真机上 nemu_ipc 空闲 113ms，
            # 和游戏抢 CPU 时能到 1s 以上，封顶的意思是"最多多截一帧"。
            if len(frames) < 3 and time.time() - t0 >= self.FRAME_VOTE_BUDGET:
                break
        took = time.time() - t0
        self._vote_runs = getattr(self, '_vote_runs', 0) + 1
        good = frame
        if not _fusabler(frames):
            note = "帧未投成 %d/3 取帧%.2fs" % (len(frames), took)
        else:
            dm = _fdiff(frames, size=self.FRAME_VOTE_SIZE)
            idx = _foutlier(frames, size=self.FRAME_VOTE_SIZE, dm=dm)
            worst = sorted(max(r) for r in dm)          # 每帧与"最不像自己"的那帧差多少
            if idx is None:
                note = "无离群共识 差异%d~%d 取帧%.2fs" % (worst[0], worst[-1], took)
            elif idx == 0:
                self._vote_outliers = getattr(self, '_vote_outliers', 0) + 1
                good = frames[1]
                note = "帧离群被丢弃 0/3 余两帧差%d 取帧%.2fs" % (dm[1][2], took)
            else:
                note = "离群的是补来的第 %d 帧，本帧可用 差异%d~%d 取帧%.2fs" % (
                    idx, worst[0], worst[-1], took)
        self._vote_cache = (key, good, note)
        return good, note

    def _staff_ladder(self, screen_image):
        deadline = time.time() + 0.9
        # 新旧两版的顶栏地勤胶囊位置不同（WoA 3.9.0 右移）：主区在前、旧区兜底。
        # 只在真帧（有 .shape）上才进入旧区：单测用 object() 当屏幕，_staff_regions 的
        # 双区会让「6 个回退区」的既有计数契约翻倍。
        has_frame = bool(getattr(screen_image, 'shape', None))
        bases = [self.REGION_GLOBAL_STAFF]
        if has_frame:
            legacy = getattr(self, 'REGION_GLOBAL_STAFF_LEGACY', None)
            if legacy is not None and legacy not in bases:
                bases.append(legacy)
        for base in bases:
            for region in self._iter_region_fallbacks(base, pad_x=18, pad_y=10):
                text = self.ocr.recognize_number(region, mode='global', screen_image=screen_image)
                if text:
                    result = self.ocr.parse_staff_count(text)
                    if result:
                        used, total, avail = result
                        if total > self.STAFF_TOTAL_SANITY:
                            # parse_staff_count 把 '/' 后面的所有数字并成一个数，所以数字模板多吞
                            # 一位（邻居胶囊/滚动中的半个字）就交回 '68/714' → 可用 646。这个数是
                            # 直接进判定的：10-17 00:58:43 可用地勤 6 -> 646 -> 6（1s 后回头）。
                            # 71 与 714 之间没有结构可分，只能按合理性拦一道，拦下就换下一区。
                            # 用 🔬 不用 ⚠️ —— log() 把任何含 ⚠️ 的行计入防卡死的连续告警数，
                            # 这一条只是读数体检，不该有资格触发紧急领奖恢复。
                            self.log("🔬 [地勤读数可疑] %r → 用%d/总%d，本来会被当成可用 %d 用掉"
                                     "（上限 %d），换下一区"
                                     % (text, used, total, avail, self.STAFF_TOTAL_SANITY))
                        else:
                            self._staff_last_region = base
                            return avail
                if time.time() >= deadline:
                    return None
        return None

    def _parse_staff_val(self, text):
        """影子专用解析器，判式在 core.staff_decider.parse_staff_val。"""
        return parse_staff_val(text, getattr(self, "STAFF_TOTAL_SANITY", 700))

    def _ocr_shadow(self, what, frame, region, tmpl_val, parse):
        """双跑对账（规格 §6）：同一块 ROI 让 ONNX 也读一遍，**只写日志不改判定**。

        ONNX 只拿主区 +6px —— 它没有模板阶梯那六个回退区的便宜可占，这样比才公平。
        模型或 onnxruntime 不在的时候这里完全静默，引擎照旧跑模板阶梯。
        """
        if frame is None or not getattr(frame, "shape", None) or len(frame.shape) < 2:
            return
        if self.textocr.available() is False:
            return
        x, y, w, h = region
        pad = 6
        crop = frame[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad]
        if crop is None or crop.size == 0:
            return
        t0 = time.time()
        text, conf = self.textocr.read(crop)
        ms = (time.time() - t0) * 1000
        val = parse(text)
        s = self._shadow
        s["n"] += 1
        s["ms"] += ms
        if val is None:
            s["onnx_none"] += 1
        if tmpl_val is not None and val is not None:
            if tmpl_val == val:
                s["agree"] += 1
            else:
                s["diff"] += 1
                self.log("⚠️ [OCR双跑] %s 模板=%r onnx=%r(文本%r conf%.2f) 不一致"
                         % (what, tmpl_val, val, text, conf))
                # 不一致的更要存图：规格 §6 要求"人工核对 ≥20 例后判定哪边对"，
                # 不存下当时那一块就只能各凭一张嘴说对方错了。
                self._save_ocr_fail_crop(what, crop, text, conf, tmpl_val, force=True,
                                         frame=frame, region=region)
        elif tmpl_val is None and val is not None:
            s["onnx_only"] += 1
            self.log("🔬 [OCR双跑] %s 模板没读出，onnx 读出 %r（文本%r conf%.2f）"
                     % (what, val, text, conf))
        elif tmpl_val is not None:
            s["tmpl_only"] += 1
            # 这一条是 <10% 失败率的分母来源，不写出来就只剩一个数、查不到是哪一帧
            self.log("🔬 [OCR双跑] %s onnx 没读出（模板=%r 文本%r conf%.2f）"
                     % (what, tmpl_val, text, conf))
            self._save_ocr_fail_crop(what, crop, text, conf, tmpl_val,
                                     frame=frame, region=region)
        else:
            # 两边都读不出。04:02:56 那次花费就是这种：共识帧上六区全落空、onnx 也交回
            # 空串 —— 那不是识别力问题，是**这个固定框此刻没有数字**（卡片滚走/布局不同）。
            # 不单独计数的话，这一类会被读成"模型和模板一样差"，而它真正指向的是 ROI 位置。
            s["both_none"] += 1
            self.log("🔬 [OCR双跑] %s 两边都读不出（onnx 文本%r conf%.2f）"
                     % (what, text, conf))
            self._save_ocr_fail_crop(what, crop, text, conf, tmpl_val,
                                     frame=frame, region=region)
        if s["n"] % 20 == 0:
            n = s["n"]
            self.log("📊 [OCR双跑] %d 次：一致 %d 不一致 %d 只有模板 %d 只有onnx %d "
                     "onnx读不出 %d（失败率 %.1f%%，目标<10%%）两边都读不出 %d｜均耗时 %.0fms"
                     % (n, s["agree"], s["diff"], s["tmpl_only"], s["onnx_only"],
                        s["onnx_none"], 100.0 * s["onnx_none"] / n, s["both_none"],
                        s["ms"] / n))
        return val, conf, text

    def _save_ocr_fail_crop(self, what, crop, text, conf, tmpl_val, force=False,
                            frame=None, region=None):
        """把 onnx 读废了的那一小块存下来。

        为什么必须存：真机上它交回来的是 '6171'（模板同一帧读到 61/71→可用 10），
        而我事后用同一个 ROI 重截却是 '68/71' 带斜杠 —— 说明这是**特定屏幕状态**下
        才掉的笔画，不存下当时那一块就永远复现不了，只能瞎猜预处理。
        只存数字胶囊（无账号信息），「onnx 没读出」每 2 次存一张、最多 200 张。
        force=True（两边不一致）不许走那个 1/2 节流：它稀有、每条都要人判谁对，
        而且和上面那类共用计数器就会被隔条丢掉 —— 10-17 05:57:38 模板=664 那条正是
        这么丢的，而它是"该不该让 ONNX 参与判定"这个决定唯一的现场证据。
        """
        d = os.environ.get("WOA_OCR_FAIL_DIR") or paths.workspace_path("tmp", "ocr_fail")
        n = getattr(self, '_ocr_fail_n', 0)
        self._ocr_fail_n = n + 1
        if n >= 400 or (n % 2 and not force):
            return
        try:
            if crop is None or not getattr(crop, 'size', 0):
                return
            os.makedirs(d, exist_ok=True)
            # 文件名只用 ASCII：cv2.imwrite 在 Windows 上遇到非 ASCII 路径会写出乱码名，
            # 事后连自己都 imdecode 不回来（第一批 19 张就是这么废了名字，只能靠 fromfile 捞）。
            tag = {"地勤": "staff", "花费": "cost", "塔台": "tower",
                   "黄底按钮": "button"}.get(what, "x")
            # isalnum() 对汉字也返回 True，而 rec 交回乱码时（'蹇僟'）汉字进了文件名，
            # cv2.imwrite 写出的就是 GBK 字节的乱码名，事后按名字捞不回来 —— 只留 ASCII。
            safe = "".join(ch for ch in (text or "")[:8]
                           if ch.isascii() and ch.isalnum()) or "empty"
            p = os.path.join(d, "%s#%03d_%s_%s_m%s_t%s_c%.2f.png"
                             % (time.strftime("%H%M%S"), n, tag, safe,
                                tmpl_val, self.instance_id, conf))
            cv2.imwrite(p, crop)
            # 同时存一张更大范围的上下文图：失败裁片的主 ROI 有时会把胶囊底部切掉，
            # 人标时看这张才能看到完整数字；精确裁片仍留给 OCR 回放。
            if frame is not None and region is not None:
                ctx = context_crop(frame, region, pad=40)
                if ctx is not None and getattr(ctx, "size", 0):
                    cv2.imwrite(p[:-4] + "_ctx.png", ctx)
        except Exception:
            pass

    def _staff_regions(self):
        """地勤胶囊候选区：新界面主区在前、旧界面徽章兜底（去 None/重复）。"""
        out = []
        for r in (self.REGION_GLOBAL_STAFF,
                  getattr(self, 'REGION_GLOBAL_STAFF_LEGACY', None)):
            if r is not None and r not in out:
                out.append(r)
        return out

    def _staff_onnx_read(self, frame):
        """地勤胶囊的 ONNX 单读：按「新主区 → 旧区」阶梯各 +6px 读一遍。

        解析一律走 `_parse_staff_val` —— 分子/分母各 ≤3 位、分母后面还跟数字就算含糊、
        总数还要过 STAFF_TOTAL_SANITY。这套口径对 ONNX 同样生效：'68/714' 这种串在谁
        名下读出来都一样是含糊串，不能因为换了识别器就把 646 当可用人数放过去。
        返回 (值, 置信度, 文本) 与旧签名一致；阶梯全空手时返回最后一个区读到的结果。"""
        val, conf, text = None, 0.0, ""
        for region in self._staff_regions():
            text, conf = self.textocr.read_text(frame, region, pad=6)
            val = self._parse_staff_val(text)
            if val is not None and conf >= CONF_THRESHOLD:
                self._staff_last_region = region
                return val, conf, text or ""
        return val, conf, text or ""

    def check_global_staff(self, screen_image=None):
        """读全局可用地勤数。

        给整次回退阶梯加一道 0.9s 的闸：实测成功读只要 9ms，而六个外层区 × 每个
        内部六个候选 × 最多 ~10 个二值化变体 × ~11 个数字模板全跑完要 2.63s ——
        失败时那五六个外层区都是白工。真帧上把读取区故意偏移 40px 也只要第 1 个
        候选就救得回来（累计 835ms），所以这道闸不会把读得到的情况改成读不到。
        短缺模式下检查节奏是 0.6s，没有这道闸的话节奏会被这次 OCR 自己顶死。
        同一个办法塔台倒计时那条读法早就在用（_read_tower_times 的 deadline）。

        失败才投票（规格 §4）：真机上这条读法 1812 次成功 / 10 次失败，补两帧的
        代价摊到整个夜里几乎为零，而读出来的「本帧是不是坏帧」只有失败时才想知道。

        ONNX 优先短路（2026-11-01，照 _read_task_cost 的写法）：高置信直接返回，不再
        先跑一遍阶梯。省下的不是吞吐（阶梯成功只要几 ms），而是一条代码路径和失败
        那一次的 2.63s；低置信、读不出、模型不在三种情况照旧落回阶梯 + 共识帧 + 影子。
        """
        if (self.staff_decider_mode == "on" and screen_image is not None
                and getattr(screen_image, "shape", None) is not None
                and self.textocr.available() is not False):
            onnx_val, onnx_conf, onnx_text = self._staff_onnx_read(screen_image)
            if onnx_val is not None and onnx_conf >= CONF_THRESHOLD:
                self._staff_direct += 1
                if self._staff_direct == 1 or self._staff_direct % 20 == 0:
                    self.log("📊 [地勤判定] ONNX 高置信直过第 %d 次（本次 %r conf%.2f，"
                             "另有 %d 次走阶梯）"
                             % (self._staff_direct, onnx_val, onnx_conf, self._decider_n))
                return onnx_val
        frame_used = screen_image
        val = self._staff_ladder(screen_image)
        if val is None:
            good, note = self._frame_vote(screen_image)
            self.log("🔬 [坏帧] 地勤读取失败｜%s" % note)
            if good is not screen_image and good is not None:
                val = self._staff_ladder(good)
                frame_used = good
                if val is not None:
                    self.log("   -> 换共识帧后读出 %d" % val)
        shadow = self._ocr_shadow("地勤", frame_used,
                                  getattr(self, '_staff_last_region', self.REGION_GLOBAL_STAFF),
                                  val, self._parse_staff_val)
        if shadow is not None and self.staff_decider_mode != "off":
            onnx_val, onnx_conf, onnx_text = shadow
            choice, why = choose_staff(val, onnx_val, onnx_conf)
            self._decider_n += 1
            if choice != val:
                self._decider_changed += 1
                self.log("🧪 [OCR裁判] 模板=%r onnx=%r conf%.2f 会选=%r（%s）"
                         % (val, onnx_val, onnx_conf, choice, why))
            if self._decider_n % 100 == 0:
                self.log("📊 [OCR裁判] %d 次：会改 %d（%s）"
                         % (self._decider_n, self._decider_changed,
                            self.staff_decider_mode))
            if self.staff_decider_mode == "on":
                val = choice
        return val

    def _update_staff_tracker(self, val):
        if val is None:
            if self.last_read_success:
                self.log(f"⚠️ [状态监测] 可用地勤读取失败")
                self.last_read_success = False
            return
        if not self.last_read_success:
            self.log(f"📊 [状态监测] 读取恢复: {val}")
            self.last_read_success = True
            self.last_checked_avail_staff = val
        elif val != self.last_checked_avail_staff:
            if self.last_checked_avail_staff == -1:
                self.log(f"📊 [状态监测] 当前可用地勤: {val}")
            else:
                self.log(f"📊 [状态监测] 可用地勤: {self.last_checked_avail_staff} -> {val}")
            self.last_checked_avail_staff = val

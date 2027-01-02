"""stdout 协议 sink。

只替换 sys.stdout（现有 Tk 程序本来就在做这件事，见 gui_launcher.py:1053），
因此引擎源码零改动。

两件事：
  1. 线程本地缓冲 + 遇换行才整行入队。print(msg) 底层是 write(msg)+write("\\n") 两次调用，
     同一线程内自己拼回一行，队列只在"一整行"的瞬间被碰，所以多线程不撕帧。
     实测 8 线程 20000 行/秒：torn=0，100% 完整（直写管道时只有 32.9%）。
  2. 有界队列 + 丢最旧。慢消费者绝不能反过来憋停 bot 线程。
     实测：消费者 16ms/32 行时引擎墙钟仍 0.92s（直写管道是 29s）。

队列里放二元组，区分"日志文本"和"已编码好的协议帧"（RPC 响应走后者），
两者共用同一顺序，不会交错。
"""
import json
import os
import queue
import threading
import time

from log_digest import Digest as LogDigest

LOG = "log"
FRAME = "frame"


class ProtocolSink:
    def __init__(self, real_stdout, qmax=4000, on_line=None):
        self._real = real_stdout
        self._on_line = on_line
        self._tls = threading.local()
        self._q = queue.Queue(maxsize=qmax)
        self.dropped = 0
        # 丢日志和丢响应帧是两种完全不同的事故：前者只是少看几行流水，后者让调用方
        # 干等 25s 超时、界面上一个字都不出。分开计数，别再混在 dropped 里。
        self.dropped_frames = 0
        self.enqueued = 0
        # WOA_LOG_FILE：把引擎日志同时落一份盘。挂机测试要能事后回看 —— 界面上的
        # 环形缓冲只有 5000 行，而且进程一没就什么都查不到了。
        self._logpath = os.environ.get("WOA_LOG_FILE") or None
        self._logf = None
        # 摘要器只在写盘路径上用；WOA_LOG_RAW=1 时留 None 表示逐行原样写。
        # 窗口长度由 WOA_LOG_WINDOW_SEC 覆盖（默认 5 分钟），见 log_digest。
        self._digest = None if (not self._logpath or
                                os.environ.get("WOA_LOG_RAW")) else LogDigest()
        self._stop = object()
        self._writer = threading.Thread(target=self._pump, daemon=True, name="ProtoWriter")
        self._writer.start()

    # ---------- 写端：生产者线程调用，必须极快且永不阻塞 ----------
    def write(self, s):
        buf = getattr(self._tls, "buf", None)
        if buf is None:
            buf = self._tls.buf = []
        if "\n" not in s:
            buf.append(s)
            return len(s)
        buf.append(s)
        lines = "".join(buf).split("\n")
        buf.clear()
        tail = lines.pop()
        for ln in lines:
            if ln:
                self._enqueue((LOG, ln))
        if tail:
            buf.append(tail)
        return len(s)

    def _requeue(self, frames):
        for f in frames:
            try:
                self._q.put_nowait(f)
            except queue.Full:      # 别的生产者抢了位置，只能算丢帧
                self.dropped_frames += 1

    def _make_room(self):
        """腾出一个位置：只丢最旧的那条**日志**，协议帧原样留在队列里。

        原来这里是一句无脑 `get_nowait()`，可队列满的时候最老的那条往往正是
        刚刚发出去的 RPC 响应 —— `respond()` 返回 True，桥以为自己回过包了，
        Dart 那边却要干等到 25s 超时。实测（bridge/test_sink_priority.py）
        三种灌法全丢，症状就是"开关点了没反应"。
        """
        kept = []
        try:
            while True:
                nxt = self._q.get_nowait()
                if nxt[0] == FRAME:
                    kept.append(nxt)
                    continue
                self.dropped += 1         # 这条日志就是腾出来那个位置的代价
                self._requeue(kept)       # 刚掏出 len(kept) 个位置，放得回
                return True
        except queue.Empty:
            self._requeue(kept)
            return False                # 整条队列都是帧，没有日志可丢

    def _enqueue(self, item):
        try:
            self._q.put_nowait(item)
            self.enqueued += 1
            return True
        except queue.Full:
            pass
        if self._make_room():
            try:
                self._q.put_nowait(item)
                self.enqueued += 1
                return True
            except queue.Full:
                pass                    # 被别的生产者抢先占了位置
        self.dropped += 1
        return False

    # ---------- 发已编码帧（RPC 响应 / 结构化通知）----------
    def send(self, payload):
        """payload 是 dict。编码后入队，与日志共用同一顺序。

        队列满时响应不能像日志那样悄悄丢掉 —— 丢了调用方会一直等。
        顺序：抢空位 → 挤掉一条最旧的日志换位置 → 最后才阻塞最多 2s 等写线程。
        阻塞那条路在写线程卡在管道上时等于白等，所以宁可少一行流水。
        """
        item = (FRAME, json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
        try:
            self._q.put_nowait(item)
            self.enqueued += 1
            return True
        except queue.Full:
            pass
        if self._make_room():
            try:
                self._q.put_nowait(item)
                self.enqueued += 1
                return True
            except queue.Full:
                pass
        try:
            self._q.put(item, timeout=2.0)
            self.enqueued += 1
            return True
        except queue.Full:
            self.dropped_frames += 1
            return False

    def notify(self, method, params=None):
        return self.send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def respond(self, rid, result=None, error=None):
        msg = {"jsonrpc": "2.0", "id": rid}
        if error is not None:
            msg["error"] = error
        else:
            msg["result"] = result
        return self.send(msg)

    # ---------- 写线程 ----------
    def _pump(self):
        real = self._real
        n = 0
        while True:
            try:
                item = self._q.get(timeout=0.05)
            except queue.Empty:
                try:
                    real.flush()
                except Exception:
                    return
                continue
            if item is self._stop:
                # 最后一个不满一整窗的计数必须在这里吐出来：放到 close() 里就跨了线程，
                # 而 _tee/_digest 的状态只允许写线程碰。
                self._flush_digest()
                break
            batch = [item]
            stopping = False
            while len(batch) < 256:
                try:
                    nxt = self._q.get_nowait()
                except queue.Empty:
                    break
                if nxt is self._stop:
                    # 哨兵不是日志项。以前直接塞进 batch，收尾时
                    # `for kind, body in batch` 就 TypeError 把写线程炸掉 ——
                    # close() 声称的"不截断尾部日志"其实没兑现，而且因为发生在
                    # 进程退出瞬间，跑协议完整性测试也看不见。
                    stopping = True
                    break
                batch.append(nxt)
            out = []
            for kind, body in batch:
                if kind == FRAME:
                    out.append(body)
                else:
                    # 一律 json.dumps：绝不因为某行"看起来像 JSON"就原样透传，
                    # 否则引擎日志里一个 {...} 形状的行就能往协议流里注入任意帧
                    n += 1
                    out.append(json.dumps(
                        {"jsonrpc": "2.0", "method": "log",
                         "params": {"seq": n, "text": body, "ts": time.time()}},
                        ensure_ascii=False, separators=(",", ":")))
                    self._tee(body)
                    if self._on_line is not None:
                        try:
                            self._on_line(body)
                        except Exception:
                            pass
            try:
                real.write("\n".join(out) + "\n")
                real.flush()
            except (BrokenPipeError, ValueError):
                return
            if stopping:
                self._flush_digest()
                return

    def _tee(self, body):
        """写盘只发生在写线程里，绝不占用生产者线程；每行都 flush，
        这样进程被外部终止时尾巴还在。

        **只减文件这一路**：stdout / UI 通知流一行都不动，界面上看的还是原始日志。
        流水行是"循环确实在干活"的唯一证据，所以不是丢掉而是折成计数
        （见 log_digest 模块与 bridge/test_digest.py 的逐项对账）。
        想拿原始日志：设 `WOA_LOG_RAW=1` 就绕过摘要。
        """
        if not self._logpath:
            return
        try:
            if self._logf is None:
                self._logf = open(self._logpath, "a", encoding="utf-8", buffering=1)
            stamp = time.strftime("%m-%d %H:%M:%S")
            if self._digest is None:
                self._logf.write("%s %s\n" % (stamp, body))
                return
            for out in self._digest.feed(body):
                self._logf.write("%s %s\n" % (stamp, out))
        except Exception:
            pass

    def _flush_digest(self):
        if self._digest is None or self._logf is None:
            return
        try:
            stamp = time.strftime("%m-%d %H:%M:%S")
            for out in self._digest.flush():
                self._logf.write("%s %s\n" % (stamp, out))
        except Exception:
            pass

    # ---------- stdout 兼容面 ----------
    def flush(self):
        pass

    def isatty(self):
        return False

    @property
    def encoding(self):
        return getattr(self._real, "encoding", "utf-8")

    def fileno(self):
        return self._real.fileno()

    def close(self):
        """必须 join：否则进程退出时写线程还在刷最后一批，尾部日志被截断。"""
        try:
            self._q.put_nowait(self._stop)
        except queue.Full:
            while True:
                try:
                    self._q.put_nowait(self._stop)
                    break
                except queue.Full:
                    try:
                        self._q.get_nowait()
                        self.dropped += 1
                    except queue.Empty:
                        pass
        if self._writer is not threading.current_thread():
            self._writer.join(timeout=10)
            self._writer = None
        try:
            self._real.flush()
        except Exception:
            pass
        try:
            if self._logf is not None:
                self._logf.close()
                self._logf = None
        except Exception:
            pass

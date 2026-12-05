# -*- coding: utf-8 -*-
"""队列满时的优先级：RPC 响应帧绝不能被日志挤掉。

为什么会怀疑这一条：`_enqueue` 的丢最旧策略对"日志行"和"已编码的协议帧"一视同仁。
引擎一跑起来就是每秒上千行流水，消费者（Dart，UI 和 stdout 在同一个 isolate）一旦
跟不上，队列就顶到 qmax —— 而响应帧几乎总是队列里**最老**的那个，于是被第一个牺牲。
调用方那边是 `request()` 等满 25 s 拿到 null，界面既没有回包也没有 note，
看起来就是"开关点了没反应"。

这个文件不依赖设备，用一个可控的假 stdout 把写线程钉住，于是能确定性地复现。
跑法：python bridge/test_sink_priority.py（非零退出码 = 用例失败）
"""
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from protocol_sink import FRAME, LOG, ProtocolSink  # noqa: E402


class BlockedReal(object):
    """写线程会卡在这里：用来把队列憋满。release() 之后才继续吐。"""

    def __init__(self):
        self.gate = threading.Event()
        self.items = []
        self._lock = threading.Lock()

    def write(self, s):
        self.gate.wait(30)
        with self._lock:
            self.items.append(s)
        return len(s)

    def flush(self):
        pass

    def release(self):
        self.gate.set()

    def text(self):
        with self._lock:
            return "".join(self.items)


def _drain(sink, done, limit=5.0):
    """放闸后把队列清空。轮询 qsize 而不是硬等固定时长：
    没排空就读输出，会把"还在路上"误判成"丢了"。"""
    t0 = time.time()
    while time.time() - t0 < limit:
        _flood(sink, 8)                    # 喂点东西，别让写线程空转在 timeout 上
        if sink._q.qsize() == 0 and done():
            return True
        time.sleep(0.02)
    return done()


def _flood(sink, n, start=0):
    for i in range(start, start + n):
        sink.write("流水行 %d\n" % i)


def case_frame_survives_flood():
    """响应帧先入队，随后被日志洪水挤 —— 帧必须还在。"""
    real = BlockedReal()
    sink = ProtocolSink(real, qmax=16)
    _flood(sink, 12)                       # 队列 12/16
    fid = {"jsonrpc": "2.0", "id": 7, "result": {"applied": ["auto_delay_enabled"]}}
    sent = sink.send(fid)                  # 占掉一个空位 → 13/16
    _flood(sink, 200)                      # 洪水：满 16 就开始丢最旧
    real.release()
    _drain(sink, lambda: '"id":7' in real.text())
    out = real.text()
    got = any('"id":7' in ln and "applied" in ln for ln in out.splitlines())
    sink.close()
    return got, {"enqueued": sink.enqueued, "dropped": sink.dropped,
                 "send_ok": sent, "bytes_out": len(out)}


def case_response_never_lost_when_full():
    """队列已经顶满时发响应：不许静默返回 False，必须腾出地方。"""
    real = BlockedReal()
    sink = ProtocolSink(real, qmax=16)
    _flood(sink, 400)                      # 顶满并且进入丢弃状态
    sent = sink.send({"jsonrpc": "2.0", "id": 99, "result": {"ok": True}})
    real.release()
    _drain(sink, lambda: '"id":99' in real.text())
    out = real.text()
    got = any('"id":99' in ln for ln in out.splitlines())
    sink.close()
    return got, {"send_ok": sent, "dropped": sink.dropped}


def case_logs_still_get_dropped():
    """反过来：日志该丢还是要丢，绝不能为了保帧把引擎憋停。"""
    real = BlockedReal()
    sink = ProtocolSink(real, qmax=64)
    t0 = time.time()
    _flood(sink, 3000)                     # 远超 qmax
    wall = time.time() - t0
    sent = sink.send({"jsonrpc": "2.0", "id": 5, "result": {}})
    real.release()
    _drain(sink, lambda: '"id":5' in real.text())
    got = any('"id":5' in ln for ln in real.text().splitlines())
    sink.close()
    return (wall < 2.0 and sent and got), {
        "写端墙钟": round(wall, 3), "dropped": sink.dropped, "send_ok": sent}


def main():
    checks = [("满队列时响应帧不被挤掉", case_frame_survives_flood),
              ("顶满时也要把响应发出去", case_response_never_lost_when_full),
              ("日志照旧可丢、写端不被憋停", case_logs_still_get_dropped)]
    bad = 0
    for name, fn in checks:
        ok, info = fn()
        print("%-28s %s  %s" % (name, "PASS" if ok else "FAIL",
                                json.dumps(info, ensure_ascii=False)))
        bad += 0 if ok else 1
    print("failed=%d" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

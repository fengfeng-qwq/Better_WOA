# -*- coding: utf-8 -*-
"""命令通道重连（桥侧，不碰设备）：鉴权后监听不关、第二条连接能进、旧连接退场不拖死桥。

起因 2026-10-24：trace 全量回显把命令 socket 写路径饿死，UI 只能靠"不开 trace"绕开；
加固方案是 UI 超时后销毁旧连接并重连 —— 那桥就必须允许**鉴权后再来一条连接**，
且旧连接关闭不得被读成"前端走了"（旧实现里 `srv.close()` 与 `_cmd_closed.set()`
正好把这两条路都堵死）。

逐条对上：
  · 错 token 仍被拒，且拒完继续等（不被锁门外）
  · 第一条鉴权后监听还在：第二条同 token 连接能鉴权、能送指令
  · 关掉旧连接：`_cmd_closed` 不许置位（桥不得自杀），新连接照收
  · 两条连接同时在时指令都进 `_cmd_q`

跑法：python bridge/test_cmd_reconnect.py（非零退出码 = 用例失败）
"""
import os
import socket
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
os.environ["WOA_DATA_DIR"] = ""
import bridge  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def connect(port, token_line, timeout=3.0):
    s = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    s.sendall(token_line.encode() + b"\n")
    return s


def drain(q, want, timeout=3.0):
    """从 _cmd_q 里捞 want 条，返回捞到的行数。"""
    got = 0
    deadline = time.time() + timeout
    while got < want and time.time() < deadline:
        try:
            q.get(timeout=0.2)
            got += 1
        except Exception:
            pass
    return got


print("=== 1) 错 token 拒掉后继续等，不被锁门外")
port, token, th = bridge.start_command_socket()
bad = connect(port, "wrong-token")
time.sleep(0.3)
good1 = connect(port, token)
good1.sendall(b'{"jsonrpc":"2.0","id":1,"method":"ping1","params":{}}\n')
check(drain(bridge._cmd_q, 1) == 1, "错 token 被拒后，正确连接仍能鉴权并送指令")
try:
    bad.close()
except OSError:
    pass

print("=== 2) 鉴权后监听不关：第二条连接能进")
good2 = connect(port, token)
good2.sendall(b'{"jsonrpc":"2.0","id":2,"method":"ping2","params":{}}\n')
check(drain(bridge._cmd_q, 1) == 1, "第二条同 token 连接鉴权成功且指令进队列")

print("=== 3) 关旧连接不等于前端走了")
good1.close()
time.sleep(0.5)
check(not bridge._cmd_closed.is_set(),
      "旧连接关闭后 _cmd_closed 不许置位（实得 %s）" % bridge._cmd_closed.is_set())
good2.sendall(b'{"jsonrpc":"2.0","id":3,"method":"ping3","params":{}}\n')
check(drain(bridge._cmd_q, 1) == 1, "旧连接退场后新连接照收指令")

print("=== 4) 两条连接同时在时都进队列")
good3 = connect(port, token)
good2.sendall(b'{"jsonrpc":"2.0","id":4,"method":"ping4","params":{}}\n')
good3.sendall(b'{"jsonrpc":"2.0","id":5,"method":"ping5","params":{}}\n')
check(drain(bridge._cmd_q, 2) == 2, "并发两条连接的指令都进 _cmd_q")
good2.close()
good3.close()

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/protocol/engine_client.dart';

import 'interpreter.dart';

/// 假桥：真 socket、真 token 鉴权、真 stdout 回包，但 `test.starve` 之后
/// **那一条连接**的读线程永久挂住 —— 复刻 2026-10-24 命令 socket 写路径被饿死：
/// 字节发出去了、对端永远不读、请求清一色超时。其余连接（含重连来的）照常服务。
/// `test.kill_stdin` 让 stdin 通道也变哑（复刻 Dart 父进程关掉 stdin 写端后的真实形态：
/// 写进去没人读、也不报错）；`test.drop_conn` 让桥主动掐掉当前连接
/// （客户端 `_cmd` 置空后，旧重连条件永远不再尝试 —— 2026-10-25 14:4x 界面永久失聪的成因）。
const _fakeBridge = r'''
import json, os, socket, sys, threading

TOKEN = 'fake-token-1'
srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(('127.0.0.1', 0))
srv.listen(8)
PORT = srv.getsockname()[1]
OUT = sys.stdout
STATE = {'stdin_dead': False}


def emit(obj):
    OUT.write(json.dumps(obj) + '\n')
    OUT.flush()


def handle(m, conn_id, conn=None):
    meth = m.get('method')
    i = m.get('id')
    if meth == 'hello':
        emit({'jsonrpc': '2.0', 'id': i, 'result': {'proto': '1.0'}})
    elif meth == 'test.which_conn':
        emit({'jsonrpc': '2.0', 'id': i, 'result': {'conn': conn_id}})
    elif meth == 'test.starve':
        emit({'jsonrpc': '2.0', 'id': i, 'result': {'starved': True}})
        threading.Event().wait()
    elif meth == 'test.kill_stdin':
        STATE['stdin_dead'] = True
        emit({'jsonrpc': '2.0', 'id': i, 'result': {'killed': True}})
    elif meth == 'test.drop_conn':
        emit({'jsonrpc': '2.0', 'id': i, 'result': {'dropped': True}})
        if conn is not None:
            # makefile() 持有底层 fd 的 dup，光 close() 掐不断连接
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            conn.close()
    else:
        emit({'jsonrpc': '2.0', 'id': i, 'result': {'ok': meth}})


def serve_conn(conn, n):
    f = conn.makefile('rb')
    if f.readline().strip() != TOKEN.encode():
        conn.close()
        return
    while True:
        line = f.readline()
        if not line:
            return
        try:
            m = json.loads(line)
        except ValueError:
            return
        handle(m, n, conn)


def accept_loop():
    n = 0
    while True:
        conn, _ = srv.accept()
        n += 1
        threading.Thread(target=serve_conn, args=(conn, n), daemon=True).start()


def stdin_loop():
    for line in sys.stdin:
        if STATE['stdin_dead']:
            threading.Event().wait()
        try:
            m = json.loads(line)
        except ValueError:
            continue
        handle(m, 'stdin')


threading.Thread(target=accept_loop, daemon=True).start()
threading.Thread(target=stdin_loop, daemon=True).start()
emit({'method': 'engine_ready',
      'params': {'cmd_port': PORT, 'cmd_token': TOKEN, 'pid': os.getpid()}})
threading.Event().wait()
''';

int _countRing(EngineClient e, String needle) {
  var n = 0;
  for (var i = 0; i < e.ring.length; i++) {
    if (e.ring[i].text.contains(needle)) n++;
  }
  return n;
}

Future<void> _waitFor(bool Function() cond,
    {Duration limit = const Duration(seconds: 6)}) async {
  final deadline = DateTime.now().add(limit);
  while (!cond() && DateTime.now().isBefore(deadline)) {
    await Future<void>.delayed(const Duration(milliseconds: 100));
  }
}

void main() {
  final py = venvPy();
  test('命令通道饿死：连续两次超时后销毁旧连接并重连，重连后指令恢复', () async {
    if (py == null) {
      stderr.writeln('跳过：$noInterpreterReason');
      return;
    }
    final dir =
        Directory.systemTemp.createTempSync('woa_cmd_reconnect_${pid}_');
    addTearDown(() {
      try {
        dir.deleteSync(recursive: true);
      } catch (_) {}
    });
    final fake = File('${dir.path}/fake_bridge.py')
      ..writeAsStringSync(_fakeBridge, flush: true);
    final e = EngineClient(
        pythonPath: py,
        bridgePath: fake.path);
    addTearDown(() async {
      await e.stop();
    });
    await e.start();
    expect(e.state.alive, isTrue, reason: '假桥没起来');
    e.defaultBudget = const Duration(milliseconds: 600);

    await _waitFor(() => _countRing(e, '命令通道已连接') >= 1);
    expect(_countRing(e, '命令通道已连接'), greaterThanOrEqualTo(1),
        reason: '首条命令通道没连上，后面无从饿死');

    final first = await e.request('test.which_conn');
    expect(first?['conn'], 1, reason: '首条请求应走 socket 连接 #1');

    final starved = await e.request('test.starve');
    expect(starved?['starved'], true, reason: '饿死指令本身要收到回包');

    final t1 = await e.request('test.which_conn');
    expect(t1?['error'], 'timeout', reason: '连接 #1 已饿死，第一次应超时');
    final t2 = await e.request('test.which_conn');
    expect(t2?['error'], 'timeout', reason: '第二次超时就该触发销毁重连');

    await _waitFor(() => _countRing(e, '命令通道已连接') >= 2);
    expect(_countRing(e, '连续 2 次超时'), greaterThanOrEqualTo(1),
        reason: '要留下销毁重连的日志凭据');
    expect(_countRing(e, '命令通道已连接'), greaterThanOrEqualTo(2),
        reason: '重连没发生：第二条连接没连上');

    Object? conn;
    for (var i = 0; i < 25 && conn != 2; i++) {
      final r = await e.request('test.which_conn');
      // 重连完成前的请求走 stdin 兜底（conn='stdin'），那也算活着，继续等新 socket
      if (r?['conn'] is int) conn = r!['conn'];
      await Future<void>.delayed(const Duration(milliseconds: 150));
    }
    expect(conn, 2, reason: '重连后的请求应走新连接 #2 并有回包');
  }, timeout: const Timeout(Duration(seconds: 90)));

  test('连接已被置空 + stdin 也是哑的：两次超时后仍必须重连（2026-10-25 失聪反例）',
      () async {
    if (py == null) {
      stderr.writeln('跳过：$noInterpreterReason');
      return;
    }
    final dir =
        Directory.systemTemp.createTempSync('woa_cmd_reconnect2_${pid}_');
    addTearDown(() {
      try {
        dir.deleteSync(recursive: true);
      } catch (_) {}
    });
    final fake = File('${dir.path}/fake_bridge.py')
      ..writeAsStringSync(_fakeBridge, flush: true);
    final e = EngineClient(
        pythonPath: py,
        bridgePath: fake.path);
    addTearDown(() async {
      await e.stop();
    });
    await e.start();
    expect(e.state.alive, isTrue, reason: '假桥没起来');
    e.defaultBudget = const Duration(milliseconds: 600);

    await _waitFor(() => _countRing(e, '命令通道已连接') >= 1);
    final first = await e.request('test.which_conn');
    expect(first?['conn'], 1);

    // 先把 stdin 弄哑（复刻 Dart 关写端后"写了没人读也不报错"的真实兜底形态），
    // 再让桥主动掐掉连接 #1：客户端 onDone 把 _cmd 置空。
    expect((await e.request('test.kill_stdin'))?['killed'], true);
    expect((await e.request('test.drop_conn'))?['dropped'], true);
    await _waitFor(() => _countRing(e, '命令通道被对端关闭') >= 1,
        limit: const Duration(seconds: 4));

    final t1 = await e.request('test.which_conn');
    expect(t1?['error'], 'timeout',
        reason: 'stdin 是哑的，写进去没有回包（实得 $t1）');
    final t2 = await e.request('test.which_conn');
    expect(t2?['error'], 'timeout', reason: '第二次超时就该重连（旧代码在这里永远不重连）');

    await _waitFor(() => _countRing(e, '无活连接，重连命令通道') >= 1,
        limit: const Duration(seconds: 6));
    Object? conn;
    for (var i = 0; i < 25 && conn != 2; i++) {
      final r = await e.request('test.which_conn');
      if (r?['conn'] is int) conn = r!['conn'];
      await Future<void>.delayed(const Duration(milliseconds: 150));
    }
    expect(conn, 2, reason: '重连后指令必须恢复（走新连接 #2）');
  }, timeout: const Timeout(Duration(seconds: 90)));
}

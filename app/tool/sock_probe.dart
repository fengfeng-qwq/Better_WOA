// 最小实验：Dart 往一个 Python socket 服务端连续写两行，中间隔 2 秒。
// 前端实测：token 那行到了，之后的指令全都不到（桥侧读线程一直阻塞）。
// 这里要分清是"Dart 不 flush"、"要 await flush"、还是"订阅方式不对"。
//
//   dart run tool/sock_probe.dart
import 'dart:async';
import 'dart:convert';
import 'dart:io';

Future<void> main(List<String> argv) async {
  final t0 = DateTime.now();
  String ts() => '${t0.difference(DateTime.now()).abs().inMilliseconds}ms ';

  final srv = await Process.start(
      r'D:\Python\Python312\pythonw.exe',
      ['-X', 'utf8', '-c', r'''
import socket, sys, time
srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("127.0.0.1", 0)); srv.listen(1)
print(srv.getsockname()[1], flush=True)
c, _ = srv.accept()
f = c.makefile("rb")
t0 = time.time()
while True:
    line = f.readline()
    if not line: print("closed %.2f" % (time.time()-t0), flush=True); break
    print("recv %.2fs %r" % (time.time()-t0, line[:40]), flush=True)
'''],
      environment: {'PYTHONUNBUFFERED': '1'});

  final portC = Completer<int>();
  srv.stdout
      .transform(utf8.decoder)
      .transform(const LineSplitter())
      .listen((l) {
        if (!portC.isCompleted) {
          portC.complete(int.parse(l.trim()));
        } else {
          print('${ts()}PY: $l');
        }
      });
  final port = await portC.future;
  print('${ts()}server on $port');

  final s = await Socket.connect(InternetAddress.loopbackIPv4, port);
  s.setOption(SocketOption.tcpNoDelay, true);
  s.listen((_) {});

  s.add(utf8.encode('line1-token\n'));
  print('${ts()}add(line1) 已调用');
  await Future<void>.delayed(const Duration(seconds: 2));
  s.add(utf8.encode('line2-after-2s\n'));
  print('${ts()}add(line2) 已调用');
  await s.flush();
  print('${ts()}flush() 完成');
  await Future<void>.delayed(const Duration(seconds: 2));
  s.add(utf8.encode('line3-after-flush\n'));
  await s.flush();
  print('${ts()}add(line3)+flush 完成');
  await Future<void>.delayed(const Duration(seconds: 3));
  exit(0);
}

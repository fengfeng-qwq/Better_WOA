// 不含引擎、不含协议：只问一件事 —— Dart 的 Process.start 会不会在若干秒后
// 自己关掉子进程的 stdin 写端。
//
//   dart run tool/pipe_probe.dart            # 什么都不做，只等子进程报 EOF
//   dart run tool/pipe_probe.dart --write    # 每秒往 stdin 写一行，看是否影响
import 'dart:async';
import 'dart:convert';
import 'dart:io';

const py = r'D:\Python\Python312\pythonw.exe';
final venvPy = Platform.environment['WOA_VENV_PY'] ??
    '${Directory.current.parent.path}/.venv/Scripts/python.exe';

const child = '''
import os, sys, time
t0 = time.time()
fd = os.dup(0)

def chatter():
    # 关键变量：让子进程持续往 stdout 写。裸管道 30 秒不 EOF，
    # 但真实桥是在日志刷屏之后才读到 EOF —— 先确认"写得多"本身是不是触发条件。
    n = 0
    while time.time() - t0 < 20:
        n += 1
        print("chatter %d %s" % (n, "x" * 200), flush=True)
        time.sleep(0.01)

chatter()
while True:
    try:
        b = os.read(fd, 4096)
    except OSError as e:
        print("read-error %.2fs %r" % (time.time()-t0, e), flush=True); break
    if not b:
        print("EOF %.2fs" % (time.time()-t0), flush=True); break
    print("got %.2fs %r" % (time.time()-t0, b[:20]), flush=True)
''';

Future<void> main(List<String> argv) async {
  final t0 = DateTime.now();
  String ts() => '${t0.difference(DateTime.now()).abs().inMilliseconds}ms ';
  final p = await Process.start(py, ['-X', 'utf8', '-c', child],
      environment: {'__PYVENV_LAUNCHER__': venvPy, 'PYTHONIOENCODING': 'utf-8'});
  final sink = p.stdin;
  print('${ts()}spawned pid=${p.pid}');
  p.stdout.transform(utf8.decoder).listen((s) => stdout.write('${ts()}child: $s'));
  unawaited(p.exitCode.then((c) => print('${ts()}EXIT $c')));
  unawaited(sink.done.then((_) => print('${ts()}STDIN DONE')));
  if (argv.contains('--write')) {
    Timer.periodic(const Duration(seconds: 1), (t) {
      sink.writeln('ping');
      if (t.tick > 20) t.cancel();
    });
  }
  await Future.delayed(const Duration(seconds: 30));
  print('${ts()}--- 30s 到，主动结束 ---');
  exit(0);
}

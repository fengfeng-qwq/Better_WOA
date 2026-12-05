// 最小复现：完全照前端的参数起桥，发一遍启动流程，然后只读日志不写任何东西，
// 观察 stdin 写端会不会自己被关闭。
//
//   dart run tool/stdin_repro.dart            # 起 bot，看 60 秒
//   dart run tool/stdin_repro.dart --nobridge  # 只起进程不发 bot.start（对照组）
//
// 目的：前端 UI 里"点启动后约 2-15 秒桥收到 stdin 真 EOF 然后干净退出"这个现象，
// 要分清是 dart:io 的进程管道行为，还是应用代码里有 close() 路径。
import 'dart:async';
import 'dart:convert';
import 'dart:io';

final venv = Platform.environment['WOA_VENV_DIR'] ??
    '${Directory.current.parent.path}/.venv';
final bridge = '$venv/../bridge/bridge.py';

Future<void> main(List<String> argv) async {
  final noBot = argv.contains('--nobridge');
  final t0 = DateTime.now();
  String ts() =>
      '[${t0.difference(DateTime.now()).abs().inMilliseconds}ms] ';

  final p = await Process.start(
      r'D:\Python\Python312\pythonw.exe', ['-X', 'utf8', bridge],
      mode: argv.contains('--detached')
          ? ProcessStartMode.detachedWithStdio
          : ProcessStartMode.normal,
      environment: {
        '__PYVENV_LAUNCHER__': '$venv\\Scripts\\python.exe',
        'PYTHONIOENCODING': 'utf-8',
        'PYTHONUNBUFFERED': '1',
        'WOA_INSTANCE': '1',
        'WOA_UI_PID': '${pid}',
      },
      workingDirectory: Directory.current.path);
  final sink = p.stdin;
  print('${ts()}spawned pid=${p.pid}');

  var seq = 0;
  final pending = <int, Completer<String>>{};
  if (argv.contains('--drain')) {
    // 判别实验：只把 stdout 读空，不解码、不 print、不回调。
    // 如果这样桥就不死了，触发点在前端的解码/处理；如果照旧死，那是 dart:io
    // 对进程管道句柄的生命周期管理。
    p.stdout.drain<void>();
    p.stderr.drain<void>();
  } else {
    p.stdout.transform(utf8.decoder).cast<String>().listen((chunk) {
    for (final line in const LineSplitter().convert(chunk)) {
      if (line.isEmpty) continue;
      try {
        final m = jsonDecode(line) as Map<String, Object?>;
        final id = m['id'];
        if (id is int && pending.containsKey(id)) {
          pending.remove(id)!.complete(jsonEncode(m['result'] ?? m['error']));
        } else {
          final meth = m['method'];
          final txt = (m['params'] as Map?)?['text'] ?? m['method'];
          if (meth == 'log') {
            print('${ts()}log  ${'$txt'.trim().substring(0, ('$txt'.trim().length < 70 ? '$txt'.trim().length : 70))}');
          } else {
            print('${ts()}notify $meth $txt');
          }
        }
      } catch (_) {
        print('${ts()}RAW ${line.length > 90 ? line.substring(0, 90) : line}');
      }
    }
  });
  p.stderr.transform(utf8.decoder).cast<String>().listen((c) {
    print('${ts()}stderr ${c.trim()}');
  });
  }
  unawaited(p.exitCode.then((c) => print('${ts()}EXIT CODE $c')));
  unawaited(sink.done.then((_) => print('${ts()}STDIN DONE')));

  Future<void> send(String method) async {
    final id = ++seq;
    final c = Completer<String>();
    pending[id] = c;
    sink.writeln(jsonEncode({'jsonrpc': '2.0', 'id': id, 'method': method, 'params': {}}));
    if (argv.contains('--drain')) {
      print('${ts()}$method -> (已发出，回包不解析)');
      return;
    }
    final r = await c.future.timeout(const Duration(seconds: 30),
        onTimeout: () => '<timeout>');
    print('${ts()}$method -> ${r.length > 110 ? r.substring(0, 110) : r}');
  }

  await Future.delayed(const Duration(seconds: 3));
  await send('hello');
  await send('config.load');
  await send('device.scan');
  final ser = noBot ? null : '127.0.0.1:7555';
  if (ser != null) {
    final id = ++seq;
    final c = Completer<String>();
    pending[id] = c;
    sink.writeln(jsonEncode({
      'jsonrpc': '2.0', 'id': id, 'method': 'device.connect',
      'params': {'serial': ser}
    }));
    final r = argv.contains('--drain')
        ? '(不解析回包)'
        : await c.future.timeout(const Duration(seconds: 30),
            onTimeout: () => '<timeout>');
    print('${ts()}device.connect -> ${r.length > 40 ? r.substring(0, 40) : r}');
    await send('bot.start');
  }
  print('${ts()}--- 之后不再写 stdin，只观察 ---');
  var exited = false;
  unawaited(p.exitCode.then((c) => exited = true));
  print('${ts()}--- 之后不再写 stdin，只观察 ---');
  if (argv.contains('--keepalive')) {
    // 验证假设：Dart 的进程 stdin 在写缓冲排空后约 1 秒就把句柄关了，
    // 所以"持续有写入"的会话反而不会死。每 500ms 发一个无害的 runtime.status。
    Timer.periodic(const Duration(milliseconds: 500), (t) {
      if (exited) { t.cancel(); return; }
      final id = ++seq;
      sink.writeln(jsonEncode({
        'jsonrpc': '2.0', 'id': id, 'method': 'runtime.status', 'params': {}
      }));
    });
  }
  for (var i = 0; i < 12; i++) {
    await Future.delayed(const Duration(seconds: 5));
    print('${ts()}t+${(i + 1) * 5}s 进程已退出=$exited');
    if (exited) break;
  }
  sink.close();
}

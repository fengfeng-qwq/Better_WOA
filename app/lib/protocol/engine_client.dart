import 'dart:async';
import 'dart:convert';
import 'dart:io';

/// 定容环形缓冲。日志面板唯一真相，绝不无界增长。
class LogRing {
  LogRing(this.cap);
  final int cap;
  final List<LogLine> _b = [];
  int _seq = 0;
  int get length => _b.length;
  int get seq => _seq;
  LogLine operator [](int i) => _b[i];
  void add(LogLine l) {
    _b.add(l);
    _seq++;
    if (_b.length > cap) _b.removeRange(0, _b.length - cap);
  }
}

class LogLine {
  LogLine(this.text, this.kind, this.at);
  final String text;
  final String kind; // normal success error highlight method stats collapsed
  final DateTime at;
}

/// 前端日志可见性。后端始终接收并落盘全量日志，这里只决定界面展示。
///
/// 普通用户隐藏的九类来自 2026-11-29 的日志清单确认；开发者模式绕过全部过滤。
class LogVisibilityPolicy {
  LogVisibilityPolicy({this.developerMode = false});

  bool developerMode;
  bool get foldDuplicates => !developerMode;

  static const _ordinaryHiddenPatterns = <String>[
    '>>> [RPC]',                 // L12 RPC 跟踪
    '[扫描调试]',                // L25 设备扫描调试
    '[只读]',                    // L31 只读抑制
    '[WOA_DEBUG]',               // L38 启动调试
    '[nemu_ipc DEBUG]',          // L43 nemu 调试截图
    '识别结果:',                  // L50 任务识别结果
    '[预筛放行]',                // L50 任务识别结果
    'click 使用',                 // L67 原始点击流水
    'click 已发送',               // L67 原始点击流水
    'swipe ',                     // L67 原始滑动流水
    '换机场：塔台状态已清零',        // L75 换机场状态重置
    '已跨 0 点',                  // L90 跨日统计落盘
    '保存统计数据失败',             // L90 跨日统计落盘
    '[OCR双跑]',                  // OCR 双跑对账汇总（开发者诊断）
  ];

  bool shouldShow(String text) {
    if (developerMode) return true;
    for (final pattern in _ordinaryHiddenPatterns) {
      if (text.contains(pattern)) return false;
    }
    return true;
  }
}

class EngineState {
  EngineState({
    this.running = false,
    this.paused = false,
    this.device,
    this.alive = false,
    this.exitCode,
    this.proto,
    this.pid,
    this.launcherPid,
    this.jobObject,
    this.configPath,
    this.lastError,
    this.logPath,
  });
  bool running;
  bool paused;
  String? device;
  bool alive;
  int? exitCode;
  String? proto;
  int? pid;
  int? launcherPid;
  String? jobObject;
  String? configPath;
  String? lastError;
  String? logPath;

  /// 引擎当前认到的机场三字码（主界面徽章）。null = 还没认出来 / 没装 OCR。
  String? airport;

  /// 引擎报过几次切档。**只数事件、不存 bool**：bool 一旦为真就分不出"这次是新的"
  /// 还是"上次那次的余温"，界面会反复重载配置、反复弹 toast。
  int airportSwitches = 0;

  /// 一条 state 通知里带了哪个字段就更新哪个。
  ///
  /// 原来这里按 `kind` 二选一，于是「running 通知里捎带过来的 paused」会被直接丢掉：
  /// 停止时引擎把 paused 清了，界面却不知道，于是暂停→停止→再启动之后按钮上还写着
  /// "继续"，而引擎其实一直在跑。字段自带真值，就别再靠 kind 猜该更新谁。
  void applyNotification(Map<String, Object?> p) {
    if (p.containsKey('running')) running = p['running'] == true;
    if (p.containsKey('paused')) paused = p['paused'] == true;
    if (p.containsKey('airport')) airport = p['airport'] as String?;
    if (p['switched'] == true) airportSwitches++;
  }
}

/// 引擎客户端：spawn 桥，走 stdio 上的 JSON-RPC。
///
/// 三条实测约束决定了这里的写法：
///  1. 引擎的 print() 会污染协议流 —— 桥侧已用线程本地缓冲整行入队解决（torn=0）
///  2. 背压会憋停 bot —— 桥侧有界队列丢最旧，所以这里绝不能因为"读得慢"而反压
///  3. 必须能区分"引擎死了"和"UI 卡了" —— 退出码 + stderr + engine_died 三路收口
class EngineClient {
  EngineClient({this.pythonPath, this.bridgePath, this.instance = 1});

  final String? pythonPath;
  final String? bridgePath;
  final int instance;

  final LogVisibilityPolicy logVisibility = LogVisibilityPolicy();

  void setDeveloperMode(bool enabled) {
    logVisibility.developerMode = enabled;
  }

  static const expectedProto = '1.0';

  Process? _proc;
  // 显式存住写端：Windows 上 Dart 的进程 stdin 是一层包装，只靠 p.stdin 现取现用
  // 时它的生命周期挂在包装对象上。查"桥在 bot.start 后约 2 秒收到 stdin 真 EOF"
  // 这条线索时，先排除掉包装对象被回收、底层句柄跟着关闭的可能。
  IOSink? _stdin;
  // 指令走 127.0.0.1 上的 socket，日志与回包仍走 stdout。
  // 原因：实测 Dart 作为父进程会在子进程跑起来后若干秒关掉 stdin 的写端，桥读到
  // EOF 就按"没人再发指令"干净退出（退出码 0、界面上没有任何死因）。同一条管道
  // 换成 Python 当父进程不复现 —— stdio 句柄的生死不归我们管，所以把发指令这一路
  // 挪出来。桥那边只绑 127.0.0.1、只接一个连接、首行校验一次性 token。
  Socket? _cmd;
  int _cmdPort = 0;
  String _cmdToken = '';
  // 命令通道饿死（2026-10-24 trace 事件）时写进去的字节到不了桥，请求清一色超时。
  // 连续两次超时就把旧连接销毁并重连 —— 桥侧鉴权后仍保持监听，重连是常规路径。
  int _cmdTimeoutStreak = 0;
  // 重连不许要求 _cmd 非空：2026-10-25 14:4x 实测，_cmd 一旦因 add() 抛异常被置空，
  // stdin 兜底又是死的（Dart 父进程几秒后就关了写端），旧条件让界面永久失聪。
  bool _cmdReconnecting = false;

  /// 普通请求的默认超时。25s 是真机口径；用例里改小才等得起。
  Duration defaultBudget = const Duration(seconds: 25);

  void _connectCmd(Object? port, Object? token) {
    final p = port is int ? port : 0;
    final t = token is String ? token : '';
    if (p <= 0 || t.isEmpty) {
      _push('桥没给命令通道端口，指令只能走 stdin', 'highlight');
      return;
    }
    _cmdPort = p;
    _cmdToken = t;
    unawaited(Socket.connect(InternetAddress.loopbackIPv4, p).then((s) {
      _cmd = s;
      _cmdReconnecting = false;
      _cmdTimeoutStreak = 0;
      s.setOption(SocketOption.tcpNoDelay, true);
      // 必须真的订阅（空函数就行）：listen(null) 会把订阅停在暂停态，
      // Windows 上 Dart 的 socket 一暂停就不再 servicing 写队列 ——
      // 症状是 token 那行发出去了、之后的指令全都不到，请求清一色 25s 超时。
      // 回调用身份比对：主动销毁旧连接重连时，旧 socket 的 onDone 还会 firing，
      // 无条件置空会把刚接上的新连接一起抹掉。
      s.listen((_) {}, onDone: () {
        if (!identical(_cmd, s)) return;
        _cmd = null;
        _push('命令通道被对端关闭，退回 stdin', 'highlight');
      }, onError: (Object e) {
        if (!identical(_cmd, s)) return;
        _cmd = null;
        _push('命令通道出错，退回 stdin：$e', 'error');
      });
      s.add(utf8.encode('$t\n'));
      unawaited(s.flush().catchError((Object _) {}));
      _push('命令通道已连接 127.0.0.1:$p', 'success');
    }, onError: (Object e) {
      _cmdReconnecting = false;
      _push('命令通道连接失败，退回 stdin：$e', 'error');
    }));
  }
  final Map<int, Completer<Map<String, Object?>>> _pending = {};
  int _nextId = 1;
  final _logCtl = StreamController<LogLine>.broadcast();
  final _stateCtl = StreamController<EngineState>.broadcast();
  final ring = LogRing(5000);
  final state = EngineState();
  String? _lastText;
  DateTime _lastAt = DateTime.fromMillisecondsSinceEpoch(0);
  int _dupCount = 0;
  final List<String> stderrTail = [];

  Stream<LogLine> get logs => _logCtl.stream;
  Stream<EngineState> get states => _stateCtl.stream;
  bool get alive => _proc != null;

  /// 可搬迁的路径解析：显式参数 > 环境变量 > exe 同目录的打包布局 > 开发机默认值。
  /// 打包布局（GitHub Action 产出的就是这么摆的）：
  ///   <包根>\woa_better.exe、runtime\python.exe、bridge\bridge.py、engine\、models\
  /// 抽成纯函数是为了能在 app/test 里直接钉住优先级，不用起引擎。
  static String resolveEnginePath({
    String? explicit,
    required String envValue,
    required String exeDir,
    required String bundledRelative,
    required String fallback,
    required bool Function(String) fileExists,
  }) {
    if (explicit != null && explicit.isNotEmpty) return explicit;
    final env = envValue.trim();
    if (env.isNotEmpty) return env;
    if (exeDir.isEmpty) return fallback;
    final bundled = '$exeDir\\$bundledRelative';
    return fileExists(bundled) ? bundled : fallback;
  }

  static String workDirOf(String bridgePath) =>
      Directory(File(bridgePath).parent.path).parent.path;

  /// 后端全量日志的落点。显式 WOA_LOG_FILE 优先，否则按桥的数据目录派生。
  static String? resolveEngineLogPath(
    Map<String, String> environment, {
    required DateTime now,
    required int pid,
  }) {
    String clean(String key) => (environment[key] ?? '').trim();
    final explicit = clean('WOA_LOG_FILE');
    if (explicit.isNotEmpty) return explicit;
    final sep = Platform.pathSeparator;
    final dataDir = clean('WOA_DATA_DIR');
    final appData = clean('APPDATA');
    final String base;
    if (dataDir.isNotEmpty) {
      base = dataDir;
    } else if (appData.isNotEmpty) {
      base = '$appData${sep}Better_WOA';
    } else {
      return null;
    }
    String two(int n) => n.toString().padLeft(2, '0');
    final stamp = '${now.year}${two(now.month)}${two(now.day)}-'
        '${two(now.hour)}${two(now.minute)}${two(now.second)}';
    return '$base${sep}logs${sep}engine-$stamp-$pid.log';
  }

  static Map<String, String> withFullLogEnvironment(
    Map<String, String> environment,
    String? logPath,
  ) {
    if (logPath == null || logPath.isEmpty) return environment;
    return {
      ...environment,
      'WOA_LOG_FILE': logPath,
      'WOA_LOG_RAW': '1',
    };
  }

  String get _exeDir {
    try {
      return File(Platform.resolvedExecutable).parent.path;
    } catch (_) {
      return '';
    }
  }

  String get _py => EngineClient.resolveEnginePath(
        explicit: pythonPath,
        envValue: Platform.environment['WOA_PYTHON'] ?? '',
        exeDir: _exeDir,
        bundledRelative: 'runtime\\python.exe',
        fallback: 'E:\\Better_WOA\\Better_WOA\\.venv\\Scripts\\python.exe',
        fileExists: (p) => File(p).existsSync(),
      );

  String get _bridge => EngineClient.resolveEnginePath(
        explicit: bridgePath,
        envValue: Platform.environment['WOA_BRIDGE'] ?? '',
        exeDir: _exeDir,
        bundledRelative: 'bridge\\bridge.py',
        fallback: 'E:\\Better_WOA\\Better_WOA\\bridge\\bridge.py',
        fileExists: (p) => File(p).existsSync(),
      );

  String get _workDir => EngineClient.workDirOf(_bridge);

  /// 用 venv 自己的 python.exe。
  ///
  /// 试过绕开 uv 建 venv 时那个"跳板"解释器、直接按 pyvenv.cfg 的 home 起
  /// `D:\Python\Python312\python.exe` 并设 `__PYVENV_LAUNCHER__`：`sys.prefix` 与
  /// import adbutils/cv2 都正常，但真到 `from main_adb import WoaBot` 时卡在
  /// numpy 的 `_multiarray_umath.pyd` 加载里出不来 —— 因为进程的**应用目录**变成了
  /// D:\Python\Python312，numpy/OpenBLAS 那批依赖 DLL 不再按 venv 里的位置解析。
  /// 跳板的两个副作用现在都不致命了：指令走 socket（不再依赖 stdin 句柄的生死），
  /// 死亡判定改看 stdout 关闭（不再拿跳板的退出码当引擎死了）。
  Future<void> start() async {
    if (_proc != null) return;
    final py = _py;
    if (!File(py).existsSync()) {
      _push('引擎 venv 不存在: $py', 'error');
      state.lastError = 'venv missing';
      emitState();
      return;
    }
    final logPath = resolveEngineLogPath(
      Platform.environment,
      now: DateTime.now(),
      pid: pid,
    );
    if (logPath != null) {
      state.logPath = logPath;
      Directory(File(logPath).parent.path).createSync(recursive: true);
    }
    final environment = withFullLogEnvironment({
      'PYTHONIOENCODING': 'utf-8',
      'PYTHONUNBUFFERED': '1',
      'WOA_INSTANCE': '$instance',
      'WOA_EXE_PATH': Platform.resolvedExecutable,
      // 桥靠这个号自查父进程是否还在。Job Object 管不到这个方向（它只保证
      // "我死后我的子孙一起死"），管道 EOF 也等不到 —— 桥派生的子进程继承了
      // stdin 读端，父进程死了读端仍被占着。实测强杀 UI 会留下孤儿引擎。
      'WOA_UI_PID': '$pid',
      if (Directory('$_exeDir\\models\\ppocrv4_onnx').existsSync())
        'WOA_MODEL_DIR': '$_exeDir\\models\\ppocrv4_onnx',
    }, logPath);
    final p = await Process.start(py, ['-X', 'utf8', _bridge],
        environment: environment, workingDirectory: _workDir);
    _proc = p;
    _stdin = p.stdin;
    state.pid = p.pid;

    // 单独一只解码器，避免 utf8.decoder 在块边界把中文截断成乱码
    final reader = _FrameReader();
    p.stdout.transform(utf8.decoder).cast<String>().listen((chunk) {
      for (final line in reader.push(chunk)) {
        _onLine(line);
      }
    }, onError: (Object e) => _push('stdout 读错 $e', 'error'), onDone: _onEngineGone);

    p.stderr.transform(utf8.decoder).cast<String>().listen((chunk) {
      for (final l in const LineSplitter().convert(chunk)) {
        stderrTail.add(l);
        if (stderrTail.length > 200) stderrTail.removeAt(0);
        _push('stderr: $l', 'error');
      }
    });

    unawaited(p.stdin.done.then((_) {
      _push('stdin 写端已关闭 —— 桥收不到任何指令了', 'highlight');
    }, onError: (Object e) {
      _push('stdin 写端出错：$e', 'error');
    }));

    unawaited(p.exitCode.then((code) {
      // 退出码**不能**当死亡信号：venv 跳板可能先于真桥退出，届时引擎还在正常跑、
      // 界面却会凭空转红。这里只记码，死讯交给 stdout 关闭（_onEngineGone）。
      state.exitCode = code;
      _push('启动器进程退出，退出码 $code（引擎生死以 stdout 是否关闭为准）', 'highlight');
    }));

    final h = await request('hello');
    state.proto = h?['proto'] as String?;
    state.jobObject = h?['job_object'] as String?;
    state.configPath = h?['config_path'] as String?;
    // 状态栏那枚 chip 的初值。等切档事件才亮的话，"一直待在同一个机场"这个
    // 最常见的正常状态就永远不显示机场。
    state.airport = h?['airport'] as String?;
    if (state.proto != expectedProto) {
      _push('协议版本不匹配：桥 ${state.proto}，前端 $expectedProto', 'error');
    }
    state.alive = true;
    emitState();
  }

  /// 引擎真的走了的唯一可靠信号：它的 stdout 被关闭。
  /// 跳板的退出码会先到（甚至可能永远不来），stdin 写端也会被 Dart 自己关掉，
  /// 两个都拿来判生死都出过误判 —— 状态栏明明转红，日志却还在滚。
  void _onEngineGone() {
    if (!state.alive && _proc == null) return;
    _proc = null;
    _stdin = null;
    _cmd = null;
    state.alive = false;
    state.running = false;
    _push('引擎已退出（stdout 关闭），退出码 ${state.exitCode ?? '未报到'}',
        state.exitCode == null || state.exitCode == 0 ? 'highlight' : 'error');
    for (final c in _pending.values) {
      if (!c.isCompleted) c.completeError(StateError('engine exited'));
    }
    _pending.clear();
    emitState();
  }

  void _sendLine(String line, IOSink stdinFallback) {
    final s = _cmd;
    if (s != null) {
      // Socket 同时是 Stream 和 Sink：_connectCmd 里订阅过读端之后，
      // 某些时刻 add() 会抛 "StreamSink is bound to a stream"（集成测试实测到）。
      // 这个异常以前会一路逃出 request() → 逃出 _flushConfig() → 被 Timer 的
      // 区吞掉，于是"界面改了、盘写了、引擎没动、界面上一个字都没有"。
      // 现在：退回 stdin，并且把这件事写在日志里。
      try {
        s.add(utf8.encode('$line\n'));
        unawaited(s.flush().catchError((Object e) {
          _push('命令通道写入失败：$e', 'error');
        }));
        return;
      } catch (e) {
        _cmd = null;
        _push('命令通道不可用（$e），退回 stdin 发送', 'error');
      }
    }
    stdinFallback.writeln(line);
  }

  /// 冷启动第一条 device.connect 会连带把引擎 import 完（实测 32 秒），所以超时
  /// 必须能按方法给：一律 25 秒会把"慢"误报成"卡死"。
  static const _slowMethods = {
    // 桥在报 engine_ready 之前会先在主线程上把引擎 import 完（冷启动实测 30 秒+），
    // 所以第一条 hello 就得给足时间，否则"慢"会被报成"卡死"。
    'hello': Duration(seconds: 120),
    'device.connect': Duration(seconds: 120),
    'bot.start': Duration(seconds: 120),
    'device.scan': Duration(seconds: 60),
  };

  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async {
    final p = _proc;
    final sink = _stdin;
    if (p == null || sink == null) {
      _push('未连接引擎，$method 未发出', 'error');
      return null;
    }
    final budget = _slowMethods[method] ?? defaultBudget;
    final id = _nextId++;
    final c = Completer<Map<String, Object?>>();
    _pending[id] = c;
    try {
      _sendLine(jsonEncode({
        'jsonrpc': '2.0', 'id': id, 'method': method, 'params': params ?? const {}
      }), sink);
    } catch (e) {
      // 发不出去就当场给调用方一个错误值，别留一个永远不完成的 Completer：
      // 调用方（比如 _flushConfig）一旦 await 到抛出的异常，它后面的分支全都不执行，
      // 用户看到的就是"点了没反应"。
      _pending.remove(id);
      _push('$method 发送失败：$e', 'error');
      return {'error': 'send failed: $e'};
    }
    return await c.future.timeout(budget, onTimeout: () {
      _pending.remove(id);
      _push('$method 超时 ${budget.inSeconds}s', 'error');
      _cmdTimeoutStreak++;
      // 连续两次超时 = 通道已经不通（写不进去或写进去到不了桥），而不是引擎慢：
      // 销毁旧连接、立刻重连。_cmd 为空也要重连 —— 走 stdin 那条兜底在 UI 拉起的
      // 形态里是死的（Dart 关写端），只有新 socket 能救回来。
      if (_cmdTimeoutStreak >= 2 && !_cmdReconnecting && _cmdPort > 0) {
        final dead = _cmd;
        _cmd = null;
        _cmdReconnecting = true;
        _push(dead != null
            ? '命令通道连续 2 次超时，销毁旧连接并重连'
            : '命令通道连续 2 次超时且无活连接，重连命令通道', 'error');
        try {
          dead?.destroy();
        } catch (_) {}
        _connectCmd(_cmdPort, _cmdToken);
      }
      return {'error': 'timeout'};
    });
  }

  void _onLine(String line) {
    if (line.trim().isEmpty) return;
    Object? decoded;
    try {
      decoded = jsonDecode(line);
    } catch (_) {
      // 桥已保证整帧；真出现非 JSON 就原样进日志，不丢
      _push(line, 'normal');
      return;
    }
    if (decoded is! Map) {
      _push(line, 'normal');
      return;
    }
    final m = decoded.cast<String, Object?>();
    if (m.containsKey('id') && m['id'] is int) {
      final c = _pending.remove(m['id'] as int);
      if (c != null && !c.isCompleted) {
        _cmdTimeoutStreak = 0;
        final r = m['result'] ?? m['error'] ?? const <String, Object?>{};
        c.complete(r is Map ? r.cast<String, Object?>() : {'value': r});
      }
      return;
    }
    switch (m['method']) {
      case 'log':
        final p = (m['params'] as Map?)?.cast<String, Object?>();
        final text = '${p?['text'] ?? ''}';
        if (!logVisibility.shouldShow(text)) return;
        final now = DateTime.now();
        // 普通用户保留重复折叠；开发者模式显示完整流水。
        if (logVisibility.foldDuplicates &&
            text == _lastText &&
            now.difference(_lastAt).inMilliseconds < 5000) {
          _dupCount++;
          if (_dupCount > 5) {
            _lastAt = now;
            return;
          }
          if (_dupCount == 5) {
            _push('... (后续重复消息已折叠)', 'collapsed');
            _lastAt = now;
            return;
          }
        } else {
          _lastText = text;
          _dupCount = 0;
        }
        _lastAt = now;
        _push(text, classify(text));
        break;
      case 'state':
        final p = (m['params'] as Map?)?.cast<String, Object?>();
        if (p != null) state.applyNotification(p);
        emitState();
        break;
      case 'engine_ready':
        final p = (m['params'] as Map?)?.cast<String, Object?>();
        state.jobObject = p?['job_object'] as String?;
        state.configPath = p?['config_path'] as String?;
        _connectCmd(p?['cmd_port'], p?['cmd_token']);
        // uv 建的 venv 里 python.exe 是会再派生子解释器的启动器：Dart 拿到的 pid 是外层的。
        // 实测杀外层时内层一起死（不泄漏），但显示要用桥自报的号才对得上日志。
        if (p?['pid'] is int) state.launcherPid = state.pid;
        if (p?['pid'] is int) state.pid = p!['pid'] as int;
        _push('引擎就绪 pid=${p?['pid']} job=${p?['job_object']} '
            'config=${p?['config_exists'] == true ? '已存在' : '新建'}', 'success');
        emitState();
        break;
      case 'engine_error':
        final p = (m['params'] as Map?)?.cast<String, Object?>();
        state.lastError = '${p?['type']}: ${p?['message']}';
        _push('引擎异常 [${p?['where'] ?? p?['method']}] ${p?['type']}: ${p?['message']}', 'error');
        final tb = p?['traceback'];
        if (tb is String) {
          for (final l in tb.split('\n')) {
            _push('  $l', 'error');
          }
        }
        emitState();
        break;
      case 'engine_died':
        final p = (m['params'] as Map?)?.cast<String, Object?>();
        _push('引擎自报退出：${p?['reason']}', 'highlight');
        break;
      case 'protocol_error':
        _push('协议错误 ${m['params']}', 'error');
        break;
      default:
        _push(line, 'normal');
    }
  }

  /// 把当前 state 广播给订阅者 —— 桥的每条通知最后都汇到这里。公开它只为了测试
  /// 能模拟一条通知（假引擎没有 stdout）。
  ///
  /// dispose 关掉控制器之后，stdout 的 onDone 还会再来一次；那时 add 会抛
  /// "Bad state: Cannot add new events after calling close"，把测试收尾和真实
  /// 退出都变成噪音。生死判定本身要照常做。
  void emitState() {
    if (!_stateCtl.isClosed) _stateCtl.add(state);
  }

  void _push(String text, String kind) {
    final l = LogLine(text, kind, DateTime.now());
    ring.add(l);
    if (!_logCtl.isClosed) _logCtl.add(l);
  }

  /// 给 UI 侧自己插一条进日志面板。
  /// 用途：像"这次改动到底有没有送到引擎"这种判定，不许只在代码里默默分叉 ——
  /// 界面必须说出来。config.apply 失效那次就是因为三个 return 都是静默的，
  /// 用户只能看到"改了没反应"，谁也分不清是没发、被拒、还是引擎没收到。
  void note(String text) => _push(text, 'highlight');

  /// 复刻 Tk 版 redirector.write 的着色规则（gui_launcher.py:616-631）
  static String classify(String s) {
    if (s.contains('[统计]')) return 'stats';
    if (s.contains('╔') || s.contains('╚') || s.contains('║')) return 'sponsor';
    if (s.contains('[版本更新]')) return 'update';
    if (s.contains('⚠️') || s.contains('警告') || s.contains('注意') || s.contains('跳过') || s.contains('超时')) {
      return 'highlight';
    }
    if (s.contains('✅') || s.contains('成功') || s.contains('恢复') || s.contains('通过')) return 'success';
    if (s.contains('🛑') || s.contains('❌') || s.contains('错误') || s.contains('失败') || s.contains('严重') || s.contains('卡死')) {
      return 'error';
    }
    if (s.contains('[模式]') || s.contains('触控方案') || s.contains('截图方案') || s.contains('触控:') || s.contains('截图:')) {
      return 'method';
    }
    return 'normal';
  }

  Future<void> stop() async {
    final s = _cmd;
    _cmd = null;
    if (s != null) {
      // 读端订阅过的 Socket 调 close() 会抛 "StreamSink is bound to a stream"，
      // 而且这条是从 tearDown / 关窗口那条路上来的 —— 一抛就把后面的 kill() 跳过，
      // 桥进程反而留了下来。destroy() 是为此准备的：立刻断开，不等 flush。
      s.destroy();
    }
    _proc?.kill();
    _proc = null;
    _stdin = null;
  }

  void dispose() {
    _logCtl.close();
    _stateCtl.close();
  }
}

/// 跨块边界的行拼接。utf8.decoder 已保证字符完整，这里只保证行完整。
class _FrameReader {
  final List<String> _buf = [];
  Iterable<String> push(String chunk) {
    final parts = chunk.split('\n');
    parts[0] = (_buf.isEmpty ? '' : _buf.join()) + parts[0];
    _buf
      ..clear()
      ..add(parts.last);
    return parts.take(parts.length - 1).where((l) => l.trim().isNotEmpty);
  }
}

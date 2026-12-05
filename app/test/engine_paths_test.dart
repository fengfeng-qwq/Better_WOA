import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/protocol/engine_client.dart';

/// 打包后 exe 换台机器也要能找到 runtime/python.exe 与 bridge/bridge.py，
/// 所以优先级固定成：显式参数 > 环境变量 > exe 同目录 > 开发机默认值。
void main() {
  group('resolveEnginePath', () {
    String resolve({
      String? explicit,
      String env = '',
      String exeDir = r'D:\pkg',
      bool bundledExists = true,
    }) =>
        EngineClient.resolveEnginePath(
          explicit: explicit,
          envValue: env,
          exeDir: exeDir,
          bundledRelative: r'runtime\python.exe',
          fallback: r'E:\dev\.venv\Scripts\python.exe',
          fileExists: (p) =>
              bundledExists && p == '$exeDir\\runtime\\python.exe',
        );

    test('显式参数最优先，哪怕文件不存在（让 start() 去报错，别悄悄换一个）', () {
      expect(resolve(explicit: r'C:\x\python.exe', env: r'D:\e\python.exe'),
          r'C:\x\python.exe');
    });

    test('环境变量其次', () {
      expect(resolve(env: r'D:\e\python.exe'), r'D:\e\python.exe');
    });

    test('没有覆盖时用 exe 同目录的打包布局', () {
      expect(resolve(), r'D:\pkg\runtime\python.exe');
    });

    test('打包布局不存在才落回开发机默认值', () {
      expect(resolve(bundledExists: false),
          r'E:\dev\.venv\Scripts\python.exe');
    });

    test('拿不到 exe 目录时不能拼出相对路径', () {
      expect(resolve(exeDir: ''), r'E:\dev\.venv\Scripts\python.exe');
    });

    test('空的显式参数与空白环境变量都按“没给”处理', () {
      expect(resolve(explicit: '', env: '   '), r'D:\pkg\runtime\python.exe');
    });
  });

  test('workDirOf 取 bridge 的上一级（包根/仓库根）', () {
    expect(EngineClient.workDirOf(r'D:\pkg\bridge\bridge.py'), r'D:\pkg');
    expect(
        EngineClient.workDirOf(
            r'E:\Better_WOA\Better_WOA\bridge\bridge.py'),
        r'E:\Better_WOA\Better_WOA');
  });

  group('resolveEngineLogPath', () {
    final now = DateTime(2026, 11, 29, 12, 34, 56);

    test('显式 WOA_LOG_FILE 优先', () {
      expect(
        EngineClient.resolveEngineLogPath(
          {'WOA_LOG_FILE': r'D:\logs\custom.log', 'APPDATA': r'C:\Users\x'},
          now: now,
          pid: 123,
        ),
        r'D:\logs\custom.log',
      );
    });

    test('WOA_DATA_DIR 决定日志目录', () {
      final sep = Platform.pathSeparator;
      expect(
        EngineClient.resolveEngineLogPath(
          {'WOA_DATA_DIR': r'E:\sandbox'},
          now: now,
          pid: 123,
        ),
        'E:${sep}sandbox${sep}logs${sep}engine-20261129-123456-123.log',
      );
    });

    test('默认落在 APPDATA/Better_WOA/logs', () {
      final sep = Platform.pathSeparator;
      expect(
        EngineClient.resolveEngineLogPath(
          {'APPDATA': r'C:\Users\x\AppData\Roaming'},
          now: now,
          pid: 123,
        ),
        'C:${sep}Users${sep}x${sep}AppData${sep}Roaming${sep}Better_WOA'
        '${sep}logs${sep}engine-20261129-123456-123.log',
      );
    });

    test('没有可用数据目录时不伪造路径', () {
      expect(EngineClient.resolveEngineLogPath({}, now: now, pid: 123), isNull);
    });
  });

  test('全量日志环境强制原文并保留其他变量', () {
    final env = EngineClient.withFullLogEnvironment(
      {'WOA_LOG_RAW': '0', 'WOA_INSTANCE': '2'},
      r'E:\logs\engine.log',
    );
    expect(env['WOA_LOG_FILE'], r'E:\logs\engine.log');
    expect(env['WOA_LOG_RAW'], '1');
    expect(env['WOA_INSTANCE'], '2');
    expect(EngineClient.withFullLogEnvironment({}, null), isEmpty);
  });
}

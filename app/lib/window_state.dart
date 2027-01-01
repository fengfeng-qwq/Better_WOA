/// 记住窗口大小与位置：无记录时默认紧凑尺寸 + 屏幕居中，用户改过就按上次的来。
library;

import 'dart:convert';
import 'dart:io';

import 'package:flutter/services.dart';

class WindowStateStore {
  WindowStateStore({this.filePath});

  final String? filePath;

  /// 无记录时的默认尺寸：宽度比原 1180×780 窄 100、高度 700 兼顾紧凑与下方留白。
  static const Size defaultSize = Size(1080, 700);
  static const Size minimumSize = Size(880, 560);

  static String? resolveDefaultPath() {
    if (Platform.environment.containsKey('FLUTTER_TEST')) return null;
    final appData = Platform.environment['APPDATA'];
    if (appData == null || appData.isEmpty) return null;
    return '$appData\\Better_WOA\\window_state.json';
  }

  String? get _path => filePath ?? resolveDefaultPath();

  /// 读取已保存的外框 (x, y, w, h) 逻辑坐标；损坏/缺失返回 null。
  Future<Rect?> load() async {
    final p = _path;
    if (p == null) return null;
    try {
      final f = File(p);
      if (!await f.exists()) return null;
      final obj = jsonDecode(await f.readAsString());
      if (obj is! Map) return null;
      final x = (obj['x'] as num?)?.toDouble();
      final y = (obj['y'] as num?)?.toDouble();
      final w = (obj['width'] as num?)?.toDouble();
      final h = (obj['height'] as num?)?.toDouble();
      if (x == null || y == null || w == null || h == null) return null;
      if (!x.isFinite || !y.isFinite || !w.isFinite || !h.isFinite) return null;
      if (w < minimumSize.width || h < minimumSize.height || w > 7680 || h > 4320) {
        return null;
      }
      return Rect.fromLTWH(x, y, w, h);
    } catch (_) {
      return null;
    }
  }

  Future<void> save(Rect bounds) async {
    final p = _path;
    if (p == null) return;
    if (bounds.width < minimumSize.width || bounds.height < minimumSize.height) return;
    try {
      final f = File(p);
      await f.parent.create(recursive: true);
      final tmp = '$p.tmp';
      await File(tmp).writeAsString(jsonEncode({
        'x': double.parse(bounds.left.toStringAsFixed(1)),
        'y': double.parse(bounds.top.toStringAsFixed(1)),
        'width': double.parse(bounds.width.toStringAsFixed(1)),
        'height': double.parse(bounds.height.toStringAsFixed(1)),
      }));
      await File(tmp).rename(p);
    } catch (_) {
      // 保存失败不影响主流程；下次启动用上一次成功的记录或默认居中。
    }
  }
}

/// 从 screen_retriever（window_manager 自带插件通道）拿各屏幕可视工作区（逻辑坐标）。
/// 直接走 MethodChannel 而不 import 未在 pubspec 声明的传递依赖；拿不到时给常见默认工作区。
Future<List<Rect>> loadScreenAreas() async {
  const ch = MethodChannel('dev.leanflutter.plugins/screen_retriever');
  try {
    final res = await ch.invokeMethod<dynamic>('getAllDisplays');
    final out = <Rect>[];
    if (res is Map && res['displays'] is List) {
      for (final d in res['displays'] as List) {
        if (d is! Map) continue;
        final vp = d['visiblePosition'] as Map? ?? d['position'] as Map?;
        final vs = d['visibleSize'] as Map? ?? d['size'] as Map?;
        if (vp == null || vs == null) continue;
        final x = ((vp['dx'] ?? vp['x']) as num?)?.toDouble();
        final y = ((vp['dy'] ?? vp['y']) as num?)?.toDouble();
        final w = (vs['width'] as num?)?.toDouble();
        final h = (vs['height'] as num?)?.toDouble();
        if (x != null && y != null && w != null && h != null && w > 200 && h > 200) {
          out.add(Rect.fromLTWH(x, y, w, h));
        }
      }
    }
    if (out.isNotEmpty) return out;
  } catch (_) {
    // 插件不可用时走下面的兜底
  }
  return const [Rect.fromLTWH(0, 0, 1920, 1040)];
}

/// 把已保存的窗口外框夹到当前显示器可视工作区内；不在任何屏幕附近则居中。
Rect clampBoundsToVisible(Rect saved, List<Rect> screenAreas, Size defaultSize) {
  for (final area in screenAreas) {
    if (area.overlaps(Rect.fromCenter(center: saved.center, width: 120, height: 120))) {
      double w = saved.width.clamp(defaultSize.width * 0.6, area.width);
      double h = saved.height.clamp(defaultSize.height * 0.6, area.height);
      double x = saved.left.clamp(area.left, area.right - w);
      double y = saved.top.clamp(area.top, area.bottom - h);
      return Rect.fromLTWH(x, y, w, h);
    }
  }
  final area = screenAreas.isNotEmpty
      ? screenAreas.first
      : const Rect.fromLTWH(0, 0, 1920, 1040);
  final w = defaultSize.width < area.width ? defaultSize.width : area.width;
  final h = defaultSize.height < area.height ? defaultSize.height : area.height;
  return Rect.fromLTWH(
      area.left + (area.width - w) / 2, area.top + (area.height - h) / 2, w, h);
}

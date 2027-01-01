import 'dart:io';
import 'dart:ui';

import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/window_state.dart';

void main() {
  late Directory tmpDir;

  setUp(() {
    tmpDir = Directory.systemTemp.createTempSync('woa_win_state_');
  });

  tearDown(() {
    if (tmpDir.existsSync()) tmpDir.deleteSync(recursive: true);
  });

  test('无记录时 load 返回 null，默认尺寸为紧凑 1080x700', () async {
    final store = WindowStateStore(filePath: '${tmpDir.path}/none.json');
    expect(await store.load(), isNull);
    expect(WindowStateStore.defaultSize, const Size(1080, 700));
  });

  test('保存后能按原位置和大小读回（用户改过就按上次的）', () async {
    final path = '${tmpDir.path}/win.json';
    final store = WindowStateStore(filePath: path);
    const rect = Rect.fromLTWH(345.2, 120.4, 1364.6, 873.1);
    await store.save(rect);
    final loaded = await store.load();
    expect(loaded, isNotNull);
    expect(loaded!.left, closeTo(rect.left, 0.1));
    expect(loaded.top, closeTo(rect.top, 0.1));
    expect(loaded.width, closeTo(rect.width, 0.1));
    expect(loaded.height, closeTo(rect.height, 0.1));
  });

  test('损坏 JSON / 小于最小尺寸的脏记录不还原，回退默认', () async {
    final path = '${tmpDir.path}/bad.json';
    await File(path).writeAsString('{not json');
    expect(await WindowStateStore(filePath: path).load(), isNull);

    await File(path).writeAsString('{"x":0,"y":0,"width":200,"height":300}');
    expect(await WindowStateStore(filePath: path).load(), isNull);

    await WindowStateStore(filePath: path)
        .save(const Rect.fromLTWH(10, 10, 200, 200));
    expect(await WindowStateStore(filePath: path).load(), isNull);
  });

  test('位置还在屏幕内时保持原位置；挪出屏幕外时拉回屏幕内', () {
    const areas = [Rect.fromLTWH(0, 0, 1920, 1040)];
    final kept = clampBoundsToVisible(
        const Rect.fromLTWH(300, 120, 1300, 800), areas, WindowStateStore.defaultSize);
    expect(kept, const Rect.fromLTWH(300, 120, 1300, 800));

    final pulled = clampBoundsToVisible(
        const Rect.fromLTWH(4000, 3000, 1300, 800), areas, WindowStateStore.defaultSize);
    expect(areas.first.contains(pulled.center), isTrue);
    expect(areas.first.left <= pulled.left && pulled.right <= areas.first.right, isTrue);
    expect(areas.first.top <= pulled.top && pulled.bottom <= areas.first.bottom, isTrue);
  });
}

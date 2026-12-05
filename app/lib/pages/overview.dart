/// 总览页：设备卡片、启停、本场统计与实时输出
part of '../main.dart';

class Overview extends StatelessWidget {
  const Overview({super.key, required this.model});
  final AppModel model;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final e = model.engine;
    final s = model.stats;
    final rawTower = s['tower'];
    final tower = rawTower is Map ? rawTower.cast<String, Object?>() : null;
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 16, 20, 12),
      child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Expanded(
            flex: 5,
            child: ListView(children: [
              Text(kTermOverview, style: Theme.of(context).textTheme.headlineSmall),
              const SizedBox(height: 14),
              Card.outlined(
                child: Padding(
                    padding: const EdgeInsets.all(16),
                    child: Column(children: [
                      Align(
                          alignment: Alignment.centerLeft,
                          child: Text(kOverviewDevice,
                              style: tx(context, (t) => t.bodySmall,
                                  color: cs.onSurfaceVariant))),
                      const SizedBox(height: 8),
                      Row(children: [
                        Expanded(
                            child: DropdownButton<String>(
                          isExpanded: true,
                          value: model.devices.contains(model.selectedDevice)
                              ? model.selectedDevice
                              : null,
                          hint: Text(model.devices.isEmpty
                              ? kOverviewDeviceHintEmpty
                              : kOverviewDeviceHint),
                          items: [
                            for (final s in model.devices)
                              DropdownMenuItem(value: s, child: Text(s)),
                          ],
                          onChanged: model.connect,
                        )),
                        const SizedBox(width: 8),
                        OutlinedButton.icon(
                            onPressed: model.scan,
                            icon: const Icon(Icons.refresh, size: 16),
                            label: const Text(kBtnScan)),
                      ]),
                      const SizedBox(height: 12),
                      Align(
                          alignment: Alignment.centerLeft,
                          child: Wrap(spacing: 8, children: [
                            FilledButton.icon(
                                onPressed: e.state.running ? null : model.start,
                                icon: const Icon(Icons.play_arrow, size: 18),
                                label: const Text(kBtnStart)),
                            FilledButton.tonalIcon(
                                onPressed: e.state.running ? model.stop : null,
                                icon: const Icon(Icons.stop, size: 18),
                                label: const Text(kBtnStop)),
                            OutlinedButton.icon(
                                // 只有真在跑才允许暂停/继续 —— 对齐 Tk：start_bot 才把
                                // 按钮设 normal，stop_bot 又设回 disabled（gui_launcher.py:5495/5573）。
                                // 原来门的是 alive（桥活着），于是引擎没启动时这枚按钮也亮着，
                                // 点下去只是把界面的暂停态翻了一下。
                                onPressed: e.state.running ? model.togglePause : null,
                                icon: const Icon(Icons.pause, size: 18),
                                label: Text(e.state.paused ? kBtnResume : kBtnPause)),
                            OutlinedButton.icon(
                                key: const ValueKey('quick-config'),
                                // 抽屉开在页面这一层的 Scaffold 上（见 Shell），
                                // 所以拉出来不会盖住标题栏和底部状态栏。
                                onPressed: () => Scaffold.of(context).openEndDrawer(),
                                icon: const Icon(Icons.tune, size: 18),
                                label: const Text(kTermQuickSettings)),
                          ])),
                    ])),
              ),
              const SizedBox(height: 14),
              Text(kOverviewSessionStats,
                  style: tx(context, (t) => t.bodySmall,
                      color: cs.onSurfaceVariant)),
              const SizedBox(height: 8),
              Row(children: [
                Expanded(child: _stat(context, kStatRuntime, '${s['runtime'] ?? '—'}')),
                const SizedBox(width: 10),
                Expanded(child: _stat(context, kStatApproach, '${s['approach'] ?? 0}')),
                const SizedBox(width: 10),
                Expanded(child: _stat(context, kStatDepart, '${s['depart'] ?? 0}')),
              ]),
              const SizedBox(height: 10),
              Row(children: [
                Expanded(
                    child: _stat(context, kStatStandStaff,
                        '${s['stand_count'] ?? 0} / ${s['stand_staff'] ?? 0}')),
                const SizedBox(width: 10),
                Expanded(
                    child: _stat(context, kStatRunState,
                        e.state.running ? kStateRunning : (e.state.alive ? kStateStandby : kStateDisconnected),
                        accent: e.state.running)),
              ]),
              const SizedBox(height: 10),
              Row(children: [
                Expanded(
                    child: _stat(context, kStatTower,
                        towerStatusText(tower,
                            running: e.state.alive && e.state.running,
                            paused: e.state.paused))),
                const SizedBox(width: 10),
                Expanded(
                    child: Tooltip(
                        message: e.state.configPath ?? '—',
                        child: _stat(context, kStatConfigFile,
                            model.configSourceLabel(e.state.airport)))),
              ]),
              const SizedBox(height: 10),
              Row(children: [
                Expanded(child: _stat(context, kStatTotalOps, _totalOps(s))),
                const SizedBox(width: 10),
                Expanded(child: _stat(context, kStatLoopEfficiency, _efficiency(s))),
                const SizedBox(width: 10),
                Expanded(child: _stat(context, kStatDataSource, '${s['source'] ?? '—'}')),
              ]),
              if (e.state.lastError != null) ...[
                const SizedBox(height: 12),
                Container(
                    width: double.infinity,
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                        color: cs.errorContainer.withValues(alpha: .35),
                        borderRadius: BorderRadius.circular(8)),
                    child: Text('引擎异常：${e.state.lastError}',
                        style: tx(context, (t) => t.bodyMedium,
                            color: cs.onErrorContainer))),
              ],
            ])),
        const SizedBox(width: 18),
        Expanded(
            flex: 4,
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              SizedBox(
                  height: 30,
                  child: Row(children: [
                    Text(kOverviewLiveOutput,
                        style: tx(context, (t) => t.bodySmall,
                            color: cs.onSurfaceVariant)),
                    const Spacer(),
                    Text('${e.ring.length}/${e.ring.cap}',
                        style: tx(context, (t) => t.labelSmall,
                            color: cs.onSurfaceVariant)),
                  ])),
              Expanded(child: LogView(model: model, compact: true)),
            ])),
      ]),
    );
  }

  /// 口径照抄 gui_launcher.py:1711：总操作数 = 进场 + 离场 + 机位处理数，
  /// 循环效率 = 总操作数 / 已跑小时数，不足一小时显示 —
  static String _totalOps(Map<String, Object?> s) {
    final a = (s['approach'] as num?)?.toInt() ?? 0;
    final d = (s['depart'] as num?)?.toInt() ?? 0;
    final sc = (s['stand_count'] as num?)?.toInt() ?? 0;
    return '${a + d + sc} 次';
  }

  static String _efficiency(Map<String, Object?> s) {
    final a = (s['approach'] as num?)?.toInt() ?? 0;
    final d = (s['depart'] as num?)?.toInt() ?? 0;
    final rt = '${s['runtime'] ?? ''}';
    final mm = RegExp(r'(\d+)分').firstMatch(rt);
    final hh = RegExp(r'(\d+)小时').firstMatch(rt);
    final hours = (hh != null ? double.parse(hh.group(1)!) : 0) +
        (mm != null ? double.parse(mm.group(1)!) / 60 : 0);
    if (hours <= 0) return '—';
    return '${((a + d) / hours).toStringAsFixed(1)} 次/h';
  }

  Widget _stat(BuildContext context, String label, String value, {bool accent = false}) {
    final cs = Theme.of(context).colorScheme;
    return Card.outlined(
      child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(label,
                style: tx(context, (t) => t.labelSmall,
                    color: cs.onSurfaceVariant)),
            const SizedBox(height: 4),
            Text(value,
                style: tx(context, (t) => t.titleMedium,
                    color: accent ? cs.primary : null)),
          ])),
    );
  }
}

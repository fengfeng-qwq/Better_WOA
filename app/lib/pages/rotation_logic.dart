/// 轮转页左栏：计划清单、表头、空态、时间轴与设置行
part of '../../main.dart';

mixin _RotationPagePlanView on State<RotationPage>, _RotationPageCore,
    _RotationPageDetail {
  // ── 左：计划列表 ──
  Widget _planList(BuildContext context, ColorScheme cs, int usable, int total,
      Map<String, Object?>? st) {
    final paused = st != null ? st['paused'] == true : m.engine.state.paused;
    final idx = st?['index'] as int?;
    // 引擎的 index 数的是**能用的段**，界面里可能夹着还没填码的行。直接拿 i == idx
    // 比会把当前段标错行（空行在前时尤其明显），所以先做一次 引擎序号→界面行号 的映射。
    final validRows = <int>[
      for (var i = 0; i < _rows.length; i++)
        if (_RotationPageCore._ok(_codeOf(_rows[i]))) i
    ];
    final curRow = (idx != null && idx >= 0 && idx < validRows.length)
        ? validRows[idx]
        : null;
    final nextRow = (idx != null && validRows.length >= 2)
        ? validRows[(idx + 1) % validRows.length]
        : null;
    // ReorderableListView 自己就是左栏的滚动容器。外面再套一层 ListView 会把拖动
    // 手势抢走（实测拖手柄不触发 onReorder），所以页头/时间轴都塞进它的 header/footer。
    return ReorderableListView.builder(
        padding: const EdgeInsets.fromLTRB(16, 12, 12, 20),
        buildDefaultDragHandles: false,
        itemCount: _rows.length,
        onReorderItem: _reorderItem,
        // 代理只给阴影，底色与圆角全部交给行自己那层 Material：两层都画底色时，
        // 代理的 PhysicalShape 会按自己的 shape 再铺一层填充，与行的圆角不同心，
        // 底边圆角下面就多出一小块直角（实测三层 Material 叠加）。
        // 不能用 MaterialType.transparency —— 它走 ClipPath 分支，阴影会一起丢掉。
        proxyDecorator: (child, _i, _a) => Material(
            color: Colors.transparent,
            elevation: 4,
            borderRadius: BorderRadius.circular(8),
            child: child),
        header: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          _statusLine(context, cs, st, paused),
          const SizedBox(height: 10),
          _planHeader(context, cs, usable, total),
          if (_rows.isEmpty) _emptyPlan(context, cs),
          const SizedBox(height: 4),
        ]),
        footer: usable >= 2
            ? Padding(
                padding: const EdgeInsets.fromLTRB(4, 10, 4, 0),
                child: _timeline(context, cs, curRow))
            : null,
        itemBuilder: (context, i) =>
            _segTile(context, cs, i, curRow, nextRow));
  }

  Widget _planHeader(
      BuildContext context, ColorScheme cs, int usable, int total) {
    return Padding(
        padding: const EdgeInsets.fromLTRB(4, 0, 4, 2),
        child: Row(children: [
          Text(kRotationPlanTitle, style: tx(context, (t) => t.titleSmall)),
          const SizedBox(width: 8),
          Expanded(
              child: Text('$usable 段 · $total 分钟',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: tx(context, (t) => t.labelSmall,
                      color: cs.onSurfaceVariant))),
          IconButton.filledTonal(
              key: const ValueKey('rot-add'),
              onPressed: _addRow,
              tooltip: kTermAddSegment,
              visualDensity: VisualDensity.compact,
              icon: const Icon(Icons.add, size: 18)),
        ]));
  }

  Widget _emptyPlan(BuildContext context, ColorScheme cs) {
    return Padding(
        padding: const EdgeInsets.fromLTRB(0, 4, 4, 4),
        child: Card.outlined(
            margin: EdgeInsets.zero,
            child: Padding(
                padding: const EdgeInsets.fromLTRB(14, 16, 14, 16),
                child: Text(kRotationEmptyList,
                    style: tx(context, (t) => t.bodySmall,
                        color: cs.onSurfaceVariant)))));
  }

  /// 一轮的时间轴：每段宽度按分钟数分配。只画形状对的行，和引擎真正会转的那张表一致。
  Widget _timeline(BuildContext context, ColorScheme cs, int? curRow) {
    final valid = <int>[
      for (var i = 0; i < _rows.length; i++)
        if (_RotationPageCore._ok(_codeOf(_rows[i]))) i
    ];
    return Column(
        key: const ValueKey('rot-timeline'),
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(children: [
            Text(kRotationTimeline,
                style: tx(context, (t) => t.labelSmall,
                    color: cs.onSurfaceVariant)),
            const Spacer(),
            Text(kRotationByMinutesRatio,
                style: tx(context, (t) => t.labelSmall,
                    color: cs.onSurfaceVariant)),
          ]),
          const SizedBox(height: 6),
          ClipRRect(
              borderRadius: BorderRadius.circular(4),
              child: SizedBox(
                  height: 10,
                  child: Row(children: [
                    for (var k = 0; k < valid.length; k++)
                      Expanded(
                          flex: _rows[valid[k]].minutes,
                          child: Tooltip(
                              message: '${_codeOf(_rows[valid[k]])} · '
                                  '${termMinutes(_rows[valid[k]].minutes)}',
                              child: Container(
                                  key: ValueKey('rot-tl-$k'),
                                  margin: EdgeInsets.only(
                                      right: k == valid.length - 1 ? 0 : 2),
                                  color: valid[k] == curRow
                                      ? cs.primary
                                      : valid[k] == _sel
                                          ? cs.primaryContainer
                                          : cs.surfaceContainerHighest)))
                  ]))),
          const SizedBox(height: 6),
          Text(
              curRow == null
                  ? '选中第 ${_sel + 1} 段'
                  : '现在在第 ${curRow + 1} 段'
                      '${_sel == curRow ? '' : ' · 选中第 ${_sel + 1} 段'}',
              style: tx(context, (t) => t.labelSmall,
                  color: cs.onSurfaceVariant)),
        ]);
  }


}

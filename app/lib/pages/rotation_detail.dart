/// 轮转页右栏：段详情卡与各段编辑行
part of '../../main.dart';

mixin _RotationPageDetail on State<RotationPage>, _RotationPageCore {
  Widget _segTile(BuildContext context, ColorScheme cs, int i, int? curIdx,
      int? nextIdx) {
    final r = _rows[i];
    final code = _codeOf(r);
    final bad = code.isNotEmpty && !_RotationPageCore._ok(code);
    final selected = i == _sel;
    final here = i == curIdx;
    final next = i == nextIdx && !here;
    final note = r.noteC.text.trim();
    // MD3：secondaryContainer 上的内容要用 onSecondaryContainer，不能继续用 onSurface /
    // onSurfaceVariant。选中行一旦换底色，文字角色也得跟着换。
    final fg = selected ? cs.onSecondaryContainer : cs.onSurface;
    final muted = selected
        ? cs.onSecondaryContainer.withValues(alpha: 0.72)
        : cs.onSurfaceVariant;
    return Padding(
        key: ValueKey(r),
        padding: const EdgeInsets.only(bottom: 6),
        child: Material(
            color: selected ? cs.secondaryContainer : cs.surfaceContainerLowest,
            borderRadius: BorderRadius.circular(8),
            child: InkWell(
                key: ValueKey('rot-row-$i'),
                borderRadius: BorderRadius.circular(8),
                onTap: () => setState(() => _sel = i),
                child: Container(
                    padding: const EdgeInsets.fromLTRB(2, 7, 8, 7),
                    decoration: BoxDecoration(
                        borderRadius: BorderRadius.circular(8),
                        border: Border.all(
                            color:
                                selected ? Colors.transparent : cs.outlineVariant)),
                    child: Row(children: [
                      ReorderableDragStartListener(
                          index: i,
                          child: Tooltip(
                              message: kRotationDragToSort,
                              child: Padding(
                                  padding: const EdgeInsets.all(4),
                                  child: Icon(Icons.drag_indicator,
                                      key: ValueKey('rot-drag-$i'),
                                      size: 18,
                                      color: muted
                                          .withValues(alpha: 0.75))))),
                      const SizedBox(width: 2),
                      SizedBox(
                          width: 18,
                          child: Text('${i + 1}',
                              textAlign: TextAlign.center,
                              style: tx(context, (t) => t.labelSmall,
                                  color: muted))),
                      const SizedBox(width: 8),
                      Container(
                          width: 8,
                          height: 8,
                          decoration: BoxDecoration(
                              shape: BoxShape.circle,
                              color: here
                                  ? cs.primary
                                  : next
                                      ? cs.tertiary
                                      : selected
                                          ? cs.onSecondaryContainer
                                              .withValues(alpha: 0.38)
                                          : cs.outlineVariant)),
                      const SizedBox(width: 10),
                      Expanded(
                          child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                            Row(children: [
                              Flexible(
                                  child: Text(
                                      code.isEmpty ? kTermCodeMissing : code,
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: tx(context, (t) => t.titleSmall,
                                          mono: true,
                                          color: bad
                                              ? (selected
                                                  ? cs.onSecondaryContainer
                                                  : cs.error)
                                              : code.isEmpty
                                                  ? muted
                                                  : fg))),
                              if (here) ...[
                                const SizedBox(width: 8),
                                Text(kRotationCurrent,
                                    style: tx(context, (t) => t.labelSmall,
                                        color: selected
                                            ? cs.onSecondaryContainer
                                            : cs.primary)),
                              ] else if (next) ...[
                                const SizedBox(width: 8),
                                Text(kRotationNextSegment,
                                    style: tx(context, (t) => t.labelSmall,
                                        color: selected
                                            ? cs.onSecondaryContainer
                                            : cs.tertiary)),
                              ],
                            ]),
                            if (note.isNotEmpty)
                              Text(note,
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: tx(context, (t) => t.labelSmall,
                                      color: muted)),
                          ])),
                      const SizedBox(width: 8),
                      Text(termMinutes(r.minutes),
                          style: tx(context, (t) => t.labelMedium,
                              color: muted)),
                      Icon(Icons.chevron_right,
                          size: 18,
                          color: muted.withValues(alpha: 0.55)),
                    ])))));
  }

  // ── 右：选中段的详情 ──
  Widget _detail(BuildContext context, ColorScheme cs, int usable, int total) {
    if (_rows.isEmpty) {
      return ListView(padding: const EdgeInsets.fromLTRB(16, 12, 20, 20), children: [
        Card.outlined(
            margin: EdgeInsets.zero,
            child: Padding(
                padding:
                    const EdgeInsets.symmetric(vertical: 44, horizontal: 20),
                child: Column(children: [
                  Container(
                      width: 56,
                      height: 56,
                      alignment: Alignment.center,
                      decoration: BoxDecoration(
                          shape: BoxShape.circle,
                          color: cs.secondaryContainer),
                      child: Icon(Icons.playlist_add,
                          size: 26, color: cs.onSecondaryContainer)),
                  const SizedBox(height: 14),
                  Text(kRotationNoSegments, style: tx(context, (t) => t.titleSmall)),
                  const SizedBox(height: 6),
                  Text(kRotationEditorEmpty,
                      textAlign: TextAlign.center,
                      style: tx(context, (t) => t.bodySmall,
                          color: cs.onSurfaceVariant)),
                  const SizedBox(height: 16),
                  // 关着的时候整页是 IgnorePointer：CTA 留在那儿只会是个点不动的死按钮，
                  // 不如直接说清要先开哪个开关。
                  if (m.get('airport_rotation_enabled') == true)
                    FilledButton.tonalIcon(
                        key: const ValueKey('rot-add-empty'),
                        onPressed: _addRow,
                        icon: const Icon(Icons.playlist_add, size: 16),
                        label: const Text(kTermAddSegment))
                  else
                    Text(kRotationEditorDisabledHint,
                        textAlign: TextAlign.center,
                        style: tx(context, (t) => t.labelSmall,
                            color: cs.onSurfaceVariant)),
                ]))),
      ]);
    }
    final i = _sel.clamp(0, _rows.length - 1);
    final r = _rows[i];
    final code = _codeOf(r);
    final bad = code.isNotEmpty && !_RotationPageCore._ok(code);
    return ListView(padding: const EdgeInsets.fromLTRB(16, 12, 20, 20), children: [
      Card.outlined(
          margin: EdgeInsets.zero,
          child: Padding(
              padding: const EdgeInsets.fromLTRB(14, 8, 14, 14),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  Container(
                      width: 30,
                      height: 30,
                      alignment: Alignment.center,
                      decoration: BoxDecoration(
                          shape: BoxShape.circle,
                          color: cs.secondaryContainer),
                      child: Text('${i + 1}',
                          style: tx(context, (t) => t.labelLarge,
                              color: cs.onSecondaryContainer))),
                  const SizedBox(width: 10),
                  Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(code.isEmpty ? kTermCodeMissing : code,
                        style: tx(context, (t) => t.titleMedium,
                            mono: true,
                            color: bad ? cs.error : null)),
                    Text('第 ${i + 1} 段 · 共 $usable 段 · 一轮 $total 分钟',
                        style: tx(context, (t) => t.labelSmall,
                            color: cs.onSurfaceVariant)),
                  ]),
                  const Spacer(),
                  IconButton(
                      key: ValueKey('rot-up-$i'),
                      icon: const Icon(Icons.arrow_upward, size: 18),
                      tooltip: kTermMoveUp,
                      visualDensity: VisualDensity.compact,
                      onPressed: i == 0 ? null : () => _move(i, i - 1)),
                  IconButton(
                      key: ValueKey('rot-down-$i'),
                      icon: const Icon(Icons.arrow_downward, size: 18),
                      tooltip: kTermMoveDown,
                      visualDensity: VisualDensity.compact,
                      onPressed: i == _rows.length - 1 ? null : () => _move(i, i + 1)),
                  IconButton(
                      key: ValueKey('rot-del-$i'),
                      icon: const Icon(Icons.delete_outline, size: 18),
                      tooltip: kRotationDeleteSegment,
                      visualDensity: VisualDensity.compact,
                      onPressed: () => _deleteRow(i)),
                ]),
                const SizedBox(height: 4),
                _settingTile(context, cs,
                    icon: Icons.flight_takeoff,
                    title: kRotationCodeField,
                    caption: kRotationCodeHint,
                    control: SizedBox(
                        width: 110,
                        child: TextField(
                            key: ValueKey('rot-code-$i'),
                            controller: r.codeC,
                            focusNode: r.codeF,
                            maxLength: 3,
                            textAlign: TextAlign.center,
                            textCapitalization: TextCapitalization.characters,
                            style: tx(context, (t) => t.bodyMedium, mono: true),
                            decoration: m3OutlinedInput(cs,
                                    errorText: bad ? kRotationCodeError : null)
                                .copyWith(counterText: '', hintText: kRotationCodeExample),
                            inputFormatters: [
                              FilteringTextInputFormatter.allow(RegExp(r'[A-Za-z]'))
                            ],
                            onChanged: (_) => setState(() {}),
                            onSubmitted: (_) {
                              setState(() => r.codeC.text = code);
                              _push();
                            }))),
                Divider(
                    height: 1,
                    indent: 48,
                    color: cs.outlineVariant.withValues(alpha: 0.6)),
                _settingTile(context, cs,
                    icon: Icons.schedule,
                    title: kRotationDurationField,
                    caption: kRotationDurationHint,
                    control: Row(mainAxisSize: MainAxisSize.min, children: [
                      SizedBox(
                          key: ValueKey('rot-min-$i'),
                          width: 84,
                          child: _IntBox(
                              value: r.minutes,
                              min: 5,
                              max: 1440,
                              onChanged: (v) {
                                r.minutes = v;
                                _push();
                              })),
                      const SizedBox(width: 6),
                      Text(kRouteBackMinutesUnit,
                          style: tx(context, (t) => t.bodySmall,
                              color: cs.onSurfaceVariant)),
                    ])),
                Padding(
                    padding: const EdgeInsets.fromLTRB(48, 0, 0, 4),
                    child: SliderTheme(
                      data: SliderTheme.of(context).copyWith(
                          showValueIndicator: ShowValueIndicator.never),
                      child: Slider(
                          // 5..1440 与引擎 MIN_MINUTES/MAX_MINUTES 同一条；松手才提交。
                          // 滑条只画到 240，更长的段靠右边的数字框 —— value 也要按 240 夹，
                          // 否则 1440 会直接踩中 Slider 的 value<=max 断言。
                          value: r.minutes.toDouble().clamp(5, 240),
                          min: 5,
                          max: 240,
                          divisions: 47,
                          label: termMinutes(r.minutes),
                          onChanged: (v) =>
                              setState(() => r.minutes = v.round()),
                          onChangeEnd: (_) => _push()),
                    )),
                Divider(
                    height: 1,
                    indent: 48,
                    color: cs.outlineVariant.withValues(alpha: 0.6)),
                _settingTile(context, cs,
                    icon: Icons.edit_note,
                    title: kRotationNoteField,
                    caption: kRotationNoteHint,
                    control: SizedBox(
                        width: 260,
                        child: TextField(
                            key: ValueKey('rot-note-$i'),
                            controller: r.noteC,
                            focusNode: r.noteF,
                            style: tx(context, (t) => t.bodySmall),
                            decoration: m3OutlinedInput(cs)
                                .copyWith(hintText: kRotationNoteExample),
                            onSubmitted: (_) {
                              setState(() {});
                              _push();
                            }))),
              ]))),
    ]);
  }

  /// 详情里的一行：圆形图标 + 标题/说明 + 右侧控件（照 BGI 的 CardControl 骨架）。
  Widget _settingTile(BuildContext context, ColorScheme cs,
      {required IconData icon,
      required String title,
      required String caption,
      required Widget control}) {
    return Padding(
        padding: const EdgeInsets.symmetric(vertical: 12),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Container(
              width: 36,
              height: 36,
              alignment: Alignment.center,
              decoration: BoxDecoration(
                  shape: BoxShape.circle, color: cs.secondaryContainer),
              child: Icon(icon, size: 18, color: cs.onSecondaryContainer)),
          const SizedBox(width: 12),
          Expanded(
              child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                const SizedBox(height: 2),
                Text(title, style: tx(context, (t) => t.labelLarge)),
                const SizedBox(height: 2),
                Text(caption,
                    style: tx(context, (t) => t.labelSmall,
                        color: cs.onSurfaceVariant)),
              ])),
          const SizedBox(width: 12),
          control,
        ]));
  }

}

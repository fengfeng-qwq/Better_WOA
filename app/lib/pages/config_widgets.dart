/// 配置页字段行的具体渲染：整数、区间、枚举、配色种子、映射选择器
part of '../../main.dart';

mixin _ConfigPageFieldRows on State<ConfigPage>, _ConfigPageCore {
  /// 统一的"标签 │ 控件"骨架。标签宽度全窗口一个值，右端才排得齐。
  Widget _labeledColumn(CfgField f, ColorScheme cs, List<Widget> controls,
      {bool descriptionInControl = false}) {
    final description = f.desc.isEmpty
        ? null
        : Text(f.desc,
            style: tx(context, (t) => t.bodySmall,
                color: cs.onSurfaceVariant));
    return Padding(
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(crossAxisAlignment: CrossAxisAlignment.center, children: [
            SizedBox(
                width: 176,
                child: Text(f.label, style: tx(context, (t) => t.bodyMedium))),
            Expanded(
                child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                  ...controls,
                  if (descriptionInControl && description != null)
                    Padding(
                        padding: const EdgeInsets.only(top: 4),
                        child: description),
                ])),
          ]),
          if (!descriptionInControl && description != null)
            Padding(
                padding: const EdgeInsets.only(top: 4),
                child: description),
        ]));
  }

  Widget _intRow(
      CfgField f, int value, ValueChanged<int>? set, ColorScheme cs) {
    final lo = f.min.round(), hi = f.max.round();
    final apply = set;
    // 拖动中显示本地临时值，松手之后回到 config 里的值
    final shown = (_drag[f.key] ?? value).clamp(lo, hi);
    if (f.asDialog) {
      // 整行只留一个当前值，点开才填：给"设一次就不碰"的项腾出横向空间
      return _labeledColumn(f, cs, [
        Align(
            alignment: Alignment.centerLeft,
            child: OutlinedButton(
                key: ValueKey('dialog:${f.key}'),
                onPressed: apply == null
                    ? null
                    : () async {
                        final nv = await showDialog<int>(
                            context: context,
                            builder: (_) => _NumberDialog(
                                title: f.label,
                                value: value,
                                min: lo,
                                max: hi,
                                unit: f.unit));
                        if (!mounted || nv == null || nv == value) return;
                        apply(nv);
                      },
                child: Text('$value${f.unit.isEmpty ? '' : ' ${f.unit}'}'))),
      ]);
    }
    // 只有"整除且格数不多"才给滑条：不整除的话吸附会落在非整步长的点上，
    // 格数太多又拖不准 —— 那种一律只给数字框。
    final divisions = (hi - lo) ~/ f.step;
    final showSlider = (hi - lo) % f.step == 0 &&
        divisions >= 1 &&
        divisions <= sliderMaxDivisions;
    return _labeledColumn(f, cs, [
      Row(children: [
        if (showSlider)
          Expanded(
              child: Slider(
                  key: ValueKey('slider:${f.key}'),
                  min: lo.toDouble(),
                  max: hi.toDouble(),
                  // 关键：给了 divisions 才会吸附到整数格。原来没给，是连续滑条 ——
                  // 拇指停在哪儿都不确定，读数却显示取整后的值，两者永远对不上。
                  divisions: divisions,
                  label: '${shown}',
                  value: shown.toDouble(),
                  // 拖动只改本地值，松手才落进 config（见 _drag）
                  onChanged:
                      apply == null ? null : (x) => setState(() => _drag[f.key] = x.round()),
                  onChangeEnd: apply == null
                      ? null
                      : (x) {
                          setState(() => _drag.remove(f.key));
                          apply(x.round());
                        }))
        else
          const Spacer(),
        _IntBox(
            key: ValueKey('int:${f.key}'),
            value: value, min: lo, max: hi, onChanged: apply),
        SizedBox(
            width: _ConfigPageCore._unitCol,
            child: Text(f.unit,
                textAlign: TextAlign.left,
                style:
                    tx(context, (t) => t.bodySmall, color: cs.onSurfaceVariant))),
      ]),
      // 字段自己写了 desc 就不再补这句范围提示，否则同一行下面会出现两句话
      // 说的是一回事（"范围 1–120 分钟" + "范围 1–120 分钟，直接在框里填"）。
      if (!showSlider && f.desc.isEmpty)
        Text('范围 $lo–$hi ${f.unit}，直接在框里填',
            style: tx(context, (t) => t.bodySmall, color: cs.onSurfaceVariant)),
    ]);
  }

  /// 成对区间用一根双端滑条：从结构上不可能拖出 min>max，
  /// 也不用像原来那样在两个独立滑条之间手动对齐。
  Widget _rangeRow(CfgField f, Object? v, AppModel m, ColorScheme cs,
      {bool locked = false}) {
    final lo = f.min.round(), hi = f.max.round();
    final a = _ConfigPageCore._asInt(v, f);
    final b = _ConfigPageCore._asInt(_valKey(m, f.maxKey), f);
    final low = a < b ? a : b, high = a < b ? b : a;
    final rv = _dragRange[f.key] ??
        RangeValues(low.clamp(lo, hi).toDouble(), high.clamp(lo, hi).toDouble());
    final divisions = (hi - lo) ~/ f.step;
    final showSlider = (hi - lo) % f.step == 0 &&
        divisions >= 1 &&
        divisions <= sliderMaxDivisions;
    return _labeledColumn(f, cs, [
      Row(children: [
        if (showSlider)
          Expanded(
              child: RangeSlider(
                  key: ValueKey('range:${f.key}'),
                  min: lo.toDouble(),
                  max: hi.toDouble(),
                  divisions: divisions,
                  labels: RangeLabels('${rv.start.round()}', '${rv.end.round()}'),
                  values: rv,
                  // 同单端滑条：拖动只改本地值，松手才一次写两个键
                  onChanged: locked
                      ? null
                      : (r) => setState(() => _dragRange[f.key] = r),
                  onChangeEnd: locked
                      ? null
                      : (r) {
                          setState(() => _dragRange.remove(f.key));
                          _set(m, f.key, r.start.round());
                          _set(m, f.maxKey, r.end.round());
                        }))
        else
          const Spacer(),
        _IntBox(
            key: ValueKey('int:${f.key}'),
            value: low, min: lo, max: hi,
            onChanged: locked ? null : (x) => _set(m, f.key, x)),
        Padding(
            padding: const EdgeInsets.symmetric(horizontal: 6),
            child: Text('–', style: tx(context, (t) => t.bodySmall))),
        _IntBox(
            key: ValueKey('int:${f.maxKey}'),
            value: high, min: lo, max: hi,
            onChanged: locked ? null : (x) => _set(m, f.maxKey, x)),
        SizedBox(
            width: _ConfigPageCore._unitCol,
            child: Text(f.unit,
                textAlign: TextAlign.left,
                style:
                    tx(context, (t) => t.bodySmall, color: cs.onSurfaceVariant))),
      ]),
      if (!showSlider)
        Text('范围 $lo–$hi ${f.unit}：两个框分别填下限和上限，左端不会超过右端',
            style: tx(context, (t) => t.bodySmall, color: cs.onSurfaceVariant)),
    ]);
  }

  Widget _enumRow(CfgField f, Object? v, AppModel m, ColorScheme cs,
      {bool locked = false}) {
    final raw = '${v ?? ''}';
    final known = f.options.containsKey(raw);
    final dflt = f.options.containsKey('${f.def}')
        ? '${f.def}'
        : f.options.keys.first;
    return _labeledColumn(f, cs, [
      DropdownButtonFormField<String>(
          key: ValueKey('enum:${f.key}'),
          initialValue: known ? raw : dflt,
          isDense: false,
          isExpanded: true,
          borderRadius: BorderRadius.circular(4),
          style: tx(context, (t) => t.bodyMedium),
          decoration: m3SettingsInput(cs),
          items: [
            // 存了个白名单外的值时不悄悄改写：原样列出来让人看见
            if (!known && raw.isNotEmpty)
              DropdownMenuItem(value: raw, child: Text('（未识别）$raw')),
            for (final e in f.options.entries)
              DropdownMenuItem(value: e.key, child: Text(e.value)),
          ],
          onChanged: locked
              ? null
              : (x) {
                  if (x == null) return;
                  // 候选键是数字的（thinking_mode 的 '0'..'3'）必须存回 int：
                  // 基座读它是 `cur = config.get("thinking_mode", 0); if 0 <= cur <= 3`
                  // （gui_launcher.py:5069-5070），存成字符串会让 Tk 设置页一打开就抛
                  // TypeError —— 两边共用同一份 config.json，不能按这边的类型写。
                  _set(m, f.key, int.tryParse(x) ?? x);
                }),
    ], descriptionInControl: true);
  }

  Widget _seedRow(CfgField f, AppModel m, ColorScheme cs,
      {bool locked = false}) {
    final name = seedNameFor(m.get('ui_seed')) ?? m.seedName;
    return _labeledColumn(f, cs, [
      Wrap(spacing: 8, runSpacing: 6, children: [
        for (final e in seedPalette.entries)
          ChoiceChip(
            selected: e.key == name,
            onSelected: locked
                ? null
                : (_) {
                    m.seedName = e.key;
                    m.setField('ui_seed', seedToStored(e.value));
                  },
            avatar: CircleAvatar(backgroundColor: Color(e.value), radius: 6),
            label: Text(e.key),
          ),
      ]),
    ]);
  }

  /// category_selection / modules 存的是 {key: bool}，与原程序同构：
  /// 缺键按 false 处理（bot/config.py:99 用的就是 .get(key, False)）
  Widget _mapPicker(CfgField f, AppModel m, ColorScheme cs,
      Map<String, String> options,
      {bool locked = false}) {
    final cur = (_valKey(m, f.key) as Map?)?.cast<String, Object?>() ?? {};
    final on = options.entries
        .where((e) => cur[e.key] == true)
        .map((e) => e.key)
        .toSet();
    return Padding(
        padding: const EdgeInsets.symmetric(vertical: 6),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(f.label, style: tx(context, (t) => t.bodyMedium)),
          const SizedBox(height: 6),
          Wrap(spacing: 8, runSpacing: 6, children: [
            for (final e in options.entries)
              FilterChip(
                selected: on.contains(e.key),
                onSelected: locked
                    ? null
                    : (v) {
                        final next = Map<String, Object?>.from(cur);
                        next[e.key] = v;
                        _set(m, f.key, next);
                      },
                // 不再塞 CircleAvatar 当选中点：标签本身带 🟢  这类圆形 emoji，
                // 并排就出现两个圆点，而且灰点与选中色差别太小看不出来。
                // 状态交给 FilterChip 自带的对勾 + 容器变色。
                showCheckmark: true,
                label: Text(e.value),
              ),
          ]),
          if (on.isEmpty && cur.isEmpty)
            Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(kConfigModuleAllFalse,
                    style: tx(context, (t) => t.bodySmall,
                        color: cs.onSurfaceVariant))),
        ]));
  }

}

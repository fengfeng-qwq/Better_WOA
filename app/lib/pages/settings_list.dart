/// 设置子页的列表化字段行与编辑弹窗。
/// 外观页仍走 ThemeSettingsPage，不经过这一套。
part of '../main.dart';

mixin _ConfigPageSettingsRows on State<ConfigPage>, _ConfigPageCore {
  Widget _settingsField(CfgField f, AppModel m, ColorScheme cs,
      {required bool locked}) {
    final v = _val(f, m);
    switch (f.kind) {
      case Kind.bool:
        return SwitchListTile(
            key: ValueKey('switch:${f.key}'),
            dense: true,
            visualDensity: const VisualDensity(vertical: -2),
            contentPadding: const EdgeInsets.symmetric(horizontal: 16),
            title: Text(f.label, style: tx(context, (t) => t.bodyMedium)),
            subtitle: f.desc.isEmpty
                ? null
                : Text(f.desc,
                    style: tx(context, (t) => t.bodySmall,
                        color: cs.onSurfaceVariant)),
            value: v == true,
            onChanged: locked ? null : (x) => _set(m, f.key, x));
      case Kind.strv:
        return _settingsTextRow(f, m, cs, locked: locked);
      case Kind.enumv:
        return _settingsEnumRow(f, m, cs, locked: locked);
      case Kind.intv:
        return _settingsIntRow(f, m, cs, locked: locked);
      case Kind.rangepair:
        return _settingsRangeRow(f, m, cs, locked: locked);
      default:
        return _field(f, m, cs, locked: locked);
    }
  }

  Widget _settingsCompactRow({
    required Key key,
    required String label,
    String? subtitle,
    bool monoSubtitle = false,
    required Widget trailing,
    required bool locked,
    VoidCallback? onTap,
  }) {
    return InkWell(
        key: key,
        onTap: locked ? null : onTap,
        child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 9),
            child: Row(children: [
              Expanded(
                  child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisSize: MainAxisSize.min,
                      children: [
                    Text(label,
                        style: tx(context, (t) => t.bodyMedium).copyWith(
                            color: locked
                                ? Theme.of(context)
                                    .colorScheme
                                    .onSurface
                                    .withValues(alpha: .38)
                                : null)),
                    if (subtitle != null && subtitle.isNotEmpty) ...[
                      const SizedBox(height: 2),
                      Text(subtitle,
                          style: tx(context, (t) => t.bodySmall,
                              mono: monoSubtitle,
                              color: Theme.of(context)
                                  .colorScheme
                                  .onSurfaceVariant)),
                    ],
                  ])),
              const SizedBox(width: 12),
              trailing,
            ])));
  }

  Widget _settingsTextRow(CfgField f, AppModel m, ColorScheme cs,
      {required bool locked}) {
    final raw = '${_val(f, m) ?? ''}';
    final shown = raw.isEmpty ? (f.hint.isEmpty ? '未设置' : f.hint) : raw;
    return _settingsCompactRow(
        key: ValueKey('settings-field:${f.key}'),
        label: f.label,
        subtitle: shown,
        monoSubtitle: raw.isNotEmpty,
        trailing: Icon(Icons.edit_outlined,
            size: 20,
            color: locked ? cs.onSurface.withValues(alpha: .38) : cs.primary),
        locked: locked,
        onTap: () => _editTextSetting(f, m));
  }

  Future<void> _editTextSetting(CfgField f, AppModel m) async {
    final value = await showDialog<String>(
        context: context,
        builder: (_) => _TextSettingDialog(
              title: f.label,
              initialValue: '${_val(f, m) ?? ''}',
              hint: f.hint,
            ));
    if (value != null && mounted) _set(m, f.key, value);
  }

  Widget _settingsEnumRow(CfgField f, AppModel m, ColorScheme cs,
      {required bool locked}) {
    final raw = '${_val(f, m) ?? ''}';
    final known = f.options.containsKey(raw);
    final current = known ? raw : '${f.def}';
    final label = f.options[current] ?? raw;
    return _settingsCompactRow(
        key: ValueKey('settings-field:${f.key}'),
        label: f.label,
        subtitle: f.desc,
        trailing: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 190),
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              Flexible(
                  child: Text(label,
                      overflow: TextOverflow.ellipsis,
                      style: tx(context, (t) => t.bodyMedium,
                          color: cs.onSurfaceVariant))),
              Icon(Icons.arrow_drop_down,
                  color: locked
                      ? cs.onSurface.withValues(alpha: .38)
                      : cs.onSurfaceVariant),
            ])),
        locked: locked,
        onTap: () => _chooseEnumSetting(f, m, raw, known));
  }

  Future<void> _chooseEnumSetting(
      CfgField f, AppModel m, String raw, bool known) async {
    final selected = await showDialog<String>(
        context: context,
        builder: (ctx) {
          String? group = known ? raw : '${f.def}';
          return StatefulBuilder(
              builder: (ctx, setState) => AlertDialog(
                    constraints: settingsDialogConstraints(ctx,
                        preferred: 420, minWidth: 320),
                    title: Text(f.label),
                    content: SingleChildScrollView(
                        child: RadioGroup<String>(
                            groupValue: group,
                            onChanged: (v) => setState(() => group = v),
                            child: Column(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                              if (!known && raw.isNotEmpty)
                                RadioListTile<String>(
                                    value: raw,
                                    title: Text('（未识别）$raw')),
                              for (final e in f.options.entries)
                                RadioListTile<String>(
                                    value: e.key,
                                    title: Text(e.value)),
                            ]))),
                    actions: [
                      TextButton(
                          onPressed: () => Navigator.of(ctx).pop(),
                          child: const Text(kTermCancel)),
                      FilledButton(
                          onPressed: () => Navigator.of(ctx).pop(group),
                          child: const Text('确定')),
                    ],
                  ));
        });
    if (selected != null && mounted) {
      _set(m, f.key, int.tryParse(selected) ?? selected);
    }
  }

  Widget _settingsIntRow(CfgField f, AppModel m, ColorScheme cs,
      {required bool locked}) {
    final value = _ConfigPageCore._asInt(_val(f, m), f);
    return _settingsCompactRow(
        key: ValueKey('settings-field:${f.key}'),
        label: f.label,
        subtitle: f.desc,
        trailing: Text('$value${f.unit.isEmpty ? '' : ' ${f.unit}'}',
            style: tx(context, (t) => t.bodyMedium, color: cs.onSurfaceVariant)),
        locked: locked,
        onTap: () async {
                final nv = await showDialog<int>(
                    context: context,
                    builder: (_) => _NumberDialog(
                        title: f.label,
                        value: value,
                        min: f.min.round(),
                        max: f.max.round(),
                        unit: f.unit));
                if (nv != null && mounted) _set(m, f.key, nv);
              });
  }

  Widget _settingsRangeRow(CfgField f, AppModel m, ColorScheme cs,
      {required bool locked}) {
    final a = _ConfigPageCore._asInt(_val(f, m), f);
    final b = _ConfigPageCore._asInt(_valKey(m, f.maxKey), f);
    final low = a < b ? a : b;
    final high = a < b ? b : a;
    return _settingsCompactRow(
        key: ValueKey('settings-field:${f.key}'),
        label: f.label,
        subtitle: f.desc,
        trailing: Text('$low–$high${f.unit.isEmpty ? '' : ' ${f.unit}'}',
            style: tx(context, (t) => t.bodyMedium, color: cs.onSurfaceVariant)),
        locked: locked,
        onTap: () async {
                final nv = await showDialog<({int low, int high})>(
                    context: context,
                    builder: (_) => _RangeSettingDialog(
                        title: f.label,
                        low: low,
                        high: high,
                        min: f.min.round(),
                        max: f.max.round(),
                        unit: f.unit));
                if (nv != null && mounted) {
                  _set(m, f.key, nv.low);
                  _set(m, f.maxKey, nv.high);
                }
              });
  }
}

/// 路径 / 文本设置的编辑弹窗，控制器生命周期交给 Dialog 自己。
class _TextSettingDialog extends StatefulWidget {
  const _TextSettingDialog(
      {required this.title, required this.initialValue, required this.hint});
  final String title, initialValue, hint;

  @override
  State<_TextSettingDialog> createState() => _TextSettingDialogState();
}

class _TextSettingDialogState extends State<_TextSettingDialog> {
  late final TextEditingController _controller =
      TextEditingController(text: widget.initialValue);

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return AlertDialog(
        constraints: settingsDialogConstraints(context,
            preferred: 420, minWidth: 320),
        title: Text(widget.title),
        content: TextField(
          controller: _controller,
          autofocus: true,
          style: tx(context, (t) => t.bodyMedium, mono: true),
          decoration: m3SettingsInput(cs, hintText: widget.hint),
        ),
        actions: [
          TextButton(
              onPressed: () => Navigator.of(context).pop(),
              child: const Text(kTermCancel)),
          FilledButton(
              onPressed: () =>
                  Navigator.of(context).pop(_controller.text.trim()),
              child: const Text(kTermSave)),
        ]);
  }
}

/// 设置列表里的区间编辑弹窗；两个值都确认合法后才写回。
class _RangeSettingDialog extends StatefulWidget {
  const _RangeSettingDialog(
      {required this.title,
      required this.low,
      required this.high,
      required this.min,
      required this.max,
      required this.unit});
  final String title, unit;
  final int low, high, min, max;

  @override
  State<_RangeSettingDialog> createState() => _RangeSettingDialogState();
}

class _RangeSettingDialogState extends State<_RangeSettingDialog> {
  late final TextEditingController _low =
      TextEditingController(text: '${widget.low}');
  late final TextEditingController _high =
      TextEditingController(text: '${widget.high}');
  String? _err;

  @override
  void dispose() {
    _low.dispose();
    _high.dispose();
    super.dispose();
  }

  void _save() {
    final low = int.tryParse(_low.text.trim());
    final high = int.tryParse(_high.text.trim());
    if (low == null || high == null) {
      setState(() => _err = '请输入整数');
      return;
    }
    if (low > high) {
      setState(() => _err = '下限不能大于上限');
      return;
    }
    Navigator.of(context).pop((
      low: low.clamp(widget.min, widget.max),
      high: high.clamp(widget.min, widget.max),
    ));
  }

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return AlertDialog(
        constraints: settingsDialogConstraints(context,
            preferred: 420, minWidth: 360),
        title: Text(widget.title),
        content: SingleChildScrollView(
            child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                mainAxisSize: MainAxisSize.min,
                children: [
              Align(
                  alignment: Alignment.centerLeft,
                  child: Text('下限',
                      style: tx(context, (t) => t.bodySmall,
                          color: cs.onSurfaceVariant))),
              const SizedBox(height: 4),
              TextField(
                  controller: _low,
                  autofocus: true,
                  keyboardType: TextInputType.number,
                  inputFormatters: [
                    FilteringTextInputFormatter.allow(RegExp(r'[0-9]'))
                  ],
                  decoration: m3SettingsInput(cs)),
              const SizedBox(height: 12),
              Align(
                  alignment: Alignment.centerLeft,
                  child: Text('上限',
                      style: tx(context, (t) => t.bodySmall,
                          color: cs.onSurfaceVariant))),
              const SizedBox(height: 4),
              TextField(
                  controller: _high,
                  keyboardType: TextInputType.number,
                  inputFormatters: [
                    FilteringTextInputFormatter.allow(RegExp(r'[0-9]'))
                  ],
                  decoration: m3SettingsInput(cs)),
              if (_err != null) ...[
                const SizedBox(height: 8),
                Align(
                    alignment: Alignment.centerLeft,
                    child: Text(_err!,
                        style: tx(context, (t) => t.bodySmall,
                            color: cs.error))),
              ],
              const SizedBox(height: 8),
              Align(
                  alignment: Alignment.centerLeft,
                  child: Text(
                      '范围 ${widget.min}–${widget.max}'
                      '${widget.unit.isEmpty ? '' : ' ${widget.unit}'}',
                      style: tx(context, (t) => t.bodySmall,
                          color: cs.onSurfaceVariant))),
            ])),
        actions: [
          TextButton(
              onPressed: () => Navigator.of(context).pop(),
              child: const Text(kTermCancel)),
          FilledButton(onPressed: _save, child: const Text('确定')),
        ]);
  }
}

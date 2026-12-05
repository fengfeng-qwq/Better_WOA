/// 数字输入对话框（范围与单位取自配置字段）
part of '../main.dart';

/// asDialog 那两行点开的对话框：只填一个整数，保存才写回模型。
/// 取消返回 null，绝不"顺手写个边界值"。
class _NumberDialog extends StatefulWidget {
  const _NumberDialog(
      {required this.title,
      required this.value,
      required this.min,
      required this.max,
      required this.unit});
  final String title;
  final int value, min, max;
  final String unit;

  @override
  State<_NumberDialog> createState() => _NumberDialogState();
}

class _NumberDialogState extends State<_NumberDialog> {
  late final TextEditingController _c =
      TextEditingController(text: '${widget.value}');
  String? _err;

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  void _save() {
    final n = int.tryParse(_c.text.trim());
    if (n == null) {
      setState(() => _err = kNumberDialogNeedInt);
      return;
    }
    Navigator.of(context).pop(n.clamp(widget.min, widget.max));
  }

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return AlertDialog(
        constraints: settingsDialogConstraints(context,
            preferred: 360, minWidth: 320),
        title: Text(widget.title),
        content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              TextField(
                  key: ValueKey('dialog-input:${widget.title}'),
                  controller: _c,
                  autofocus: true,
                  textAlign: TextAlign.right,
                  textAlignVertical: TextAlignVertical.center,
                  keyboardType: TextInputType.number,
                  inputFormatters: [
                    FilteringTextInputFormatter.allow(RegExp(r'[0-9]'))
                  ],
                  style: tx(context, (t) => t.bodyMedium, mono: true),
                  decoration: m3SettingsInput(cs, errorText: _err),
                  onSubmitted: (_) => _save()),
              const SizedBox(height: 8),
              Text(
                  '范围 ${widget.min}–${widget.max}'
                  '${widget.unit.isEmpty ? '' : ' ${widget.unit}'}，超出按边界取值',
                  style: tx(context, (t) => t.bodySmall,
                      color: cs.onSurfaceVariant)),
            ]),
        actions: [
          TextButton(
              onPressed: () => Navigator.of(context).pop(),
              child: const Text(kTermCancel)),
          FilledButton(onPressed: _save, child: const Text(kTermSave)),
        ]);
  }
}

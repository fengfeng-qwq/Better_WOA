/// 整数输入框：点字段弹数字对话框
part of '../main.dart';

class _IntBox extends StatefulWidget {
  const _IntBox(
      {super.key,
      required this.value,
      required this.min,
      required this.max,
      required this.onChanged});
  final int value;
  final int min, max;
  final ValueChanged<int>? onChanged;

  @override
  State<_IntBox> createState() => _IntBoxState();
}

class _IntBoxState extends State<_IntBox> {
  late final TextEditingController _c =
      TextEditingController(text: '${widget.value}');
  late final FocusNode _fn = FocusNode()
    ..addListener(() {
      if (!_fn.hasFocus) _commit(_c.text);
    });
  bool get _editing => _fn.hasFocus;

  @override
  void dispose() {
    _c.dispose();
    _fn.dispose();
    super.dispose();
  }

  @override
  void didUpdateWidget(covariant _IntBox old) {
    super.didUpdateWidget(old);
    if (!_editing && widget.value != old.value) _c.text = '${widget.value}';
  }

  void _commit(String s) {
    final n = int.tryParse(s.trim());
    if (n == null) {
      _c.text = '${widget.value}'; // 打了一半又失焦：回到模型值，不写坏配置
      return;
    }
    final v = n.clamp(widget.min, widget.max);
    _c.text = '$v';
    if (v != widget.value) widget.onChanged?.call(v);
  }

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return SizedBox(
        width: 76,
        height: 40,
        child: TextField(
          controller: _c,
          focusNode: _fn,
          enabled: widget.onChanged != null,
          textAlign: TextAlign.right,
          textAlignVertical: TextAlignVertical.center,
          keyboardType: TextInputType.number,
          style: tx(context, (t) => t.bodyMedium, mono: true),
          decoration: m3OutlinedInput(cs),
          inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[-0-9]'))],
          onSubmitted: _commit,
        ));
  }
}

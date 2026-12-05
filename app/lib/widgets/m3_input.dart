/// M3 Outlined 输入框的 decoration 生成器
part of '../main.dart';

/// 精确数值输入框。
///
/// 存在的理由：滑条负责粗调，但要落到"246 秒"这种具体数字只能靠输入。
/// 刻意不在每次 build 里用 initialValue 重建控件 —— 那样打字会被抢；
/// 只有"模型值变了且当前没在编辑"时才回写文本，提交/失焦才 clamp+取整。
/// 数字输入框 = M3 Outlined 形态。
///
/// 三点约定（都对应验收项）：
///  - 静止 1px `outline`、聚焦 2px `primary`，圆角一律 4dp（M3 extra-small）。
///    Flutter 的 OutlineInputBorder 把描边画在装饰矩形**内侧**，所以 1px→2px
///    不会把盒子撑大；再配合外层定高定宽，聚焦前后外尺寸必须完全不变。
///  - 单位文字放在框外侧，不用 `suffixText` —— 那样聚焦时描边会把单位一起框进去。
///  - 不许用负 margin 去"补偿"描边变厚，那会让它和相邻元素错位。
/// M3 Outlined 输入框的描边：静止 1px outline、聚焦 2px primary、出错换成 error 色。
/// 行内小框和数值对话框都用它，只留一个真源。
InputDecoration m3OutlinedInput(ColorScheme cs, {String? errorText}) {
  const radius = BorderRadius.all(Radius.circular(4));
  OutlineInputBorder b(Color c, double w) => OutlineInputBorder(
      borderRadius: radius, borderSide: BorderSide(color: c, width: w));
  return InputDecoration(
    isDense: true,
    filled: false,
    errorText: errorText,
    // `border` 是基准描边；enabledBorder 会回退到它，所以只写这一个就够，
    // 别两处都写 —— 那会让"静止 1px"这件事有两个真源。
    contentPadding: const EdgeInsets.symmetric(horizontal: 8, vertical: 9),
    border: b(cs.outline, 1),
    focusedBorder: b(cs.primary, 2),
    errorBorder: b(cs.error, 1),
    focusedErrorBorder: b(cs.error, 2),
  );
}

/// 设置页双列表单的 MD3 输入框：56dp 高度、16dp 水平留白。
/// 与数值小框的 m3OutlinedInput 分开，避免全局主题把 40dp 数字框一起撑高。
InputDecoration m3SettingsInput(ColorScheme cs,
    {String? hintText, String? errorText}) {
  const radius = BorderRadius.all(Radius.circular(4));
  OutlineInputBorder b(Color c, double w) => OutlineInputBorder(
      borderRadius: radius, borderSide: BorderSide(color: c, width: w));
  return InputDecoration(
    isDense: false,
    filled: false,
    hintText: hintText,
    errorText: errorText,
    constraints: const BoxConstraints(minHeight: 56),
    contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
    border: b(cs.outline, 1),
    enabledBorder: b(cs.outline, 1),
    focusedBorder: b(cs.primary, 2),
    errorBorder: b(cs.error, 1),
    focusedErrorBorder: b(cs.error, 2),
  );
}

/// MD3 对话框宽度：默认 280～560dp；窄窗口自动收缩，始终留 16dp 边距。
double settingsDialogWidth(BuildContext context,
    {double preferred = 420,
    double minWidth = 280,
    double maxWidth = 560}) {
  final available = MediaQuery.sizeOf(context).width - 32;
  final upper = available < maxWidth ? available : maxWidth;
  if (upper <= minWidth) return upper > 0 ? upper : 0;
  final target = preferred < minWidth ? minWidth : preferred;
  return target > upper ? upper : target;
}

BoxConstraints settingsDialogConstraints(BuildContext context,
    {double preferred = 420,
    double minWidth = 280,
    double maxWidth = 560}) {
  final width = settingsDialogWidth(context,
      preferred: preferred, minWidth: minWidth, maxWidth: maxWidth);
  return BoxConstraints(minWidth: width, maxWidth: width);
}

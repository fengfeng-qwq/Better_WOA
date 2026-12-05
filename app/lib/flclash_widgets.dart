// 复制自 FlClash v0.8.93（github.com/chen08209/FlClash，**GPL-3.0**）的界面控件。
// 用户 2026-11-08 明确授权直接复制该仓库代码；每处复制块的原始文件与类名写在各自注释里，
// 便于后续在 README 里做许可标注。依赖差异处（他们的 common 扩展、riverpod、Intl）
// 已就地换成我们自己的等价写法，视觉与几何保持原样。

import 'package:flutter/material.dart';

export 'flclash_palette.dart' show FlPalette;

/// 复制自 FlClash v0.8.93 `lib/widgets/card.dart` 的 `Info`。
class FlInfo {
  final String label;
  final IconData? iconData;

  const FlInfo({required this.label, this.iconData});
}

/// 复制自 FlClash v0.8.93 `lib/widgets/card.dart` 的 `InfoHeader`
/// （去掉 mAp 自适应与 TooltipText，改成本仓库的固定 16/8 内边距与普通 Text）。
class FlInfoHeader extends StatelessWidget {
  const FlInfoHeader({
    super.key,
    required this.info,
    this.padding,
    List<Widget>? actions,
  }) : actions = actions ?? const [];

  final FlInfo info;
  final EdgeInsets? padding;
  final List<Widget> actions;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: padding ?? const EdgeInsets.fromLTRB(16, 8, 16, 8),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Expanded(
            child: Row(
              mainAxisSize: MainAxisSize.max,
              children: [
                if (info.iconData != null) ...[
                  Icon(info.iconData,
                      color: Theme.of(context).colorScheme.onSurfaceVariant),
                  const SizedBox(width: 8),
                ],
                Expanded(
                  child: Text(info.label,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: Theme.of(context).textTheme.titleSmall?.copyWith(
                            color:
                                Theme.of(context).colorScheme.onSurfaceVariant,
                          )),
                ),
              ],
            ),
          ),
          if (actions.isNotEmpty)
            const SizedBox(width: 8),
          ...actions,
        ],
      ),
    );
  }
}

/// 复制自 FlClash v0.8.93 `lib/widgets/card.dart` 的 `CommonCard`
/// （plain 型 = OutlinedButton 那条分支；`RoundedSuperellipseBorder` 圆角 14、
/// 选中/悬停描边与背景色的取色规则原样保留）。
class FlCard extends StatelessWidget {
  const FlCard({
    super.key,
    this.isSelected = false,
    this.onPressed,
    this.onLongPress,
    this.selectWidget,
    this.radius,
    this.padding,
    required this.child,
  });

  final bool isSelected;
  final VoidCallback? onPressed;
  final VoidCallback? onLongPress;
  final Widget? selectWidget;
  final double? radius;
  final EdgeInsets? padding;
  final Widget child;

  /// 复制自 `CommonCard._buildBorderSide`（plain 分支）。
  BorderSide _border(BuildContext context, Set<WidgetState> states) {
    final cs = Theme.of(context).colorScheme;
    final hover = isSelected ? cs.primary.opacity80() : cs.primary.opacity60();
    if (states.contains(WidgetState.hovered) ||
        states.contains(WidgetState.focused) ||
        states.contains(WidgetState.pressed)) {
      return BorderSide(color: hover);
    }
    return BorderSide(
      color: isSelected ? cs.primary : cs.surfaceContainerHighest,
    );
  }

  /// 复制自 `CommonCard._buildBackgroundColor`（plain 分支）。
  Color _background(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return isSelected ? cs.secondaryContainer : cs.surfaceContainerLow;
  }

  /// 复制自 `CommonCard._buildForegroundColor`（plain 分支）。
  Color _foreground(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return isSelected ? cs.onSecondaryContainer : cs.onSurfaceVariant;
  }

  @override
  Widget build(BuildContext context) {
    var content = child;
    if (selectWidget != null && isSelected) {
      content = Stack(children: [
        content,
        Positioned.fill(child: selectWidget!),
      ]);
    }
    return OutlinedButton(
      onLongPress: onLongPress,
      clipBehavior: Clip.antiAlias,
      style: OutlinedButton.styleFrom(
        padding: padding ?? EdgeInsets.zero,
        // 原样：RoundedSuperellipseBorder，圆角 14 —— 这版观感的关键就在这个方形圆角
        shape: RoundedSuperellipseBorder(
          borderRadius: BorderRadius.circular(radius ?? 14),
        ),
        iconSize: 20,
        iconColor: Theme.of(context).colorScheme.primary,
        backgroundColor: _background(context),
        foregroundColor: _foreground(context),
        elevation: 0,
      ).copyWith(
        side: WidgetStateProperty.resolveWith((s) => _border(context, s)),
      ),
      onPressed: onPressed,
      child: content,
    );
  }
}

/// 复制自 FlClash v0.8.93 `lib/widgets/card.dart` 的 `SelectIcon`。
class FlSelectIcon extends StatelessWidget {
  const FlSelectIcon({super.key});

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Theme.of(context).colorScheme.inversePrimary,
      shape: const CircleBorder(),
      child: Container(
        padding: const EdgeInsets.all(4),
        child: const Icon(Icons.check, size: 16),
      ),
    );
  }
}

/// 复制自 FlClash v0.8.93 `lib/widgets/color_scheme_box.dart` 的 `ColorSchemeBox`。
/// 改动：① 原实现用 `PrimaryColorBox` + riverpod 现算 ColorScheme，这里改成调用方传
/// [scheme]；② 原来靠 `CommonCard`（内部是 OutlinedButton）做外框，但按钮的
/// `widthFactor: 1` 会把孩子按收缩包裹算宽，三格就成了 0×29 —— 这里直接用
/// ShapeDecoration + CustomPaint 画同一个 `RoundedSuperellipseBorder`，观感一致且尺寸确定。
class FlColorSchemeBox extends StatelessWidget {
  const FlColorSchemeBox({
    super.key,
    required this.scheme,
    required this.isSelected,
    this.onPressed,
    this.onLongPress,
  });

  final ColorScheme scheme;
  final bool isSelected;
  final VoidCallback? onPressed;
  final VoidCallback? onLongPress;

  /// 取色规则复制自 `CommonCard._buildBackgroundColor` / `_buildBorderSide`（plain 分支）。
  static const _radius = 14.0;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    // 描边取色复制自 `CommonCard._buildBorderSide` 的静态分支（选中 primary，否则
    // surfaceContainerHighest）；ShapeDecoration 这版没有 border 参数，描边走
    // ShapeBorder 自己的 side。
    final outer = RoundedSuperellipseBorder(
      borderRadius: BorderRadius.circular(_radius),
      side: BorderSide(
          color: isSelected ? cs.primary : cs.surfaceContainerHighest,
          width: isSelected ? 2 : 1),
    );
    return SizedBox.expand(
      // 原实现是 AspectRatio(1)；但色块墙把每格放进 Stack 里，Stack 给的是松约束，
      // AspectRatio 在那种约束下会算出 0 宽 —— 调用方已经给了正方形格子，这里直接撑满。
      child: InkWell(
        onTap: onPressed,
        onLongPress: onLongPress,
        customBorder: outer,
        child: DecoratedBox(
          decoration: ShapeDecoration(
            shape: outer,
            color: isSelected ? cs.secondaryContainer : cs.surfaceContainerLow,
          ),
          child: Padding(
            padding: const EdgeInsets.all(8),
            child: Stack(children: [
              Positioned.fill(
                  child: CustomPaint(
                      key: const ValueKey('color-quadrants'),
                      painter: _FlColorQuadrantsPainter(
                          primary: scheme.primary,
                          secondary: scheme.secondary,
                          tertiary: scheme.tertiary))),
              if (isSelected)
                const Positioned.fill(
                    child:
                        Align(alignment: Alignment.center, child: FlSelectIcon())),
            ]),
          ),
        ),
      ),
    );
  }
}

/// 直接绘制三色象限，避免 ClipPath 在小尺寸圆边缘留下裁切台阶。
class _FlColorQuadrantsPainter extends CustomPainter {
  const _FlColorQuadrantsPainter({
    required this.primary,
    required this.secondary,
    required this.tertiary,
  });

  final Color primary;
  final Color secondary;
  final Color tertiary;

  static const _radius = 36.0;

  @override
  void paint(Canvas canvas, Size size) {
    final rect = Offset.zero & size;
    final shape = RoundedSuperellipseBorder(
            borderRadius: BorderRadius.circular(_radius))
        .getOuterPath(rect);
    final cx = rect.center.dx;
    final cy = rect.center.dy;
    final regions = <Path>[
      Path.combine(
          PathOperation.intersect,
          shape,
          Path()
            ..addRect(Rect.fromLTRB(rect.left, rect.top, rect.right, cy))),
      Path.combine(
          PathOperation.intersect,
          shape,
          Path()
            ..addRect(Rect.fromLTRB(rect.left, cy, cx, rect.bottom))),
      Path.combine(
          PathOperation.intersect,
          shape,
          Path()
            ..addRect(Rect.fromLTRB(cx, cy, rect.right, rect.bottom))),
    ];
    final paint = Paint()..isAntiAlias = true;
    canvas.drawPath(regions[0], paint..color = primary);
    canvas.drawPath(regions[1], paint..color = secondary);
    canvas.drawPath(regions[2], paint..color = tertiary);
  }

  @override
  bool shouldRepaint(_FlColorQuadrantsPainter oldDelegate) =>
      oldDelegate.primary != primary ||
      oldDelegate.secondary != secondary ||
      oldDelegate.tertiary != tertiary;
}

/// Flutter 3.47 里 `Color.opacity` 已废弃；FlClash 原码用的 `.opacity80` 等
/// 是他们自己的扩展。这里补两个同名小扩展，保持上面复制块的写法不变。
extension _FlOpacityX on Color {
  Color opacity80() => withValues(alpha: 0.8);
  Color opacity60() => withValues(alpha: 0.6);
}

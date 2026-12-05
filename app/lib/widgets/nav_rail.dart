/// 左侧导航栏（条目来自 navEntries）
part of '../main.dart';

class _NavRail extends StatelessWidget {
  const _NavRail({required this.model});
  final AppModel model;

  @override
  Widget build(BuildContext context) {
    // 侧栏宽度入口已暂时废除（2026-11-08 用户决定）：固定 84。
    // 配置键 ui_nav_rail 保留在文件里不删，将来恢复入口时再接回读取。
    const w = 84.0;
    return SizedBox(
        width: w,
        child: NavigationRail(
          selectedIndex: model.page.clamp(0, navEntries.length - 1),
          // 走 selectNav 而不是 setPage：页码相同时它会把设置子页弹回主页，
          // 否则在「关于」页点「设置」会因为页码没变而毫无反应。
          onDestinationSelected: model.selectNav,
          labelType: NavigationRailLabelType.all,
          destinations: [
            for (final e in navEntries)
              NavigationRailDestination(
                  icon: Icon(e.icon), selectedIcon: Icon(e.selected), label: Text(e.label)),
          ],
        ));
  }
}

/// 设置页的子页导航：进子页、退子页，以及侧栏选中时的弹回
part of '../main.dart';

extension AppModelNav on AppModel {
  void openSettingsSub(String key) {
    settingsSub = key;
    settingsNested = false;
    poke();
  }

  void openSettingsNested() {
    settingsNested = true;
    poke();
  }

  /// 设置页页头那颗返回：先退嵌套那一级，再退到入口行主页。
  void popSettings() {
    if (settingsNested) {
      settingsNested = false;
    } else {
      settingsSub = null;
    }
    poke();
  }

  /// 侧栏选中入口。页码变了照常切页；页码没变但停在设置子页时弹回设置主页 ——
  /// 原先 setPage 在页码相同时直接早退，于是「在关于页点设置」看着毫无反应。
  void selectNav(int i) {
    final v = i.clamp(0, navEntries.length - 1);
    if (page != v) {
      setPage(v);
      return;
    }
    if (v == navIndexOf(kTermSettings) && settingsSub != null) {
      settingsSub = null;
      settingsNested = false;
      poke();
    }
  }
}

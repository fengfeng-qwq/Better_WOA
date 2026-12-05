/// 机场档那一路：建档、差异比对、按档读写与对齐默认
part of '../main.dart';

extension AppModelAirport on AppModel {
  /// 引擎切了机场档，界面跟着换。
  ///
  /// 自动保存解决的是"我改的送到引擎"这一个方向；反方向（引擎改了盘、我这份内存
  /// 快照已经陈旧）只能靠这一次事件驱动的重载。
  ///
  /// 三件事都得做，少一件都有账：
  /// * `_saveDebounce?.cancel()` —— 在途那次 flush 会按 `_dirty` 里的键发
  ///   `config.apply`，而那些值是**旧档**下拨出来的，发出去就把新档的覆盖键顶回去；
  /// * `_dirty.clear()` —— 光取消定时器不会清这个集合。它活到下一次真改动，
  ///   就会把上一次切档前那个已经作废的键一起捎进 config.apply 的 changes；
  /// * `reloadConfig()` —— 重读盘并把 `_loaded` 基线推到新档的值，否则旧基线会
  ///   一直把新档的值算成"用户改过的"，下一次保存又写回去。
  Future<void> _syncAfterAirportSwitch(String? code) async {
    _saveDebounce?.cancel();
    _dirty.clear();
    // 在途的档内改动是按旧机场拨出来的值，切档后发给任何一档都是错的，直接作废
    _scopeDirty.clear();
    await reloadConfig();
    await loadAirports();
    _status('已切到 ${code ?? '新'} 档');
  }

  /// 面板要渲染哪几个键，问桥要，不抄：抄的那份会在有人往 `OVERRIDE_KEYS` 加键时
  /// 悄悄失效 —— 界面显示能编辑、存进去却被切档跳过。
  Future<void> loadAirports() async {
    final r = await engine.request('airports.get', {});
    if (r == null) return;
    final p = (r['profiles'] as Map?)?.cast<String, Object?>() ?? {};
    airportProfiles = p;
    // order 是桥侧对过账的那一列；万一缺了（老桥没这个键）就退回 profiles 键序，
    // 界面不能因为少一个字段就一个档都不显示。
    final o = ((r['order'] as List?) ?? const []).map((e) => '$e').where(p.containsKey).toList();
    airportOrder = o.isNotEmpty || p.isEmpty ? o : p.keys.toList();
    airportOverrideKeys = ((r['override_keys'] as List?) ?? const []).map((e) => '$e').toList();
    airportFileError = r['error'] as String?;
    poke();  // 就是 notifyListeners()，走类里的公开包装
  }

  /// 「当前生效」那一行的措辞。三种情形分开写，别用一句模板硬套：
  /// 没认出机场 / 认出来但没档 / 有档（差 N 项；N=0 说明刚建档或刚对齐过）。
  /// 原来住在配置页底部的机场档面板里，面板换成顶栏浮窗后挪到模型，两处（顶栏、浮窗）共用。
  String effectiveLine(String? cur) {
    if (cur == null) return '当前生效：还没认出机场';
    if (!airportProfiles.containsKey(cur)) return '当前生效：默认（$cur 没建档）';
    final n = airportDiffCount(cur);
    return n == 0
        ? '当前生效：$cur 档（与默认相同）'
        : '当前生效：$cur 档（$n 项和默认不同）';
  }

  /// 这一档的备注（没写过就空串）。备注数据留在 airports.json，界面入口换到浮窗后仍读它。
  String noteOf(String code) {
    final prof = airportProfiles[code];
    return prof is Map ? '${prof['note'] ?? ''}' : '';
  }

  /// 顶栏与浮窗共用的顺序：airports.json 的 order，剔掉没建档的码。
  /// 不再"当前档排最前"，也不再字母序 —— 顺序由用户定，程序不猜。
  ///
  /// order 为空（老桥没回这个键、或档表是别处直接灌进来的）时退回 profiles 键序：
  /// 界面不能因为少一列就一个档都不显示，那比顺序不对严重得多。
  List<String> orderedProfiles() {
    final keys = airportProfiles.keys.toSet();
    final listed = airportOrder.where(keys.contains).toList();
    return listed.isNotEmpty ? listed : keys.toList();
  }

  /// 重排机场档的显示顺序。失败要把表刷回来，否则界面会停在"拖好了但其实没存"的假象上。
  Future<void> reorderAirports(List<String> order) async {
    final r = await engine.request('airports.reorder', {'order': order});
    if (r == null) {
      _toast('排序没存住：桥没回包');
      await loadAirports();   // 退回桥那一份真值，界面不能停在"拖好了"的假象上
      return;
    }
    if (r['error'] != null) {
      _toast('排序没存住：${r['error']}');
      await loadAirports();
      return;
    }
    airportOrder = ((r['order'] as List?) ?? order).map((e) => '$e').toList();
    poke();
  }

  /// 删一档。删的正是当前生效那档时，回包会写 `reverted_to_default`：
  /// 识别态没动（还在这个机场），只是值回退成「我的默认」。
  Future<bool> deleteAirportProfile(String code) async {
    final r = await engine.request('airports.delete', {'code': code});
    if (r == null) {
      _toast('删除没成功：桥没回包');
      return false;
    }
    if (r['error'] != null) {
      _toast('删除没成功：${r['error']}');
      return false;
    }
    await loadAirports();
    _status(r['was_current'] == true
        ? '$code 档已删除，这个机场现在走「我的默认」'
        : '$code 档已删除');
    return true;
  }

  /// 改一档机场的备注或覆盖键。**这一步不动 config.json，也不动正在跑的引擎。**
  ///
  /// 措辞跟着桥的 `effective` 走：改的是当前档且引擎在跑 → 桥回 `live`，说"已生效"；
  /// 改别的档 / 引擎没跑 → 回 `next_switch`，只能说"下次切到该机场时生效"。
  /// 这两句不许混（T4 立的规矩：只有真打到引擎才说已生效）。
  Future<void> saveAirportProfile(String code,
      {String? note, Map<String, Object?>? overrides}) async {
    final r = await engine.request('airports.put', {
      'code': code,
      'note': ?note,
      'overrides': ?overrides,
    });
    if (r == null) {
      _toast('机场档没存上：桥没回包');
      return;
    }
    if (r['error'] != null) {
      _toast('机场档没存上：${r['error']}');
      return;
    }
    await loadAirports();
    final refused = ((r['refused'] as List?) ?? const []).map((e) => '$e').toList();
    if (refused.isNotEmpty) {
      _status('${AppModel._codeLabel(code)}：存了；这几项机场档不管：'
          '${refused.map(cfgLabel).join('、')}');
      return;
    }
    _status('${AppModel._codeLabel(code)}：${AppModel._effectiveWords(r)}');
  }

  /// 建档 = 把**现在生效的这一整套**（17 项）复制给这个机场，此后各走各的。
  ///
  /// 取哪些值、按什么口径算生效值，都在桥侧（`airports.create` 只收一个 code）：
  /// 前端抄一份键名单就会和引擎的白名单分家。
  Future<void> createAirportProfile(String code) async {
    final r = await engine.request('airports.create', {'code': code});
    if (r == null) {
      _toast('建档没成功：桥没回包');
      return;
    }
    if (r['error'] != null) {
      _toast('建档没成功：${r['error']}');
      return;
    }
    await loadAirports();
    final n = (r['overrides'] as Map?)?.length ?? 0;
    final head = r['replaced'] == true ? '已按现在的值重建这一档' : '已建一档（复制了 $n 项）';
    _status('${AppModel._codeLabel(code)}：$head；以后你改默认，不会影响这一份');
  }

  /// 这一档里**和「我的默认」不同**的键，按白名单顺序。
  ///
  /// 快照模型里档就是整套 17 键，所以"不同"完全由值比较决定；某键缺失（老档、或
  /// 以后新加的键）按回落全局处理 —— 那不算差异。
  List<String> airportDiffKeys(String code) {
    final prof = airportProfiles[code];
    final o = prof is Map ? prof['overrides'] : null;
    final ovs = o is Map ? o.cast<String, Object?>() : const <String, Object?>{};
    return [
      for (final k in airportOverrideKeys)
        if (ovs.containsKey(k) && ovs[k] != get(k)) k
    ];
  }

  int airportDiffCount(String code) => airportDiffKeys(code).length;

  /// 总览「配置文件」卡片的口径是**存没存过档**，不是有没有差异：
  /// 覆盖与默认完全相同的档也算该机场配置，只有没建档的机场才回落默认配置。
  String configSourceLabel(String? code) =>
      code != null && airportProfiles.containsKey(code) ? '$code机场配置' : '默认配置';

  /// 当前作用域下的取值：档里先看它那份快照的覆盖键；键缺失（老档、或以后新加的
  /// 键）回落默认 —— 与 airportDiffKeys 同一口径，不在两处各算一套。
  Object? scopeGet(String key) {
    final code = profileScope;
    if (code == null || !airportOverrideKeys.contains(key)) return get(key);
    final ovs = _scopeOverrides(code);
    return ovs.containsKey(key) ? ovs[key] : get(key);
  }

  Map<String, Object?> _scopeOverrides(String code) {
    final prof = airportProfiles[code];
    final o = prof is Map ? prof['overrides'] : null;
    return o is Map ? o.cast<String, Object?>() : const <String, Object?>{};
  }

  /// 当前作用域下的写入：覆盖键并进该档快照（与 setField 同款 400ms 合批）；
  /// 非覆盖键回落默认路径 —— 设置页/轮转页复用同一条 setter 时靠这个兜住。
  void scopeSetField(String key, Object? v) {
    final code = profileScope;
    if (code == null || !airportOverrideKeys.contains(key)) {
      setField(key, v);
      return;
    }
    _scopeDirty[key] = v;
    poke();  // 就是 notifyListeners()，走类里的公开包装
    _saveDebounce?.cancel();
    _saveDebounce =
        Timer(const Duration(milliseconds: 400), () => _flushScope(code));
  }

  Future<void> _flushScope(String code) async {
    if (_scopeDirty.isEmpty) return;
    final merged = <String, Object?>{
      ..._scopeOverrides(code),
      ..._scopeDirty,
    };
    _scopeDirty.clear();
    await saveAirportProfile(code, overrides: merged);
  }

  /// 切选项卡：在途的那批改动先落到**原**档，不许跟着串到新档去。
  Future<void> setProfileScope(String? code) async {
    if (_scopeDirty.isNotEmpty) {
      final old = profileScope;
      if (old != null) await _flushScope(old);
      _scopeDirty.clear();
    }
    profileScope = code;
    poke();  // 就是 notifyListeners()，走类里的公开包装
  }

  /// 「跟默认对齐」：把这一档的 17 键整套刷回默认值（= 重新快照，不可撤销）。
  ///
  /// 确认框由调用方弹（要列清单），这里只负责发与如实回报。

}

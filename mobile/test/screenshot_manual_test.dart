// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:staffmissive/api/models.dart';
import 'package:staffmissive/security/session_lock.dart';
import 'package:staffmissive/state/care_team_controller.dart';
import 'package:staffmissive/sync/outbox.dart';
import 'package:staffmissive/ui/content_screen.dart';
import 'package:staffmissive/ui/escalation_screen.dart';
import 'package:staffmissive/ui/handoff_screen.dart';
import 'package:staffmissive/ui/lock_screen.dart';
import 'package:staffmissive/ui/login_screen.dart';
import 'package:staffmissive/ui/settings_screen.dart';
import 'package:staffmissive/ui/shell.dart';
import 'package:staffmissive/ui/sync_inspector_screen.dart';
import 'package:staffmissive/ui/theme.dart';
import 'package:staffmissive/ui/threads_screen.dart';

import 'support/test_harness.dart';

const _shotKey = Key('staffmissive-screenshot');
const _logicalSize = Size(390, 844);
const _pixelRatio = 3.0;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUpAll(() async {
    await _loadReadableFonts();
  });

  testWidgets('capture illustrated mobile manual screenshots', (tester) async {
    tester.view.physicalSize = Size(_logicalSize.width * _pixelRatio, _logicalSize.height * _pixelRatio);
    tester.view.devicePixelRatio = _pixelRatio;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    final provider = await TestHarness.create();
    addTearDown(provider.dispose);
    provider.controller.config = provider.controller.config.copyWith(
      spkiPins: <String>['c3ludGhldGljLXBpbi1leGFtcGxl'],
    );

    await _pump(tester, LoginScreen(controller: provider.controller));
    await _capture(tester, '01_server_setup_sign_in.png');

    final locked = await TestHarness.create(unlocked: false);
    addTearDown(locked.dispose);
    await locked.lock.setPin('1357');
    locked.lock.lock(LockReason.startup);
    await _pump(tester, LockScreen(lock: locked.lock, onUnlocked: () {}));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    await _capture(tester, '02_lock_screen.png');

    await provider.controller.signIn(baseUrl: 'https://staffmissive.example.invalid', synthetic: true);
    await _pump(
      tester,
      CareTeamShell(controller: provider.controller, onLock: () {}),
    );
    await _capture(tester, '03_inbox_triage.png');

    provider.controller.setInboxFilter('urgent');
    await _pump(
      tester,
      CareTeamShell(controller: provider.controller, onLock: () {}),
    );
    await _capture(tester, '04_inbox_urgent_filter.png');

    await provider.controller.openThread(1);
    provider.controller.messages[1]!.add(
      ThreadMessage(
        id: -1,
        senderId: 'provider-1',
        body: 'Queued synthetic reply awaiting sync.',
        createdAt: DateTime.utc(2026, 1, 5, 9),
        threadId: 1,
        localSyncState: 'queued',
      ),
    );
    await _pump(
      tester,
      ThreadDetailScreen(controller: provider.controller, threadId: 1),
    );
    await tester.pump(const Duration(milliseconds: 50));
    await tester.enterText(find.byType(TextField).first, 'Synthetic care-team reply for screenshot.');
    await tester.pump();
    await _capture(tester, '05_thread_detail_composer.png');

    final alert = provider.controller.alerts.firstWhere((a) => a.open);
    await _pump(tester, EscalationScreen(controller: provider.controller, alert: alert));
    await tester.enterText(
      find.byType(TextField).first,
      'Needs covering clinician review this shift.',
    );
    FocusManager.instance.primaryFocus?.unfocus();
    await tester.pump();
    final checkbox = find.byType(Checkbox);
    await tester.ensureVisible(checkbox);
    await tester.tap(checkbox);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(tester.widget<Checkbox>(checkbox).value, isTrue);
    await _capture(tester, '06_staff_alert_escalation.png');

    await provider.controller.loadPinnedContent();
    await _pump(tester, ContentScreen(controller: provider.controller));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    await _capture(tester, '07_guidopress_pinned_content.png');

    _seedOutbox(provider.controller);
    await _pump(tester, SyncInspectorScreen(controller: provider.controller));
    await _capture(tester, '08_offline_outbox_states.png');

    provider.controller.outbox.items.removeWhere((item) => item.state != SyncState.conflict);
    provider.controller.notifyListeners();
    await _pump(tester, SyncInspectorScreen(controller: provider.controller));
    await _capture(tester, '09_conflict_resolution.png');

    await _pump(
      tester,
      Scaffold(body: SettingsScreen(controller: provider.controller, onLock: () {})),
    );
    await _capture(tester, '10_security_settings.png');

    await provider.controller.openThread(1);
    await _pump(
      tester,
      ThreadDetailScreen(controller: provider.controller, threadId: 1),
    );
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.text('Request read-only AI summary'), findsNothing);
    await _capture(tester, '11_ai_disabled.png');

    final ai = await TestHarness.create(aiEnabled: true);
    addTearDown(ai.dispose);
    await ai.controller.signIn(baseUrl: 'https://staffmissive.example.invalid', synthetic: true);
    ai.controller.setAiUiEnabled(true);
    await ai.controller.openThread(1);
    await _pump(tester, ThreadDetailScreen(controller: ai.controller, threadId: 1));
    await tester.tap(find.text('Request read-only AI summary'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    await _capture(tester, '12_ai_summary_advisory.png');

    await _pump(tester, Scaffold(body: HandoffScreen(controller: provider.controller)));
    await _capture(tester, '13_shift_handoff.png');

    final nurse = await TestHarness.create(role: 'nurse');
    addTearDown(nurse.dispose);
    await nurse.controller.signIn(baseUrl: 'https://staffmissive.example.invalid', synthetic: true);
    await _pump(tester, CareTeamShell(controller: nurse.controller, onLock: () {}));
    await _capture(tester, '14_nurse_inbox.png');

    await _pump(
      tester,
      Scaffold(body: SettingsScreen(controller: nurse.controller, onLock: () {})),
    );
    await _capture(tester, '16_nurse_security_role.png');

    final desk = await TestHarness.create(role: 'front_desk');
    addTearDown(desk.dispose);
    await desk.controller.signIn(baseUrl: 'https://staffmissive.example.invalid', synthetic: true);
    await _pump(tester, CareTeamShell(controller: desk.controller, onLock: () {}));
    await tester.tap(find.text('Threads'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Your role cannot read clinical threads.'), findsOneWidget);
    await _capture(tester, '15_front_desk_threads_denied.png');

    final dir = Directory('docs/screenshots');
    expect(dir.existsSync(), isTrue);
    expect(dir.listSync().whereType<File>().length, greaterThanOrEqualTo(16));
  });
}

void _seedOutbox(CareTeamController controller) {
  controller.outbox.items
    ..clear()
    ..addAll([
      OutboxItem(
        clientRequestId: 'm-queued-0001',
        kind: OutboxKind.reply,
        payload: <String, dynamic>{'thread_id': 1, 'body': 'Queued synthetic reply'},
        createdAt: DateTime.utc(2026, 1, 5, 8),
        state: SyncState.queued,
      ),
      OutboxItem(
        clientRequestId: 'm-conflict-0002',
        kind: OutboxKind.acknowledgeAlert,
        payload: <String, dynamic>{'alert_id': 11},
        createdAt: DateTime.utc(2026, 1, 5, 8, 5),
        state: SyncState.conflict,
        lastError: 'Alert changed on the server. Review before acknowledging.',
        expectedVersion: '11:open',
      ),
      OutboxItem(
        clientRequestId: 'm-failed-0003',
        kind: OutboxKind.escalate,
        payload: <String, dynamic>{'alert_id': 12},
        createdAt: DateTime.utc(2026, 1, 5, 8, 10),
        state: SyncState.failed,
        lastError: 'Session expired. Sign in again.',
      ),
    ]);
  controller.notifyListeners();
}

Future<void> _pump(WidgetTester tester, Widget home) async {
  await tester.pumpWidget(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: StaffmissiveTheme.light(),
      home: RepaintBoundary(key: _shotKey, child: home),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 50));
}

Future<void> _capture(WidgetTester tester, String name) async {
  final boundary = tester.renderObject<RenderRepaintBoundary>(find.byKey(_shotKey));
  await tester.runAsync(() async {
    final image = await boundary.toImage(pixelRatio: _pixelRatio);
    final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
    final file = File('docs/screenshots/$name');
    await file.parent.create(recursive: true);
    await file.writeAsBytes(bytes!.buffer.asUint8List());
  });
}

Future<void> _loadReadableFonts() async {
  final materialDir = _materialFontDir();
  if (materialDir == null) {
    fail('Readable TTF fonts were not found. Refusing to capture Ahem screenshots.');
  }
    await _loadFamily('Roboto', <String>[
      '$materialDir/Roboto-Regular.ttf',
      '$materialDir/Roboto-Medium.ttf',
      '$materialDir/Roboto-Bold.ttf',
      '$materialDir/Roboto-Black.ttf',
    ]);
  await _loadFamily('MaterialIcons', <String>['$materialDir/MaterialIcons-Regular.otf']);
}

String? _materialFontDir() {
  final candidates = <String>[
    if (Platform.environment['FLUTTER_ROOT'] != null)
      '${Platform.environment['FLUTTER_ROOT']}/bin/cache/artifacts/material_fonts',
    if (Platform.environment['FLUTTER_HOME'] != null)
      '${Platform.environment['FLUTTER_HOME']}/bin/cache/artifacts/material_fonts',
    '${Platform.environment['HOME']}/sdk/flutter/bin/cache/artifacts/material_fonts',
  ];
  var walk = File(Platform.resolvedExecutable).parent;
  for (var i = 0; i < 10; i++) {
    candidates.add('${walk.path}/bin/cache/artifacts/material_fonts');
    candidates.add('${walk.path}/cache/artifacts/material_fonts');
    walk = walk.parent;
  }
  for (final dir in candidates) {
    if (File('$dir/Roboto-Regular.ttf').existsSync() &&
        File('$dir/MaterialIcons-Regular.otf').existsSync()) {
      return dir;
    }
  }
  return null;
}

Future<void> _loadFamily(String family, List<String> paths) async {
  final loader = FontLoader(family);
  for (final path in paths) {
    final bytes = await File(path).readAsBytes();
    loader.addFont(Future<ByteData>.value(ByteData.sublistView(Uint8List.fromList(bytes))));
  }
  await loader.load();
}

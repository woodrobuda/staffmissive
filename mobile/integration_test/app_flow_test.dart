// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:staffmissive/app.dart';

import '../test/support/test_harness.dart';

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('unlock, synthetic sign-in, and inbox', (tester) async {
    final harness = await TestHarness.create(unlocked: false);
    addTearDown(harness.dispose);
    await tester.pumpWidget(StaffmissiveApp(controller: harness.controller, lock: harness.lock));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    await tester.enterText(find.byType(TextField).first, '2468');
    await tester.enterText(find.byType(TextField).at(1), '2468');
    await tester.tap(find.text('Save PIN and unlock'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    await tester.tap(find.text('Open synthetic demo (no server)'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('Inbox'), findsOneWidget);
    expect(find.textContaining('SYNTHETIC DATA ONLY'), findsWidgets);
  });
}

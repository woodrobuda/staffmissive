// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:staffmissive/app.dart';
import 'package:staffmissive/ui/inbox_screen.dart';
import 'package:staffmissive/ui/login_screen.dart';

import 'support/test_harness.dart';

void main() {
  testWidgets('lock screen is shown until PIN unlock', (tester) async {
    final harness = await TestHarness.create(unlocked: false);
    addTearDown(harness.dispose);
    await tester.pumpWidget(StaffmissiveApp(controller: harness.controller, lock: harness.lock));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.textContaining('locked'), findsWidgets);
    await tester.enterText(find.byType(TextField).first, '1357');
    await tester.enterText(find.byType(TextField).at(1), '1357');
    await tester.tap(find.text('Save PIN and unlock'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.byType(LoginScreen), findsOneWidget);
  });

  testWidgets('synthetic sign-in shows inbox triage and disclaimer', (tester) async {
    final harness = await TestHarness.create();
    addTearDown(harness.dispose);
    await harness.controller.signIn(baseUrl: 'https://staffmissive.example.invalid', synthetic: true);
    await tester.pumpWidget(
      MaterialApp(home: Scaffold(body: InboxScreen(controller: harness.controller))),
    );
    await tester.pump();
    expect(find.text('self_harm_item'), findsOneWidget);
    expect(find.text('URGENT'), findsOneWidget);
    await tester.tap(find.text('Acknowledge').first);
    await tester.pump();
    expect(find.text('Acknowledge alert?'), findsOneWidget);
    await tester.tap(find.text('Confirm'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    expect(harness.controller.outbox.items, isNotEmpty);
  });

  testWidgets('AI helpers stay hidden when backend AI is disabled', (tester) async {
    final harness = await TestHarness.create(aiEnabled: false);
    addTearDown(harness.dispose);
    await harness.controller.signIn(baseUrl: 'https://staffmissive.example.invalid', synthetic: true);
    harness.controller.setAiUiEnabled(true);
    expect(harness.controller.aiUiEnabled, isFalse);
    expect(harness.controller.aiStatus.enabled, isFalse);
  });
}

// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:flutter_test/flutter_test.dart';
import 'package:staffmissive/sync/outbox.dart';

import 'support/test_harness.dart';

void main() {
  test('care-team inbox, reply, handoff, and escalation workflow', () async {
    final harness = await TestHarness.create();
    addTearDown(harness.dispose);
    final c = harness.controller;
    await c.signIn(baseUrl: 'https://staffmissive.example.invalid', synthetic: true);
    expect(c.signedIn, isTrue);
    expect(c.visibleAlerts, isNotEmpty);

    await c.openThread(1);
    await c.queueReply(threadId: 1, body: 'Synthetic care-team reply.');
    expect(c.outbox.items.any((i) => i.kind == OutboxKind.reply && i.state == SyncState.synced), isTrue);

    await c.queueHandoff(
      successorNote: 'Night shift synthetic handoff',
      checklist: const ['Open urgent alerts reviewed'],
      threadId: 1,
    );
    expect(c.handoffs, isNotEmpty);

    final alert = c.alerts.firstWhere((a) => a.open);
    await c.queueEscalation(alert: alert, reason: 'Needs covering clinician review');
    expect(c.escalations, isNotEmpty);
    expect(c.outbox.items.every((i) => i.state != SyncState.conflict), isTrue);
  });
}

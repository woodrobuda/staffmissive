// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:flutter_test/flutter_test.dart';
import 'package:staffmissive/api/models.dart';
import 'package:staffmissive/api/synthetic_staffmissive_api.dart';
import 'package:staffmissive/core/redacting_logger.dart';
import 'package:staffmissive/sync/outbox.dart';
import 'package:staffmissive/sync/sync_engine.dart';

void main() {
  test('idempotent reply retry does not duplicate', () async {
    final api = SyntheticStaffmissiveApi();
    final queue = OutboxQueue();
    queue.enqueue(
      OutboxItem(
        clientRequestId: 'reply-key-01',
        kind: OutboxKind.reply,
        payload: <String, dynamic>{'thread_id': 1, 'body': 'Synthetic reply', 'sensitive': false},
        createdAt: DateTime.utc(2026, 1, 1),
      ),
    );
    final engine = SyncEngine(api: api, queue: queue, logger: RedactingLogger());
    await engine.flush();
    expect(queue.items.single.state, SyncState.synced);
    queue.items.single.state = SyncState.queued;
    await engine.flush();
    final messages = await api.messages(1);
    expect(messages.where((m) => m.body == 'Synthetic reply'), hasLength(1));
  });

  test('409 conflict is visible and not dropped', () async {
    final api = SyntheticStaffmissiveApi();
    final alerts = await api.alerts();
    final alert = alerts.first;
    api.forceAcknowledge(alert.id);
    final queue = OutboxQueue();
    queue.enqueue(
      OutboxItem(
        clientRequestId: 'ack-key-0001',
        kind: OutboxKind.acknowledgeAlert,
        payload: <String, dynamic>{'alert_id': alert.id},
        createdAt: DateTime.utc(2026, 1, 1),
        expectedVersion: alert.versionToken,
      ),
    );
    // After forceAcknowledge the alert is no longer open, so version check allows idempotent ack.
    // Simulate a true conflict by using a stale expected version while still open:
    final api2 = SyntheticStaffmissiveApi();
    final open = (await api2.alerts()).first;
    api2.failNextWith = null;
    final queue2 = OutboxQueue();
    queue2.enqueue(
      OutboxItem(
        clientRequestId: 'ack-key-0002',
        kind: OutboxKind.acknowledgeAlert,
        payload: <String, dynamic>{'alert_id': open.id},
        createdAt: DateTime.utc(2026, 1, 1),
        expectedVersion: 'stale-version',
      ),
    );
    final engine = SyncEngine(api: api2, queue: queue2, logger: RedactingLogger());
    await engine.flush();
    expect(queue2.items.single.state, SyncState.conflict);
    queue2.resolveConflict('ack-key-0002', retry: false);
    expect(queue2.items.single.state, SyncState.failed);
  });

  test('network failure requeues with backoff', () async {
    final api = SyntheticStaffmissiveApi()
      ..failNextWith = ApiException(0, 'Network unavailable', retryable: true);
    final queue = OutboxQueue();
    queue.enqueue(
      OutboxItem(
        clientRequestId: 'reply-key-02',
        kind: OutboxKind.reply,
        payload: <String, dynamic>{'thread_id': 1, 'body': 'Later', 'sensitive': false},
        createdAt: DateTime.utc(2026, 1, 1),
      ),
    );
    var now = DateTime.utc(2026, 1, 1);
    final engine = SyncEngine(api: api, queue: queue, logger: RedactingLogger(), clock: () => now);
    await engine.flush();
    expect(queue.items.single.state, SyncState.queued);
    expect(queue.items.single.retryCount, 1);
    now = now.add(const Duration(seconds: 3));
    await engine.flush();
    expect(queue.items.single.state, SyncState.synced);
  });
}

// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import '../api/models.dart';
import '../api/staffmissive_api.dart';
import '../core/redacting_logger.dart';
import 'outbox.dart';

class SyncEngine {
  SyncEngine({
    required this.api,
    required this.queue,
    required this.logger,
    DateTime Function()? clock,
  }) : _clock = clock ?? DateTime.now;

  final StaffmissiveApi api;
  final OutboxQueue queue;
  final RedactingLogger logger;
  final DateTime Function() _clock;

  Future<void> flush() async {
    for (final item in queue.due(_clock().toUtc())) {
      await _syncOne(item);
    }
  }

  Future<void> _syncOne(OutboxItem item) async {
    item.state = SyncState.syncing;
    logger.event('outbox_sync', {'outbox_kind': item.kind.name, 'sync_state': 'syncing'});
    try {
      switch (item.kind) {
        case OutboxKind.reply:
          await api.reply(
            threadId: item.payload['thread_id'] as int,
            body: item.payload['body'] as String,
            sensitive: item.payload['sensitive'] as bool? ?? false,
            idempotencyKey: item.clientRequestId,
          );
        case OutboxKind.createThread:
          await api.createThread(
            patientId: item.payload['patient_id'] as String,
            subject: item.payload['subject'] as String,
            body: item.payload['body'] as String,
            idempotencyKey: item.clientRequestId,
          );
        case OutboxKind.acknowledgeAlert:
        case OutboxKind.escalate:
          await api.acknowledgeAlert(
            alertId: item.payload['alert_id'] as int,
            idempotencyKey: item.clientRequestId,
            expectedVersion: item.expectedVersion,
          );
        case OutboxKind.handoff:
          final threadId = item.payload['thread_id'] as int?;
          if (threadId != null) {
            await api.reply(
              threadId: threadId,
              body: item.payload['body'] as String,
              sensitive: true,
              idempotencyKey: item.clientRequestId,
            );
          }
      }
      item.state = SyncState.synced;
      item.lastError = null;
      logger.event('outbox_sync', {'outbox_kind': item.kind.name, 'sync_state': 'synced'});
    } on ApiException catch (e) {
      if (e.conflict) {
        item.state = SyncState.conflict;
        item.lastError = e.detail;
        logger.event('outbox_sync', {'outbox_kind': item.kind.name, 'sync_state': 'conflict'});
        return;
      }
      if (e.unauthorized) {
        item.state = SyncState.failed;
        item.lastError = e.detail;
        logger.event('outbox_sync', {'outbox_kind': item.kind.name, 'sync_state': 'failed'});
        return;
      }
      item.retryCount += 1;
      item.state = e.retryable || e.status == 0 ? SyncState.queued : SyncState.failed;
      item.lastError = e.detail;
      item.nextAttemptAt = _clock().toUtc().add(OutboxQueue.backoff(item.retryCount));
      logger.event('outbox_sync', {
        'outbox_kind': item.kind.name,
        'sync_state': item.state.name,
        'retry_count': item.retryCount,
        'error_class': e.status.toString(),
      });
    }
  }
}

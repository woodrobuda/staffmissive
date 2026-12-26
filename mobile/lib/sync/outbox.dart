// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

enum SyncState { queued, syncing, synced, conflict, failed }

enum OutboxKind { reply, createThread, acknowledgeAlert, handoff, escalate }

class OutboxItem {
  OutboxItem({
    required this.clientRequestId,
    required this.kind,
    required this.payload,
    required this.createdAt,
    this.state = SyncState.queued,
    this.retryCount = 0,
    this.lastError,
    this.expectedVersion,
    this.nextAttemptAt,
  });

  final String clientRequestId;
  final OutboxKind kind;
  final Map<String, dynamic> payload;
  final DateTime createdAt;
  SyncState state;
  int retryCount;
  String? lastError;
  String? expectedVersion;
  DateTime? nextAttemptAt;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'client_request_id': clientRequestId,
        'kind': kind.name,
        'payload': payload,
        'created_at': createdAt.toIso8601String(),
        'state': state.name,
        'retry_count': retryCount,
        'last_error': lastError,
        'expected_version': expectedVersion,
        'next_attempt_at': nextAttemptAt?.toIso8601String(),
      };

  factory OutboxItem.fromJson(Map<String, dynamic> json) => OutboxItem(
        clientRequestId: json['client_request_id'] as String,
        kind: OutboxKind.values.byName(json['kind'] as String),
        payload: Map<String, dynamic>.from(json['payload'] as Map),
        createdAt: DateTime.parse(json['created_at'] as String),
        state: SyncState.values.byName(json['state'] as String),
        retryCount: json['retry_count'] as int? ?? 0,
        lastError: json['last_error'] as String?,
        expectedVersion: json['expected_version'] as String?,
        nextAttemptAt: json['next_attempt_at'] == null
            ? null
            : DateTime.parse(json['next_attempt_at'] as String),
      );
}

class OutboxQueue {
  OutboxQueue([List<OutboxItem>? items]) : items = items ?? <OutboxItem>[];

  final List<OutboxItem> items;

  OutboxItem enqueue(OutboxItem item) {
    final existing = find(item.clientRequestId);
    if (existing != null) {
      return existing;
    }
    items.add(item);
    return item;
  }

  OutboxItem? find(String clientRequestId) {
    for (final item in items) {
      if (item.clientRequestId == clientRequestId) {
        return item;
      }
    }
    return null;
  }

  List<OutboxItem> due(DateTime now) {
    return items.where((item) {
      if (item.state != SyncState.queued && item.state != SyncState.failed) {
        return false;
      }
      final next = item.nextAttemptAt;
      return next == null || !next.isAfter(now);
    }).toList();
  }

  void mark(String id, SyncState state, {String? error}) {
    final item = find(id);
    if (item == null) {
      return;
    }
    item.state = state;
    item.lastError = error;
  }

  /// Visible conflict resolution. Never silently drops clinical/care-team work.
  void resolveConflict(String id, {required bool retry}) {
    final item = find(id);
    if (item == null || item.state != SyncState.conflict) {
      return;
    }
    if (retry) {
      item.state = SyncState.queued;
      item.lastError = null;
      item.nextAttemptAt = null;
    } else {
      item.state = SyncState.failed;
      item.lastError = 'Kept locally after conflict. Not sent.';
    }
  }

  static Duration backoff(int retryCount) {
    final seconds = (1 << retryCount.clamp(0, 6)).clamp(1, 64);
    return Duration(seconds: seconds);
  }

  List<Map<String, dynamic>> toJson() => items.map((e) => e.toJson()).toList();

  factory OutboxQueue.fromJson(List<dynamic> json) => OutboxQueue(
        json.map((e) => OutboxItem.fromJson(Map<String, dynamic>.from(e as Map))).toList(),
      );
}

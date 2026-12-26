// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'models.dart';

/// Live staffmissive care-team contract used by the mobile client.
abstract class StaffmissiveApi {
  Future<HealthStatus> health();
  Future<PrincipalMe> me();
  Future<List<PatientRef>> patients();
  Future<List<ThreadSummary>> threads();
  Future<List<ThreadMessage>> messages(int threadId);
  Future<ThreadSummary> createThread({
    required String patientId,
    required String subject,
    required String body,
    required String idempotencyKey,
  });
  Future<ReplyResult> reply({
    required int threadId,
    required String body,
    required bool sensitive,
    required String idempotencyKey,
  });
  Future<List<CareAlert>> alerts({bool includeAcknowledged = false});
  Future<DateTime?> acknowledgeAlert({
    required int alertId,
    required String idempotencyKey,
    String? expectedVersion,
  });
  Future<List<AssignmentItem>> assignments();
  Future<AiStatus> aiStatus();
  Future<AiSummary> threadSummary(int threadId);
  Future<AiSuggestion> replySuggestion(int threadId, {String instruction = ''});
  Future<SafetyMinimums> safetyMinimums();
  Future<PinnedContent> content(String slug);
}

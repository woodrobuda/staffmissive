// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import '../core/html_unescape.dart';

class ApiException implements Exception {
  ApiException(this.status, this.detail, {this.retryable = false});
  final int status;
  final String detail;
  final bool retryable;

  bool get unauthorized => status == 401;
  bool get conflict => status == 409;
  bool get notFound => status == 404;
  bool get forbidden => status == 403;

  @override
  String toString() => 'ApiException($status)';
}

class HealthStatus {
  HealthStatus({required this.status, required this.version});
  final String status;
  final String version;

  factory HealthStatus.fromJson(Map<String, dynamic> json) => HealthStatus(
        status: json['status'] as String? ?? '',
        version: json['version'] as String? ?? '',
      );
}

class PrincipalMe {
  PrincipalMe({
    required this.id,
    required this.role,
    required this.organizationId,
    required this.capabilities,
  });

  final String id;
  final String role;
  final String organizationId;
  final List<String> capabilities;

  bool get isClinical => role == 'provider' || role == 'nurse';
  bool can(String capability) => capabilities.contains(capability);

  factory PrincipalMe.fromJson(Map<String, dynamic> json) => PrincipalMe(
        id: json['id'] as String,
        role: json['role'] as String,
        organizationId: json['organization_id'] as String,
        capabilities: (json['capabilities'] as List<dynamic>? ?? const <dynamic>[])
            .map((e) => e.toString())
            .toList(),
      );
}

class PatientRef {
  PatientRef({required this.id, required this.organizationId});
  final String id;
  final String organizationId;

  factory PatientRef.fromJson(Map<String, dynamic> json) => PatientRef(
        id: json['id'] as String,
        organizationId: json['organization_id'] as String,
      );
}

class ThreadSummary {
  ThreadSummary({
    required this.id,
    required this.subject,
    required this.patientId,
    required this.providerId,
    required this.createdAt,
    this.emergencyNotice,
  });

  final int id;
  final String subject;
  final String patientId;
  final String providerId;
  final DateTime createdAt;
  final String? emergencyNotice;

  factory ThreadSummary.fromJson(Map<String, dynamic> json) => ThreadSummary(
        id: json['id'] as int,
        subject: unescapeHtml(json['subject'] as String? ?? ''),
        patientId: json['patient_id'] as String,
        providerId: json['provider_id'] as String,
        createdAt: DateTime.parse(json['created_at'] as String),
        emergencyNotice: json['emergency_notice'] as String?,
      );

  Map<String, dynamic> toJson() => <String, dynamic>{
        'id': id,
        'subject': subject,
        'patient_id': patientId,
        'provider_id': providerId,
        'created_at': createdAt.toIso8601String(),
        'emergency_notice': emergencyNotice,
      };
}

class ThreadMessage {
  ThreadMessage({
    required this.id,
    required this.senderId,
    required this.body,
    required this.createdAt,
    this.threadId,
    this.localSyncState,
  });

  final int id;
  final String senderId;
  final String? body;
  final DateTime createdAt;
  final int? threadId;
  final String? localSyncState;

  factory ThreadMessage.fromJson(Map<String, dynamic> json) => ThreadMessage(
        id: json['id'] as int,
        senderId: json['sender_id'] as String,
        body: json['body'] == null ? null : unescapeHtml(json['body'] as String),
        createdAt: DateTime.parse(json['created_at'] as String),
        threadId: json['thread_id'] as int?,
      );

  Map<String, dynamic> toJson() => <String, dynamic>{
        'id': id,
        'sender_id': senderId,
        'body': body,
        'created_at': createdAt.toIso8601String(),
        'thread_id': threadId,
      };
}

class CareAlert {
  CareAlert({
    required this.id,
    required this.kind,
    required this.priority,
    required this.patientId,
    required this.ref,
    required this.detail,
    required this.createdAt,
    this.acknowledgedAt,
  });

  final int id;
  final String kind;
  final String priority;
  final String? patientId;
  final String ref;
  final Map<String, dynamic> detail;
  final DateTime createdAt;
  final DateTime? acknowledgedAt;

  bool get open => acknowledgedAt == null;

  /// Snapshot used as a client-side optimistic concurrency token.
  String get versionToken => '$id:${acknowledgedAt?.toIso8601String() ?? 'open'}';

  factory CareAlert.fromJson(Map<String, dynamic> json) => CareAlert(
        id: json['id'] as int,
        kind: json['kind'] as String,
        priority: json['priority'] as String? ?? 'normal',
        patientId: json['patient_id'] as String?,
        ref: json['ref'] as String? ?? '',
        detail: Map<String, dynamic>.from(json['detail'] as Map? ?? const <String, dynamic>{}),
        createdAt: DateTime.parse(json['created_at'] as String),
        acknowledgedAt: json['acknowledged_at'] == null
            ? null
            : DateTime.parse(json['acknowledged_at'] as String),
      );

  Map<String, dynamic> toJson() => <String, dynamic>{
        'id': id,
        'kind': kind,
        'priority': priority,
        'patient_id': patientId,
        'ref': ref,
        'detail': detail,
        'created_at': createdAt.toIso8601String(),
        'acknowledged_at': acknowledgedAt?.toIso8601String(),
      };
}

class AssignmentItem {
  AssignmentItem({
    required this.id,
    required this.instrumentId,
    required this.instrumentVersion,
    required this.status,
    required this.patientId,
    required this.hasResult,
    this.dueAt,
  });

  final int id;
  final String instrumentId;
  final int instrumentVersion;
  final String status;
  final String patientId;
  final bool hasResult;
  final DateTime? dueAt;

  String get versionToken => '$id:$status:$instrumentVersion';

  factory AssignmentItem.fromJson(Map<String, dynamic> json) => AssignmentItem(
        id: json['id'] as int,
        instrumentId: json['instrument_id'] as String,
        instrumentVersion: json['instrument_version'] as int,
        status: json['status'] as String,
        patientId: json['patient_id'] as String? ?? '',
        hasResult: json['has_result'] as bool? ?? false,
        dueAt: json['due_at'] == null ? null : DateTime.parse(json['due_at'] as String),
      );

  Map<String, dynamic> toJson() => <String, dynamic>{
        'id': id,
        'instrument_id': instrumentId,
        'instrument_version': instrumentVersion,
        'status': status,
        'patient_id': patientId,
        'has_result': hasResult,
        'due_at': dueAt?.toIso8601String(),
      };
}

class AiStatus {
  AiStatus({
    required this.aiFeatures,
    required this.deploymentEnabled,
    required this.orgEnabled,
    required this.label,
  });

  final String aiFeatures;
  final bool deploymentEnabled;
  final bool orgEnabled;
  final String label;

  bool get enabled => aiFeatures == 'enabled' && deploymentEnabled && orgEnabled;

  factory AiStatus.disabled() => AiStatus(
        aiFeatures: 'disabled',
        deploymentEnabled: false,
        orgEnabled: false,
        label: '',
      );

  factory AiStatus.fromJson(Map<String, dynamic> json) => AiStatus(
        aiFeatures: json['ai_features'] as String? ?? 'disabled',
        deploymentEnabled: json['deployment_enabled'] as bool? ?? false,
        orgEnabled: json['org_enabled'] as bool? ?? false,
        label: json['label'] as String? ?? '',
      );
}

class AiSummary {
  AiSummary({
    required this.threadId,
    required this.summary,
    required this.label,
  });

  final int threadId;
  final String summary;
  final String label;

  factory AiSummary.fromJson(Map<String, dynamic> json) => AiSummary(
        threadId: json['thread_id'] as int,
        summary: unescapeHtml(json['summary'] as String? ?? ''),
        label: json['label'] as String? ?? '',
      );
}

class AiSuggestion {
  AiSuggestion({
    required this.threadId,
    required this.suggestion,
    required this.label,
    required this.sent,
    this.withheldReason,
  });

  final int threadId;
  final String? suggestion;
  final String label;
  final bool sent;
  final String? withheldReason;

  factory AiSuggestion.fromJson(Map<String, dynamic> json) => AiSuggestion(
        threadId: json['thread_id'] as int,
        suggestion: json['suggestion'] == null ? null : unescapeHtml(json['suggestion'] as String),
        label: json['label'] as String? ?? '',
        sent: json['sent'] as bool? ?? false,
        withheldReason: json['withheld_reason'] as String?,
      );
}

class ReplyResult {
  ReplyResult({
    required this.id,
    required this.threadId,
    required this.warnings,
    this.emergencyNotice,
  });

  final int id;
  final int threadId;
  final List<String> warnings;
  final String? emergencyNotice;

  factory ReplyResult.fromJson(Map<String, dynamic> json) => ReplyResult(
        id: json['id'] as int,
        threadId: json['thread_id'] as int,
        warnings: (json['warnings'] as List<dynamic>? ?? const <dynamic>[])
            .map((e) => e.toString())
            .toList(),
        emergencyNotice: json['emergency_notice'] as String?,
      );
}

class PinnedContent {
  PinnedContent({
    required this.slug,
    required this.revision,
    required this.title,
    required this.body,
    required this.sha256,
  });

  final String slug;
  final int revision;
  final String title;
  final String body;
  final String sha256;

  factory PinnedContent.fromJson(Map<String, dynamic> json) => PinnedContent(
        slug: json['slug'] as String,
        revision: json['revision'] as int,
        title: unescapeHtml(json['title'] as String? ?? ''),
        body: unescapeHtml(json['body'] as String? ?? ''),
        sha256: json['sha256'] as String? ?? '',
      );
}

class SafetyMinimums {
  SafetyMinimums({required this.emergencyNotice, required this.lockedMinimums});
  final String emergencyNotice;
  final Map<String, dynamic> lockedMinimums;

  factory SafetyMinimums.fromJson(Map<String, dynamic> json) => SafetyMinimums(
        emergencyNotice: json['emergency_notice'] as String? ?? '',
        lockedMinimums: Map<String, dynamic>.from(
          json['locked_minimums'] as Map? ?? const <String, dynamic>{},
        ),
      );
}

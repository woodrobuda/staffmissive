// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import '../core/constants.dart';
import 'models.dart';
import 'staffmissive_api.dart';

/// In-memory synthetic backend for local evaluation and tests. No PHI.
class SyntheticStaffmissiveApi implements StaffmissiveApi {
  SyntheticStaffmissiveApi({
    this.role = 'provider',
    this.aiEnabled = false,
    this.failNextWith,
  });

  final String role;
  bool aiEnabled;
  ApiException? failNextWith;
  final Map<String, ReplyResult> _replyByKey = <String, ReplyResult>{};
  final Map<String, ThreadSummary> _threadByKey = <String, ThreadSummary>{};
  int _nextMessageId = 3;
  int _nextThreadId = 2;

  final List<ThreadSummary> _threads = <ThreadSummary>[
    ThreadSummary(
      id: 1,
      subject: 'Synthetic follow-up',
      patientId: 'patient-1',
      providerId: 'provider-1',
      createdAt: DateTime.utc(2026, 1, 2, 15),
      emergencyNotice: AppCopy.emergency,
    ),
  ];

  final Map<int, List<ThreadMessage>> _messages = <int, List<ThreadMessage>>{
    1: <ThreadMessage>[
      ThreadMessage(
        id: 1,
        senderId: 'provider-1',
        body: 'Synthetic check-in. This is not clinical advice.',
        createdAt: DateTime.utc(2026, 1, 2, 15),
        threadId: 1,
      ),
      ThreadMessage(
        id: 2,
        senderId: 'patient-1',
        body: 'Synthetic reply from patient-1.',
        createdAt: DateTime.utc(2026, 1, 2, 16),
        threadId: 1,
      ),
    ],
  };

  final List<CareAlert> _alerts = <CareAlert>[
    CareAlert(
      id: 11,
      kind: 'self_harm_item',
      priority: 'urgent',
      patientId: 'patient-1',
      ref: 'assignment:1',
      detail: <String, dynamic>{'source': 'synthetic'},
      createdAt: DateTime.utc(2026, 1, 3, 9),
    ),
    CareAlert(
      id: 12,
      kind: 'unreviewed_result',
      priority: 'high',
      patientId: 'patient-1',
      ref: 'assignment:2',
      detail: <String, dynamic>{'source': 'synthetic'},
      createdAt: DateTime.utc(2026, 1, 3, 10),
    ),
  ];

  void _maybeFail() {
    final fail = failNextWith;
    if (fail != null) {
      failNextWith = null;
      throw fail;
    }
  }

  @override
  Future<HealthStatus> health() async => HealthStatus(status: 'ok', version: 'synthetic');

  @override
  Future<PrincipalMe> me() async {
    _maybeFail();
    final caps = switch (role) {
      'provider' => <String>[
          'patients.list',
          'results.read',
          'surveys.assign',
          'messages.read',
          'messages.send',
          'threads.create',
          'ai.assist',
        ],
      'nurse' => <String>[
          'patients.list',
          'results.read',
          'messages.read',
          'messages.send',
          'threads.create',
          'ai.assist',
        ],
      'front_desk' => <String>['appointments.manage', 'contacts.read'],
      'admin' => <String>['settings.manage', 'audit.verify', 'care.manage'],
      _ => <String>[],
    };
    return PrincipalMe(
      id: role == 'nurse' ? 'nurse-1' : '$role-1',
      role: role,
      organizationId: 'org-1',
      capabilities: caps,
    );
  }

  @override
  Future<List<PatientRef>> patients() async {
    _maybeFail();
    if (role != 'provider' && role != 'nurse') {
      throw ApiException(403, 'Insufficient role');
    }
    return <PatientRef>[PatientRef(id: 'patient-1', organizationId: 'org-1')];
  }

  @override
  Future<List<ThreadSummary>> threads() async {
    _maybeFail();
    return List<ThreadSummary>.from(_threads);
  }

  @override
  Future<List<ThreadMessage>> messages(int threadId) async {
    _maybeFail();
    return List<ThreadMessage>.from(_messages[threadId] ?? const <ThreadMessage>[]);
  }

  @override
  Future<ThreadSummary> createThread({
    required String patientId,
    required String subject,
    required String body,
    required String idempotencyKey,
  }) async {
    _maybeFail();
    final existing = _threadByKey[idempotencyKey];
    if (existing != null) {
      return existing;
    }
    final thread = ThreadSummary(
      id: _nextThreadId++,
      subject: subject,
      patientId: patientId,
      providerId: 'provider-1',
      createdAt: DateTime.now().toUtc(),
      emergencyNotice: AppCopy.emergency,
    );
    _threads.add(thread);
    _messages[thread.id] = <ThreadMessage>[
      ThreadMessage(
        id: _nextMessageId++,
        senderId: 'provider-1',
        body: body,
        createdAt: thread.createdAt,
        threadId: thread.id,
      ),
    ];
    _threadByKey[idempotencyKey] = thread;
    return thread;
  }

  @override
  Future<ReplyResult> reply({
    required int threadId,
    required String body,
    required bool sensitive,
    required String idempotencyKey,
  }) async {
    _maybeFail();
    final existing = _replyByKey[idempotencyKey];
    if (existing != null) {
      return existing;
    }
    final msg = ThreadMessage(
      id: _nextMessageId++,
      senderId: 'provider-1',
      body: body,
      createdAt: DateTime.now().toUtc(),
      threadId: threadId,
    );
    _messages.putIfAbsent(threadId, () => <ThreadMessage>[]).add(msg);
    final result = ReplyResult(
      id: msg.id,
      threadId: threadId,
      warnings: const <String>[],
      emergencyNotice: AppCopy.emergency,
    );
    _replyByKey[idempotencyKey] = result;
    return result;
  }

  @override
  Future<List<CareAlert>> alerts({bool includeAcknowledged = false}) async {
    _maybeFail();
    return _alerts.where((a) => includeAcknowledged || a.open).toList();
  }

  @override
  Future<DateTime?> acknowledgeAlert({
    required int alertId,
    required String idempotencyKey,
    String? expectedVersion,
  }) async {
    _maybeFail();
    final index = _alerts.indexWhere((a) => a.id == alertId);
    if (index < 0) {
      throw ApiException(404, 'Alert not found');
    }
    final current = _alerts[index];
    if (expectedVersion != null && current.open && current.versionToken != expectedVersion) {
      throw ApiException(409, 'Alert changed on the server. Review before acknowledging.');
    }
    if (current.open) {
      _alerts[index] = CareAlert(
        id: current.id,
        kind: current.kind,
        priority: current.priority,
        patientId: current.patientId,
        ref: current.ref,
        detail: current.detail,
        createdAt: current.createdAt,
        acknowledgedAt: DateTime.now().toUtc(),
      );
    }
    return _alerts[index].acknowledgedAt;
  }

  @override
  Future<List<AssignmentItem>> assignments() async {
    _maybeFail();
    return <AssignmentItem>[
      AssignmentItem(
        id: 2,
        instrumentId: 'wellbeing-demo',
        instrumentVersion: 1,
        status: 'completed',
        patientId: 'patient-1',
        hasResult: true,
      ),
    ];
  }

  @override
  Future<AiStatus> aiStatus() async {
    if (!aiEnabled) {
      return AiStatus.disabled();
    }
    return AiStatus(
      aiFeatures: 'enabled',
      deploymentEnabled: true,
      orgEnabled: true,
      label: AppCopy.aiDraftLabel,
    );
  }

  @override
  Future<AiSummary> threadSummary(int threadId) async {
    if (!aiEnabled) {
      throw ApiException(404, 'Feature not enabled');
    }
    return AiSummary(
      threadId: threadId,
      summary: 'Synthetic advisory summary. Verify against the thread.',
      label: AppCopy.aiAdvisory,
    );
  }

  @override
  Future<AiSuggestion> replySuggestion(int threadId, {String instruction = ''}) async {
    if (!aiEnabled) {
      throw ApiException(404, 'Feature not enabled');
    }
    return AiSuggestion(
      threadId: threadId,
      suggestion: 'Synthetic draft reply. Review before sending.',
      label: AppCopy.aiDraftLabel,
      sent: false,
    );
  }

  @override
  Future<SafetyMinimums> safetyMinimums() async => SafetyMinimums(
        emergencyNotice: AppCopy.emergency,
        lockedMinimums: <String, dynamic>{'crisis_handoff': 'always on'},
      );

  @override
  Future<PinnedContent> content(String slug) async => PinnedContent(
        slug: slug,
        revision: 1,
        title: 'Synthetic education',
        body: 'Pinned guidopress snapshot for synthetic review.',
        sha256: '0' * 64,
      );

  /// Test helper: mark an alert acknowledged by another clinician.
  void forceAcknowledge(int alertId) {
    final index = _alerts.indexWhere((a) => a.id == alertId);
    if (index < 0) {
      return;
    }
    final current = _alerts[index];
    _alerts[index] = CareAlert(
      id: current.id,
      kind: current.kind,
      priority: current.priority,
      patientId: current.patientId,
      ref: current.ref,
      detail: current.detail,
      createdAt: current.createdAt,
      acknowledgedAt: DateTime.utc(2026, 1, 4),
    );
  }
}

// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:flutter/foundation.dart';
import 'package:uuid/uuid.dart';

import '../api/http_staffmissive_api.dart';
import '../api/models.dart';
import '../api/staffmissive_api.dart';
import '../api/synthetic_staffmissive_api.dart';
import '../core/config.dart';
import '../core/constants.dart';
import '../core/input_validation.dart';
import '../core/redacting_logger.dart';
import '../security/secret_store.dart';
import '../security/session_lock.dart';
import '../storage/encrypted_store.dart';
import '../sync/outbox.dart';
import '../sync/sync_engine.dart';

class CareTeamController extends ChangeNotifier {
  CareTeamController({
    required this.config,
    required this.api,
    required this.secrets,
    required this.store,
    required this.lock,
    required this.logger,
    Uuid? uuid,
  }) : _uuid = uuid ?? const Uuid();

  AppConfig config;
  StaffmissiveApi api;
  final SecretStore secrets;
  final EncryptedLocalStore store;
  final SessionLock lock;
  final RedactingLogger logger;
  final Uuid _uuid;

  PrincipalMe? me;
  List<PatientRef> patients = <PatientRef>[];
  List<ThreadSummary> threads = <ThreadSummary>[];
  List<CareAlert> alerts = <CareAlert>[];
  List<AssignmentItem> assignments = <AssignmentItem>[];
  Map<int, List<ThreadMessage>> messages = <int, List<ThreadMessage>>{};
  OutboxQueue outbox = OutboxQueue();
  AiStatus aiStatus = AiStatus.disabled();
  String? banner;
  String? lastError;
  bool signedIn = false;
  bool busy = false;
  bool usingSynthetic = false;
  bool aiUiEnabled = false;
  String inboxFilter = 'open';
  List<Map<String, dynamic>> handoffs = <Map<String, dynamic>>[];
  List<Map<String, dynamic>> escalations = <Map<String, dynamic>>[];
  PinnedContent? pinnedContent;

  SyncEngine get _sync => SyncEngine(api: api, queue: outbox, logger: logger);

  Future<void> bootstrap() async {
    await store.load();
    _restoreCache();
    notifyListeners();
  }

  Future<void> signIn({
    required String baseUrl,
    String? token,
    String? demoUser,
    bool synthetic = false,
  }) async {
    lastError = null;
    busy = true;
    notifyListeners();
    try {
      usingSynthetic = synthetic;
      if (synthetic) {
        if (api is! SyntheticStaffmissiveApi) {
          api = SyntheticStaffmissiveApi();
        }
      } else {
        final urlError = InputValidation.httpsBaseUrl(
          baseUrl,
          allowCleartext: config.allowCleartextDebug,
        );
        if (urlError != null) {
          throw ApiException(422, urlError);
        }
        config = config.copyWith(
          baseUrl: Uri.parse(baseUrl.trim()),
          warnEphemeralDevKeys: demoUser != null && demoUser.isNotEmpty,
        );
        final httpApi = HttpStaffmissiveApi(config: config, logger: logger);
        if (token != null && token.isNotEmpty) {
          final tokenError = InputValidation.accessToken(token);
          if (tokenError != null) {
            throw ApiException(422, tokenError);
          }
          await secrets.write(SecretKeys.accessToken, token.trim());
          httpApi.accessToken = token.trim();
        }
        if (demoUser != null && demoUser.isNotEmpty) {
          final idError = InputValidation.personId(demoUser);
          if (idError != null) {
            throw ApiException(422, idError);
          }
          await secrets.write(SecretKeys.demoUser, demoUser.trim());
          httpApi.demoUser = demoUser.trim();
        }
        api = httpApi;
      }
      me = await api.me();
      if (me!.role == 'patient') {
        throw ApiException(403, 'This app is for care-team staff roles.');
      }
      signedIn = true;
      await refresh();
      if (config.warnEphemeralDevKeys || usingSynthetic) {
        banner = AppCopy.ephemeralKeyWarning;
      }
    } on ApiException catch (e) {
      lastError = e.detail;
      signedIn = false;
    } finally {
      busy = false;
      notifyListeners();
    }
  }

  Future<void> signOut() async {
    signedIn = false;
    me = null;
    await secrets.delete(SecretKeys.accessToken);
    await secrets.delete(SecretKeys.demoUser);
    await store.wipe();
    await store.load();
    outbox = OutboxQueue();
    lock.lock(LockReason.manual);
    notifyListeners();
  }

  Future<void> refresh() async {
    if (!signedIn) {
      return;
    }
    try {
      if (me!.isClinical) {
        patients = await api.patients();
        threads = await api.threads();
        assignments = me!.can('results.read') ? await api.assignments() : <AssignmentItem>[];
      }
      alerts = await api.alerts(includeAcknowledged: true);
      aiStatus = await api.aiStatus();
      await _persistCache();
      lastError = null;
    } on ApiException catch (e) {
      lastError = e.detail;
      if (e.unauthorized) {
        signedIn = false;
      }
    }
    notifyListeners();
  }

  List<CareAlert> get visibleAlerts {
    Iterable<CareAlert> rows = alerts;
    switch (inboxFilter) {
      case 'urgent':
        rows = rows.where((a) => a.priority == 'urgent' && a.open);
      case 'high':
        rows = rows.where((a) => a.priority == 'high' && a.open);
      case 'assigned':
        rows = rows.where((a) => a.open);
      case 'acknowledged':
        rows = rows.where((a) => !a.open);
      default:
        rows = rows.where((a) => a.open);
    }
    final list = rows.toList()
      ..sort((a, b) {
        const order = <String, int>{'urgent': 0, 'high': 1, 'normal': 2};
        return (order[a.priority] ?? 9).compareTo(order[b.priority] ?? 9);
      });
    return list;
  }

  Future<void> openThread(int threadId) async {
    try {
      messages[threadId] = await api.messages(threadId);
      await _persistCache();
    } on ApiException catch (e) {
      lastError = e.detail;
    }
    notifyListeners();
  }

  Future<void> queueReply({
    required int threadId,
    required String body,
    bool sensitive = false,
  }) async {
    final error = InputValidation.messageBody(body);
    if (error != null) {
      lastError = error;
      notifyListeners();
      return;
    }
    final id = _newIdempotencyKey();
    outbox.enqueue(
      OutboxItem(
        clientRequestId: id,
        kind: OutboxKind.reply,
        payload: <String, dynamic>{
          'thread_id': threadId,
          'body': InputValidation.cleanText(body),
          'sensitive': sensitive,
        },
        createdAt: DateTime.now().toUtc(),
      ),
    );
    messages.putIfAbsent(threadId, () => <ThreadMessage>[]).add(
          ThreadMessage(
            id: -outbox.items.length,
            senderId: me?.id ?? 'staff',
            body: InputValidation.cleanText(body),
            createdAt: DateTime.now().toUtc(),
            threadId: threadId,
            localSyncState: SyncState.queued.name,
          ),
        );
    await _persistCache();
    notifyListeners();
    await flushOutbox();
  }

  Future<void> queueAcknowledge(CareAlert alert) async {
    final id = _newIdempotencyKey();
    outbox.enqueue(
      OutboxItem(
        clientRequestId: id,
        kind: OutboxKind.acknowledgeAlert,
        payload: <String, dynamic>{'alert_id': alert.id},
        createdAt: DateTime.now().toUtc(),
        expectedVersion: alert.versionToken,
      ),
    );
    await _persistCache();
    notifyListeners();
    await flushOutbox();
  }

  Future<void> queueHandoff({
    required String successorNote,
    required List<String> checklist,
    int? threadId,
  }) async {
    final body = InputValidation.cleanText(
      'Shift handoff (synthetic workflow).\nChecklist: ${checklist.join('; ')}\nNote: $successorNote',
    );
    final id = _newIdempotencyKey();
    handoffs.add(<String, dynamic>{
      'id': id,
      'checklist': checklist,
      'note': successorNote,
      'created_at': DateTime.now().toUtc().toIso8601String(),
      'thread_id': threadId,
    });
    outbox.enqueue(
      OutboxItem(
        clientRequestId: id,
        kind: OutboxKind.handoff,
        payload: <String, dynamic>{
          'thread_id': threadId,
          'body': body,
        },
        createdAt: DateTime.now().toUtc(),
      ),
    );
    await _persistCache();
    notifyListeners();
    await flushOutbox();
  }

  Future<void> queueEscalation({
    required CareAlert alert,
    required String reason,
  }) async {
    final error = InputValidation.escalationReason(reason);
    if (error != null) {
      lastError = error;
      notifyListeners();
      return;
    }
    final id = _newIdempotencyKey();
    escalations.add(<String, dynamic>{
      'id': id,
      'alert_id': alert.id,
      'reason': InputValidation.cleanText(reason),
      'created_at': DateTime.now().toUtc().toIso8601String(),
      'priority': alert.priority,
    });
    outbox.enqueue(
      OutboxItem(
        clientRequestId: id,
        kind: OutboxKind.escalate,
        payload: <String, dynamic>{'alert_id': alert.id, 'reason': reason},
        createdAt: DateTime.now().toUtc(),
        expectedVersion: alert.versionToken,
      ),
    );
    await _persistCache();
    notifyListeners();
    await flushOutbox();
  }

  Future<void> flushOutbox() async {
    await _sync.flush();
    await refresh();
    await _persistCache();
    notifyListeners();
  }

  Future<void> resolveConflict(String id, {required bool retry}) async {
    outbox.resolveConflict(id, retry: retry);
    await _persistCache();
    notifyListeners();
    if (retry) {
      await flushOutbox();
    }
  }

  Future<AiSummary?> requestSummary(int threadId) async {
    if (!aiStatus.enabled || !aiUiEnabled) {
      lastError = 'AI assistance is off.';
      notifyListeners();
      return null;
    }
    try {
      return await api.threadSummary(threadId);
    } on ApiException catch (e) {
      lastError = e.detail;
      notifyListeners();
      return null;
    }
  }

  Future<void> loadPinnedContent({String slug = 'wellbeing-guide'}) async {
    try {
      pinnedContent = await api.content(slug);
      lastError = null;
    } on ApiException catch (e) {
      lastError = e.detail;
    }
    notifyListeners();
  }

  void setAiUiEnabled(bool value) {
    aiUiEnabled = value && aiStatus.enabled;
    notifyListeners();
  }

  void setInboxFilter(String value) {
    inboxFilter = value;
    notifyListeners();
  }

  String _newIdempotencyKey() => 'm-${_uuid.v4()}';

  void _restoreCache() {
    final snap = store.snapshot();
    threads = (snap['threads'] as List<dynamic>? ?? const <dynamic>[])
        .map((e) => ThreadSummary.fromJson(Map<String, dynamic>.from(e as Map)))
        .toList();
    alerts = (snap['alerts'] as List<dynamic>? ?? const <dynamic>[])
        .map((e) => CareAlert.fromJson(Map<String, dynamic>.from(e as Map)))
        .toList();
    assignments = (snap['assignments'] as List<dynamic>? ?? const <dynamic>[])
        .map((e) => AssignmentItem.fromJson(Map<String, dynamic>.from(e as Map)))
        .toList();
    final rawMessages = Map<String, dynamic>.from(snap['messages'] as Map? ?? const <String, dynamic>{});
    messages = rawMessages.map(
      (key, value) => MapEntry(
        int.parse(key),
        (value as List<dynamic>)
            .map((e) => ThreadMessage.fromJson(Map<String, dynamic>.from(e as Map)))
            .toList(),
      ),
    );
    outbox = OutboxQueue.fromJson(snap['outbox'] as List<dynamic>? ?? const <dynamic>[]);
    handoffs = (snap['handoffs'] as List<dynamic>? ?? const <dynamic>[])
        .map((e) => Map<String, dynamic>.from(e as Map))
        .toList();
    escalations = (snap['escalations'] as List<dynamic>? ?? const <dynamic>[])
        .map((e) => Map<String, dynamic>.from(e as Map))
        .toList();
  }

  Future<void> _persistCache() async {
    final snap = store.snapshot();
    snap['threads'] = threads.map((e) => e.toJson()).toList();
    snap['alerts'] = alerts.map((e) => e.toJson()).toList();
    snap['assignments'] = assignments.map((e) => e.toJson()).toList();
    snap['messages'] = messages.map(
      (key, value) => MapEntry(key.toString(), value.map((e) => e.toJson()).toList()),
    );
    snap['outbox'] = outbox.toJson();
    snap['handoffs'] = handoffs;
    snap['escalations'] = escalations;
    await store.replace(snap);
  }
}

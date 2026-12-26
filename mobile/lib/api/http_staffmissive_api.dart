// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;
import 'package:http/io_client.dart';

import '../core/config.dart';
import '../core/input_validation.dart';
import '../core/redacting_logger.dart';
import '../core/tls_policy.dart';
import 'models.dart';
import 'staffmissive_api.dart';

class HttpStaffmissiveApi implements StaffmissiveApi {
  HttpStaffmissiveApi({
    required this.config,
    required this.logger,
    this.accessToken,
    this.demoUser,
    http.Client? client,
  }) : _client = client ?? _buildClient(config);

  final AppConfig config;
  final RedactingLogger logger;
  String? accessToken;
  String? demoUser;
  final http.Client _client;

  static http.Client _buildClient(AppConfig config) {
    if (config.tls.pinningEnabled) {
      return IOClient(config.tls.createHttpClient());
    }
    return http.Client();
  }

  Map<String, String> _headers({String? idempotencyKey}) {
    final headers = <String, String>{
      'accept': 'application/json',
      'content-type': 'application/json',
    };
    final token = accessToken;
    if (token != null && token.isNotEmpty) {
      headers['authorization'] = 'Bearer $token';
    } else if (config.demoIdentityAllowed && demoUser != null && demoUser!.isNotEmpty) {
      headers['x-demo-user'] = demoUser!;
    }
    if (idempotencyKey != null) {
      headers['idempotency-key'] = idempotencyKey;
      headers['x-client-request-id'] = idempotencyKey;
    }
    return headers;
  }

  Uri _uri(String path, [Map<String, String>? query]) {
    final base = config.baseUrl;
    config.tls.assertUrlAllowed(base);
    return base.replace(path: path, queryParameters: query);
  }

  Future<dynamic> _send(
    String method,
    String path, {
    Map<String, dynamic>? body,
    Map<String, String>? query,
    String? idempotencyKey,
  }) async {
    final uri = _uri(path, query);
    final started = DateTime.now();
    late http.Response response;
    try {
      final encoded = body == null ? null : json.encode(body);
      switch (method) {
        case 'GET':
          response = await _client.get(uri, headers: _headers(idempotencyKey: idempotencyKey));
        case 'POST':
          response = await _client.post(
            uri,
            headers: _headers(idempotencyKey: idempotencyKey),
            body: encoded,
          );
        default:
          throw ApiException(500, 'Unsupported method');
      }
    } on TlsPolicyException {
      rethrow;
    } on SocketException {
      logger.event('http_network', {'method': method, 'route': path, 'error_class': 'network'});
      throw ApiException(0, 'Network unavailable. The action stays in the offline queue.', retryable: true);
    } on HandshakeException {
      logger.event('http_tls', {'method': method, 'route': path, 'error_class': 'tls'});
      throw ApiException(0, 'TLS handshake failed. Check certificate pins and TLS 1.3.', retryable: false);
    }

    final elapsed = DateTime.now().difference(started).inMilliseconds;
    logger.event('http', {
      'method': method,
      'route': path,
      'status': response.statusCode,
      'duration_ms': elapsed,
    });

    if (config.tls.pinningEnabled) {
      // Pin enforcement for dart:io clients happens at handshake when using HttpClient.
      // A mismatch surfaces as HandshakeException above.
    }

    if (response.statusCode == 401) {
      throw ApiException(401, 'Session expired. Sign in again.');
    }
    if (response.statusCode >= 500) {
      throw ApiException(response.statusCode, 'Server unavailable. Retry is safe.', retryable: true);
    }
    if (response.statusCode >= 400) {
      throw ApiException(response.statusCode, _detail(response), retryable: false);
    }
    if (response.body.isEmpty) {
      return <String, dynamic>{};
    }
    return json.decode(response.body);
  }

  String _detail(http.Response response) {
    try {
      final decoded = json.decode(response.body);
      if (decoded is Map && decoded['detail'] is String) {
        return decoded['detail'] as String;
      }
    } catch (_) {
      // Fall through to a generic message. Never echo response bodies into logs.
    }
    return 'Request failed (${response.statusCode}).';
  }

  List<Map<String, dynamic>> _list(dynamic decoded) {
    return (decoded as List<dynamic>).map((e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  @override
  Future<HealthStatus> health() async {
    final json = await _send('GET', '/health') as Map<String, dynamic>;
    return HealthStatus.fromJson(json);
  }

  @override
  Future<PrincipalMe> me() async {
    final json = await _send('GET', '/me') as Map<String, dynamic>;
    return PrincipalMe.fromJson(json);
  }

  @override
  Future<List<PatientRef>> patients() async {
    final json = await _send('GET', '/provider/patients');
    return _list(json).map(PatientRef.fromJson).toList();
  }

  @override
  Future<List<ThreadSummary>> threads() async {
    final json = await _send('GET', '/messages/threads');
    return _list(json).map(ThreadSummary.fromJson).toList();
  }

  @override
  Future<List<ThreadMessage>> messages(int threadId) async {
    final json = await _send('GET', '/messages/threads/$threadId/messages');
    return _list(json).map(ThreadMessage.fromJson).toList();
  }

  @override
  Future<ThreadSummary> createThread({
    required String patientId,
    required String subject,
    required String body,
    required String idempotencyKey,
  }) async {
    _requireKey(idempotencyKey);
    final json = await _send(
      'POST',
      '/messages/threads',
      body: <String, dynamic>{
        'patient_id': patientId,
        'subject': InputValidation.cleanText(subject),
        'body': InputValidation.cleanText(body),
      },
      idempotencyKey: idempotencyKey,
    ) as Map<String, dynamic>;
    return ThreadSummary.fromJson(json);
  }

  @override
  Future<ReplyResult> reply({
    required int threadId,
    required String body,
    required bool sensitive,
    required String idempotencyKey,
  }) async {
    _requireKey(idempotencyKey);
    final json = await _send(
      'POST',
      '/messages/threads/$threadId/messages',
      body: <String, dynamic>{
        'body': InputValidation.cleanText(body),
        'sensitive': sensitive,
      },
      idempotencyKey: idempotencyKey,
    ) as Map<String, dynamic>;
    return ReplyResult.fromJson(json);
  }

  @override
  Future<List<CareAlert>> alerts({bool includeAcknowledged = false}) async {
    final json = await _send(
      'GET',
      '/staff/alerts',
      query: <String, String>{'include_acknowledged': includeAcknowledged.toString()},
    );
    return _list(json).map(CareAlert.fromJson).toList();
  }

  @override
  Future<DateTime?> acknowledgeAlert({
    required int alertId,
    required String idempotencyKey,
    String? expectedVersion,
  }) async {
    _requireKey(idempotencyKey);
    if (expectedVersion != null) {
      final current = await alerts(includeAcknowledged: true);
      CareAlert? match;
      for (final alert in current) {
        if (alert.id == alertId) {
          match = alert;
          break;
        }
      }
      if (match == null) {
        throw ApiException(404, 'Alert not found');
      }
      if (match.versionToken != expectedVersion && match.open) {
        throw ApiException(409, 'Alert changed on the server. Review before acknowledging.');
      }
    }
    final json = await _send(
      'POST',
      '/staff/alerts/$alertId/acknowledge',
      idempotencyKey: idempotencyKey,
    ) as Map<String, dynamic>;
    final at = json['acknowledged_at'] as String?;
    return at == null ? null : DateTime.parse(at);
  }

  @override
  Future<List<AssignmentItem>> assignments() async {
    final json = await _send('GET', '/provider/assignments');
    return _list(json).map(AssignmentItem.fromJson).toList();
  }

  @override
  Future<AiStatus> aiStatus() async {
    try {
      final json = await _send('GET', '/staff/ai/status') as Map<String, dynamic>;
      return AiStatus.fromJson(json);
    } on ApiException catch (e) {
      if (e.notFound || e.forbidden) {
        return AiStatus.disabled();
      }
      rethrow;
    }
  }

  @override
  Future<AiSummary> threadSummary(int threadId) async {
    final json = await _send('POST', '/staff/ai/threads/$threadId/summary') as Map<String, dynamic>;
    return AiSummary.fromJson(json);
  }

  @override
  Future<AiSuggestion> replySuggestion(int threadId, {String instruction = ''}) async {
    final json = await _send(
      'POST',
      '/staff/ai/threads/$threadId/reply-suggestion',
      body: <String, dynamic>{'instruction': InputValidation.cleanText(instruction)},
    ) as Map<String, dynamic>;
    return AiSuggestion.fromJson(json);
  }

  @override
  Future<SafetyMinimums> safetyMinimums() async {
    final json = await _send('GET', '/safety/minimums') as Map<String, dynamic>;
    return SafetyMinimums.fromJson(json);
  }

  @override
  Future<PinnedContent> content(String slug) async {
    final error = InputValidation.slug(slug);
    if (error != null) {
      throw ApiException(422, error);
    }
    final json = await _send('GET', '/content/$slug') as Map<String, dynamic>;
    return PinnedContent.fromJson(json);
  }

  void _requireKey(String key) {
    final error = InputValidation.idempotencyKey(key);
    if (error != null) {
      throw ApiException(422, error);
    }
  }
}

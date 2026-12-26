// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:staffmissive/api/http_staffmissive_api.dart';
import 'package:staffmissive/core/config.dart';
import 'package:staffmissive/core/redacting_logger.dart';

void main() {
  test('HTTP client maps live staffmissive routes and idempotency headers', () async {
    final seen = <String>[];
    final client = MockClient((request) async {
      seen.add('${request.method} ${request.url.path}');
      if (request.method == 'POST') {
        expect(request.headers['idempotency-key'], 'client-key-1');
      }
      switch ('${request.method} ${request.url.path}') {
        case 'GET /health':
          return http.Response(json.encode({'status': 'ok', 'version': '1.0.0'}), 200);
        case 'GET /me':
          return http.Response(
            json.encode({
              'id': 'provider-1',
              'role': 'provider',
              'organization_id': 'org-1',
              'capabilities': ['messages.read', 'messages.send'],
            }),
            200,
          );
        case 'GET /messages/threads':
          return http.Response(
            json.encode([
              {
                'id': 1,
                'subject': 'Hello &amp; team',
                'patient_id': 'patient-1',
                'provider_id': 'provider-1',
                'created_at': '2026-01-02T15:00:00Z',
              },
            ]),
            200,
          );
        case 'POST /messages/threads/1/messages':
          return http.Response(
            json.encode({'id': 9, 'thread_id': 1, 'warnings': <String>[], 'emergency_notice': 'n'}),
            200,
          );
        case 'GET /staff/ai/status':
          return http.Response(
            json.encode({
              'ai_features': 'disabled',
              'deployment_enabled': false,
              'org_enabled': false,
              'label': '',
            }),
            200,
          );
        default:
          return http.Response(json.encode({'detail': 'not found'}), 404);
      }
    });

    final api = HttpStaffmissiveApi(
      config: AppConfig(
        baseUrl: Uri.parse('https://staffmissive.example.invalid'),
        releaseMode: true,
        allowCleartextDebug: false,
        demoIdentityAllowed: false,
        spkiPins: const <String>[],
        idleTimeout: const Duration(minutes: 5),
        warnEphemeralDevKeys: false,
      ),
      logger: RedactingLogger(),
      accessToken: 'synthetic-token',
      client: client,
    );

    expect((await api.health()).status, 'ok');
    expect((await api.me()).role, 'provider');
    final threads = await api.threads();
    expect(threads.single.subject, 'Hello & team');
    final reply = await api.reply(
      threadId: 1,
      body: 'Synthetic reply',
      sensitive: false,
      idempotencyKey: 'client-key-1',
    );
    expect(reply.id, 9);
    expect((await api.aiStatus()).enabled, isFalse);
    expect(seen, contains('GET /staff/ai/status'));
  });

  test('401 and 409 surface as ApiException', () async {
    final client = MockClient((request) async {
      if (request.url.path == '/me') {
        return http.Response(json.encode({'detail': 'expired'}), 401);
      }
      return http.Response(json.encode({'detail': 'conflict'}), 409);
    });
    final api = HttpStaffmissiveApi(
      config: AppConfig(
        baseUrl: Uri.parse('https://staffmissive.example.invalid'),
        releaseMode: true,
        allowCleartextDebug: false,
        demoIdentityAllowed: false,
        spkiPins: const <String>[],
        idleTimeout: const Duration(minutes: 5),
        warnEphemeralDevKeys: false,
      ),
      logger: RedactingLogger(),
      accessToken: 'synthetic-token',
      client: client,
    );
    expect(api.me(), throwsA(predicate((e) => e.toString().contains('ApiException'))));
  });
}

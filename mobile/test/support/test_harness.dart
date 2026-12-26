// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:staffmissive/api/synthetic_staffmissive_api.dart';
import 'package:staffmissive/core/config.dart';
import 'package:staffmissive/core/redacting_logger.dart';
import 'package:staffmissive/security/secret_store.dart';
import 'package:staffmissive/security/session_lock.dart';
import 'package:staffmissive/state/care_team_controller.dart';
import 'package:staffmissive/storage/encrypted_store.dart';

class TestHarness {
  TestHarness._(this.controller, this.api, this.lock);

  final CareTeamController controller;
  final SyntheticStaffmissiveApi api;
  final SessionLock lock;

  static Future<TestHarness> create({
    bool aiEnabled = false,
    bool unlocked = true,
    String role = 'provider',
  }) async {
    final secrets = MemorySecretStore();
    final store = EncryptedLocalStore.memory(secrets: secrets);
    final api = SyntheticStaffmissiveApi(role: role, aiEnabled: aiEnabled);
    final lock = SessionLock(
      secrets: secrets,
      idleTimeout: const Duration(minutes: 5),
      biometricAuthenticate: () async => true,
    );
    if (unlocked) {
      await lock.setPin('1357');
      lock.unlock();
    }
    final controller = CareTeamController(
      config: AppConfig(
        baseUrl: Uri.parse('https://staffmissive.example.invalid'),
        releaseMode: false,
        allowCleartextDebug: true,
        demoIdentityAllowed: true,
        spkiPins: <String>[],
        idleTimeout: const Duration(minutes: 5),
        warnEphemeralDevKeys: true,
      ),
      api: api,
      secrets: secrets,
      store: store,
      lock: lock,
      logger: RedactingLogger(),
    );
    await controller.bootstrap();
    return TestHarness._(controller, api, lock);
  }

  Future<void> dispose() async {}
}

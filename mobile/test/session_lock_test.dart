// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:flutter_test/flutter_test.dart';
import 'package:staffmissive/security/secret_store.dart';
import 'package:staffmissive/security/session_lock.dart';

void main() {
  test('PIN unlock, idle timeout, and background lock', () async {
    var now = DateTime.utc(2026, 1, 1, 12);
    final lock = SessionLock(
      secrets: MemorySecretStore(),
      idleTimeout: const Duration(minutes: 5),
      clock: () => now,
      biometricAuthenticate: () async => true,
    );
    await lock.setPin('2468');
    expect(await lock.unlockWithPin('0000'), isFalse);
    expect(await lock.unlockWithPin('2468'), isTrue);
    expect(lock.locked, isFalse);

    now = now.add(const Duration(minutes: 6));
    expect(lock.evaluateIdle(), isTrue);
    expect(lock.locked, isTrue);
    expect(lock.lastReason, LockReason.idle);

    expect(await lock.unlockWithBiometrics(), isTrue);
    lock.onBackgrounded();
    expect(lock.locked, isTrue);
    expect(lock.lastReason, LockReason.background);
  });
}

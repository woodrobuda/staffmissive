// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:staffmissive/security/secret_store.dart';
import 'package:staffmissive/storage/encrypted_store.dart';

void main() {
  test('persists ciphertext and round-trips cache', () async {
    final dir = await Directory.systemTemp.createTemp('staffmissive-store');
    final file = File('${dir.path}/cache.enc');
    final secrets = MemorySecretStore();
    final store = EncryptedLocalStore(secrets: secrets, file: file);
    await store.load();
    final snap = store.snapshot();
    snap['threads'] = <Map<String, dynamic>>[
      <String, dynamic>{'id': 1},
    ];
    await store.replace(snap);

    final raw = await file.readAsString();
    expect(raw.contains('ciphertext'), isTrue);
    expect(raw.contains('"id":1'), isFalse);

    final reopened = EncryptedLocalStore(secrets: secrets, file: file);
    await reopened.load();
    expect((reopened.snapshot()['threads'] as List).first['id'], 1);
    await dir.delete(recursive: true);
  });
}

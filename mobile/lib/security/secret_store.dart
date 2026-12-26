// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// Hardware-backed secret storage. Tokens and local DB keys never go to disk in plaintext.
abstract class SecretStore {
  Future<void> write(String key, String value);
  Future<String?> read(String key);
  Future<void> delete(String key);
  Future<void> deleteAll();
}

class MemorySecretStore implements SecretStore {
  final Map<String, String> _data = <String, String>{};

  @override
  Future<void> write(String key, String value) async => _data[key] = value;

  @override
  Future<String?> read(String key) async => _data[key];

  @override
  Future<void> delete(String key) async => _data.remove(key);

  @override
  Future<void> deleteAll() async => _data.clear();
}

class KeychainSecretStore implements SecretStore {
  KeychainSecretStore({FlutterSecureStorage? storage})
      : _storage = storage ??
            const FlutterSecureStorage(
              iOptions: IOSOptions(
                accessibility: KeychainAccessibility.first_unlock_this_device,
                synchronizable: false,
              ),
              aOptions: AndroidOptions(
                resetOnError: true,
                migrateOnAlgorithmChange: true,
                migrateWithBackup: false,
                keyCipherAlgorithm: KeyCipherAlgorithm.RSA_ECB_OAEPwithSHA_256andMGF1Padding,
                storageCipherAlgorithm: StorageCipherAlgorithm.AES_GCM_NoPadding,
              ),
            );

  final FlutterSecureStorage _storage;

  @override
  Future<void> write(String key, String value) => _storage.write(key: key, value: value);

  @override
  Future<String?> read(String key) => _storage.read(key: key);

  @override
  Future<void> delete(String key) => _storage.delete(key: key);

  @override
  Future<void> deleteAll() => _storage.deleteAll();
}

class SecretKeys {
  static const accessToken = 'staffmissive.access_token';
  static const demoUser = 'staffmissive.demo_user';
  static const dbKey = 'staffmissive.local_db_key';
  static const pinSalt = 'staffmissive.pin_salt';
  static const pinHash = 'staffmissive.pin_hash';
}

// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

import 'package:encrypt/encrypt.dart' as enc;

import '../security/secret_store.dart';

/// AES-256-GCM encrypted local store for offline cache and outbox.
/// The data key lives only in Keychain/Keystore (or an in-memory test double).
class EncryptedLocalStore {
  EncryptedLocalStore({
    required this.secrets,
    required this.file,
  }) : memoryOnly = false;

  EncryptedLocalStore.memory({required this.secrets})
      : file = null,
        memoryOnly = true;

  final SecretStore secrets;
  final File? file;
  final bool memoryOnly;
  String? _memoryBlob;

  Map<String, dynamic> _cache = <String, dynamic>{};
  bool _loaded = false;

  Future<void> load() async {
    final key = await _ensureKey();
    final hasMemory = memoryOnly && _memoryBlob != null;
    final hasFile = !memoryOnly && file != null && file!.existsSync();
    if (!hasMemory && !hasFile) {
      _cache = <String, dynamic>{
        'threads': <dynamic>[],
        'messages': <String, dynamic>{},
        'alerts': <dynamic>[],
        'assignments': <dynamic>[],
        'outbox': <dynamic>[],
        'handoffs': <dynamic>[],
        'escalations': <dynamic>[],
        'read_markers': <String, dynamic>{},
      };
      _loaded = true;
      await persist();
      return;
    }
    final raw = hasMemory ? _memoryBlob! : await file!.readAsString();
    final packed = json.decode(raw) as Map<String, dynamic>;
    final iv = enc.IV.fromBase64(packed['iv'] as String);
    final cipher = enc.Encrypted.fromBase64(packed['ciphertext'] as String);
    final encrypter = enc.Encrypter(enc.AES(key, mode: enc.AESMode.gcm));
    final plain = encrypter.decrypt(cipher, iv: iv);
    _cache = json.decode(plain) as Map<String, dynamic>;
    _loaded = true;
  }

  Map<String, dynamic> snapshot() {
    _ensureLoaded();
    return json.decode(json.encode(_cache)) as Map<String, dynamic>;
  }

  Future<void> replace(Map<String, dynamic> next) async {
    _cache = json.decode(json.encode(next)) as Map<String, dynamic>;
    await persist();
  }

  Future<void> persist() async {
    _ensureLoaded();
    final key = await _ensureKey();
    final iv = enc.IV.fromSecureRandom(12);
    final encrypter = enc.Encrypter(enc.AES(key, mode: enc.AESMode.gcm));
    final encrypted = encrypter.encrypt(json.encode(_cache), iv: iv);
    final blob = json.encode(<String, String>{
      'v': '1',
      'alg': 'AES-256-GCM',
      'iv': iv.base64,
      'ciphertext': encrypted.base64,
    });
    if (memoryOnly || file == null) {
      _memoryBlob = blob;
      return;
    }
    await file!.parent.create(recursive: true);
    await file!.writeAsString(blob, flush: true);
  }

  Future<void> wipe() async {
    _cache = <String, dynamic>{};
    _loaded = true;
    _memoryBlob = null;
    if (file != null && file!.existsSync()) {
      await file!.delete();
    }
    await secrets.delete(SecretKeys.dbKey);
  }

  Future<enc.Key> _ensureKey() async {
    var stored = await secrets.read(SecretKeys.dbKey);
    if (stored == null) {
      final rng = Random.secure();
      final bytes = Uint8List.fromList(List<int>.generate(32, (_) => rng.nextInt(256)));
      stored = base64.encode(bytes);
      await secrets.write(SecretKeys.dbKey, stored);
    }
    return enc.Key(Uint8List.fromList(base64.decode(stored)));
  }

  void _ensureLoaded() {
    if (!_loaded) {
      throw StateError('EncryptedLocalStore.load() must be called first');
    }
  }
}

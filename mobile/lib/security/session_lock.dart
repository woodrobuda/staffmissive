// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'dart:convert';
import 'dart:math';

import 'package:crypto/crypto.dart';

import '../core/input_validation.dart';
import 'secret_store.dart';

enum LockReason { startup, idle, background, manual }

/// Biometric / PIN app lock with configurable idle timeout. Locks on background.
class SessionLock {
  SessionLock({
    required this.secrets,
    required this.idleTimeout,
    DateTime Function()? clock,
    this._biometricAuthenticate,
  }) : _clock = clock ?? DateTime.now;

  final SecretStore secrets;
  Duration idleTimeout;
  final DateTime Function() _clock;
  final Future<bool> Function()? _biometricAuthenticate;

  bool locked = true;
  LockReason? lastReason = LockReason.startup;
  DateTime _lastActivity = DateTime.fromMillisecondsSinceEpoch(0, isUtc: true);
  int failedPinAttempts = 0;

  Future<bool> get pinConfigured async => (await secrets.read(SecretKeys.pinHash)) != null;

  Future<void> setPin(String pin) async {
    final error = InputValidation.pin(pin);
    if (error != null) {
      throw ArgumentError(error);
    }
    final salt = _randomSalt();
    await secrets.write(SecretKeys.pinSalt, salt);
    await secrets.write(SecretKeys.pinHash, hashPin(pin, salt));
  }

  Future<bool> unlockWithPin(String pin) async {
    if (failedPinAttempts >= 8) {
      return false;
    }
    final salt = await secrets.read(SecretKeys.pinSalt);
    final expected = await secrets.read(SecretKeys.pinHash);
    if (salt == null || expected == null) {
      return false;
    }
    final ok = hashPin(pin, salt) == expected;
    if (ok) {
      failedPinAttempts = 0;
      unlock();
      return true;
    }
    failedPinAttempts += 1;
    return false;
  }

  Future<bool> unlockWithBiometrics() async {
    final auth = _biometricAuthenticate;
    if (auth == null) {
      return false;
    }
    final ok = await auth();
    if (ok) {
      unlock();
    }
    return ok;
  }

  void unlock() {
    locked = false;
    lastReason = null;
    touch();
  }

  void lock(LockReason reason) {
    locked = true;
    lastReason = reason;
  }

  void touch() {
    _lastActivity = _clock();
  }

  void onBackgrounded() => lock(LockReason.background);

  bool evaluateIdle() {
    if (locked) {
      return true;
    }
    if (_clock().difference(_lastActivity) >= idleTimeout) {
      lock(LockReason.idle);
      return true;
    }
    return false;
  }

  static String hashPin(String pin, String salt) {
    List<int> bytes = utf8.encode('$salt:$pin:staffmissive');
    for (var i = 0; i < 8000; i++) {
      bytes = sha256.convert(bytes).bytes;
    }
    return base64.encode(bytes);
  }

  static String _randomSalt() {
    final rng = Random.secure();
    final bytes = List<int>.generate(16, (_) => rng.nextInt(256));
    return base64.encode(bytes);
  }
}

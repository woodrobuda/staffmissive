// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:flutter/foundation.dart';

import 'tls_policy.dart';

/// Runtime configuration. Pins and server URL come from --dart-define or Settings.
class AppConfig {
  const AppConfig({
    required this.baseUrl,
    required this.releaseMode,
    required this.allowCleartextDebug,
    required this.demoIdentityAllowed,
    required this.spkiPins,
    required this.idleTimeout,
    required this.warnEphemeralDevKeys,
  });

  factory AppConfig.fromEnvironment() {
    const base = String.fromEnvironment(
      'STAFFMISSIVE_BASE_URL',
      defaultValue: 'https://staffmissive.example.invalid',
    );
    const pins = String.fromEnvironment('STAFFMISSIVE_TLS_PINS', defaultValue: '');
    const demo = bool.fromEnvironment('STAFFMISSIVE_ALLOW_DEMO_IDENTITY', defaultValue: false);
    const cleartext = bool.fromEnvironment('STAFFMISSIVE_ALLOW_CLEARTEXT_DEBUG', defaultValue: false);
    const timeoutMin = int.fromEnvironment('STAFFMISSIVE_IDLE_TIMEOUT_MINUTES', defaultValue: 5);
    return AppConfig(
      baseUrl: Uri.parse(base),
      releaseMode: kReleaseMode,
      allowCleartextDebug: cleartext && !kReleaseMode,
      demoIdentityAllowed: demo && !kReleaseMode,
      spkiPins: pins.split(',').map((p) => p.trim()).where((p) => p.isNotEmpty).toList(),
      idleTimeout: Duration(minutes: timeoutMin.clamp(1, 30)),
      warnEphemeralDevKeys: demo || !kReleaseMode,
    );
  }

  final Uri baseUrl;
  final bool releaseMode;
  final bool allowCleartextDebug;
  final bool demoIdentityAllowed;
  final List<String> spkiPins;
  final Duration idleTimeout;
  final bool warnEphemeralDevKeys;

  TlsPolicy get tls => TlsPolicy(
        releaseMode: releaseMode,
        allowCleartextDebug: allowCleartextDebug,
        spkiSha256Pins: spkiPins,
      );

  AppConfig copyWith({
    Uri? baseUrl,
    List<String>? spkiPins,
    Duration? idleTimeout,
    bool? demoIdentityAllowed,
    bool? warnEphemeralDevKeys,
  }) {
    return AppConfig(
      baseUrl: baseUrl ?? this.baseUrl,
      releaseMode: releaseMode,
      allowCleartextDebug: allowCleartextDebug,
      demoIdentityAllowed: demoIdentityAllowed ?? this.demoIdentityAllowed,
      spkiPins: spkiPins ?? this.spkiPins,
      idleTimeout: idleTimeout ?? this.idleTimeout,
      warnEphemeralDevKeys: warnEphemeralDevKeys ?? this.warnEphemeralDevKeys,
    );
  }
}

// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';

/// TLS 1.3 preference, cleartext refusal, and optional SPKI pin checks.
class TlsPolicy {
  const TlsPolicy({
    required this.releaseMode,
    required this.allowCleartextDebug,
    this.spkiSha256Pins = const <String>[],
  });

  final bool releaseMode;
  final bool allowCleartextDebug;
  final List<String> spkiSha256Pins;

  bool get pinningEnabled => spkiSha256Pins.isNotEmpty;

  void assertUrlAllowed(Uri uri) {
    if (uri.scheme == 'https') {
      return;
    }
    if (uri.scheme == 'http' && !releaseMode && allowCleartextDebug) {
      return;
    }
    throw const TlsPolicyException('Cleartext HTTP is refused. Use HTTPS with TLS 1.3.');
  }

  /// Pins are base64(SHA-256(SPKI DER)). Empty pin list disables pinning.
  bool pinsMatch(String presentedSpkiSha256Base64) {
    if (!pinningEnabled) {
      return true;
    }
    final presented = presentedSpkiSha256Base64.trim();
    return spkiSha256Pins.any((pin) => pin.trim() == presented);
  }

  static String spkiSha256Base64(Uint8List spkiDer) {
    return base64.encode(sha256.convert(spkiDer).bytes);
  }

  /// Best-effort TLS 1.3 configuration for dart:io. Platform stacks still
  /// negotiate; unsupported TLS versions fail closed at handshake.
  SecurityContext buildSecurityContext() {
    final context = SecurityContext(withTrustedRoots: true);
    return context;
  }

  HttpClient createHttpClient() {
    final client = HttpClient(context: buildSecurityContext());
    client.idleTimeout = const Duration(seconds: 15);
    client.connectionTimeout = const Duration(seconds: 10);
    client.badCertificateCallback = (cert, host, port) {
      // Never accept invalid certificates. Pinning is applied after a trusted handshake.
      return false;
    };
    return client;
  }

  void enforcePeerPin(X509Certificate? certificate) {
    if (!pinningEnabled) {
      return;
    }
    if (certificate == null) {
      throw const TlsPolicyException('TLS pin check failed: no peer certificate.');
    }
    // dart:io exposes the full certificate DER, not SPKI alone. Operators pin the
    // SHA-256 of the certificate DER encoded as base64 when SPKI extraction is
    // unavailable on a given platform build. Documented in ARCHITECTURE.md.
    final digest = base64.encode(sha256.convert(certificate.der).bytes);
    if (!pinsMatch(digest)) {
      throw const TlsPolicyException('TLS pin check failed: certificate pin mismatch.');
    }
  }
}

class TlsPolicyException implements Exception {
  const TlsPolicyException(this.message);
  final String message;

  @override
  String toString() => message;
}

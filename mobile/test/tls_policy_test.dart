// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:staffmissive/core/tls_policy.dart';

void main() {
  test('release mode refuses cleartext HTTP', () {
    const policy = TlsPolicy(releaseMode: true, allowCleartextDebug: true);
    expect(() => policy.assertUrlAllowed(Uri.parse('http://example.test')), throwsA(isA<TlsPolicyException>()));
    policy.assertUrlAllowed(Uri.parse('https://example.test'));
  });

  test('debug may allow cleartext only when configured', () {
    const denied = TlsPolicy(releaseMode: false, allowCleartextDebug: false);
    expect(() => denied.assertUrlAllowed(Uri.parse('http://127.0.0.1')), throwsA(isA<TlsPolicyException>()));
    const allowed = TlsPolicy(releaseMode: false, allowCleartextDebug: true);
    allowed.assertUrlAllowed(Uri.parse('http://127.0.0.1:8000'));
  });

  test('pin matching is exact and optional', () {
    const open = TlsPolicy(releaseMode: true, allowCleartextDebug: false);
    expect(open.pinsMatch('anything'), isTrue);
    const pinned = TlsPolicy(
      releaseMode: true,
      allowCleartextDebug: false,
      spkiSha256Pins: <String>['abc123'],
    );
    expect(pinned.pinsMatch('abc123'), isTrue);
    expect(pinned.pinsMatch('nope'), isFalse);
    final digest = TlsPolicy.spkiSha256Base64(Uint8List.fromList(<int>[1, 2, 3]));
    expect(digest, isNotEmpty);
  });
}

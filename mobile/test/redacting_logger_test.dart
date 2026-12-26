// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:flutter_test/flutter_test.dart';
import 'package:staffmissive/core/redacting_logger.dart';

void main() {
  test('logger keeps allowlisted metadata and redacts secrets', () {
    final log = RedactingLogger();
    log.event('http', {
      'method': 'POST',
      'route': '/messages/threads/1/messages',
      'status': 200,
      'body': 'synthetic secret body',
      'token': 'abc',
    });
    expect(log.lines, hasLength(1));
    expect(log.lines.single, contains('method=POST'));
    expect(log.lines.single, isNot(contains('synthetic secret body')));
    expect(log.lines.single, isNot(contains('token=')));
    expect(log.redact('Authorization Bearer abc.def'), '[redacted]');
    expect(log.redact('patient_id=patient-1'), '[redacted]');
  });
}

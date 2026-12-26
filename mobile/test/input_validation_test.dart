// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:flutter_test/flutter_test.dart';
import 'package:staffmissive/core/input_validation.dart';

void main() {
  test('sanitizes control and bidi characters', () {
    expect(InputValidation.cleanText('  hello\u202Eworld\n'), 'helloworld');
  });

  test('validates ids, tokens, messages, pins, and URLs', () {
    expect(InputValidation.personId('provider-1'), isNull);
    expect(InputValidation.personId('bad id'), isNotNull);
    expect(InputValidation.accessToken('abc.def'), isNull);
    expect(InputValidation.accessToken(''), isNotNull);
    expect(InputValidation.messageBody('ok'), isNull);
    expect(InputValidation.messageBody(''), isNotNull);
    expect(InputValidation.pin('1234'), isNull);
    expect(InputValidation.pin('12'), isNotNull);
    expect(InputValidation.httpsBaseUrl('https://example.test', allowCleartext: false), isNull);
    expect(InputValidation.httpsBaseUrl('http://example.test', allowCleartext: false), isNotNull);
    expect(InputValidation.httpsBaseUrl('http://127.0.0.1:8000', allowCleartext: true), isNull);
    expect(InputValidation.idempotencyKey('m-12345678'), isNull);
    expect(InputValidation.idempotencyKey('short'), isNotNull);
  });
}

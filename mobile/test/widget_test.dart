// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:flutter_test/flutter_test.dart';
import 'package:staffmissive/core/constants.dart';

void main() {
  test('product copy uses staffmissive and non-clinical notices', () {
    expect(AppCopy.productName, 'staffmissive');
    expect(AppCopy.syntheticBanner.toLowerCase(), contains('synthetic'));
    expect(AppCopy.copyright, contains('Roy Woods'));
  });
}

// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

/// Client-side validation aligned with staffmissive schemas (ids, idempotency keys, text limits).
class InputValidation {
  static final idPattern = RegExp(r'^[A-Za-z0-9._:-]+$');
  static final idempotencyPattern = RegExp(r'^[A-Za-z0-9._:-]+$');
  static final slugPattern = RegExp(r'^[a-z0-9]+(?:-[a-z0-9]+)*$');
  static final _control = RegExp(
    r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]',
  );

  static String cleanText(String value) {
    final normalized = value.replaceAll('\r\n', '\n');
    return normalized.replaceAll(_control, '').trim();
  }

  static String? personId(String? value) {
    final v = value?.trim() ?? '';
    if (v.isEmpty || v.length > 80 || !idPattern.hasMatch(v)) {
      return 'Enter a valid synthetic person id.';
    }
    return null;
  }

  static String? accessToken(String? value) {
    final v = value?.trim() ?? '';
    if (v.isEmpty) {
      return 'Paste an access token from your identity provider.';
    }
    if (v.length > 8192) {
      return 'Token is too long.';
    }
    if (v.contains(RegExp(r'\s'))) {
      return 'Token must not contain whitespace.';
    }
    return null;
  }

  static String? idempotencyKey(String? value) {
    final v = value ?? '';
    if (v.length < 8 || v.length > 120 || !idempotencyPattern.hasMatch(v)) {
      return 'Idempotency key must be 8–120 characters of [A-Za-z0-9._:-].';
    }
    return null;
  }

  static String? subject(String? value) {
    final v = cleanText(value ?? '');
    if (v.isEmpty || v.length > 200) {
      return 'Subject must be 1–200 characters after sanitizing.';
    }
    return null;
  }

  static String? messageBody(String? value) {
    final v = cleanText(value ?? '');
    if (v.isEmpty || v.length > 4000) {
      return 'Message must be 1–4000 characters after sanitizing.';
    }
    return null;
  }

  static String? pin(String? value) {
    final v = value ?? '';
    if (!RegExp(r'^\d{4,8}$').hasMatch(v)) {
      return 'PIN must be 4–8 digits.';
    }
    return null;
  }

  static String? httpsBaseUrl(String? value, {required bool allowCleartext}) {
    final raw = value?.trim() ?? '';
    final uri = Uri.tryParse(raw);
    if (uri == null || !uri.hasScheme || uri.host.isEmpty) {
      return 'Enter a valid server URL.';
    }
    if (uri.scheme == 'https') {
      return null;
    }
    if (uri.scheme == 'http' && allowCleartext) {
      return null;
    }
    return 'Release builds require HTTPS. Cleartext HTTP is refused.';
  }

  static String? slug(String? value) {
    final v = value?.trim() ?? '';
    if (v.isEmpty || v.length > 120 || !slugPattern.hasMatch(v)) {
      return 'Enter a valid content slug.';
    }
    return null;
  }

  static String? escalationReason(String? value) {
    final v = cleanText(value ?? '');
    if (v.length < 12 || v.length > 500) {
      return 'Escalation reason must be 12–500 characters.';
    }
    return null;
  }
}

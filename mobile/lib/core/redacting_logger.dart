// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

/// Allowlisted structured logger. Never emits tokens, keys, identifiers, or bodies.
class RedactingLogger {
  RedactingLogger({void Function(String line)? sink}) : _sink = sink ?? _noop;

  final void Function(String line) _sink;
  final List<String> lines = <String>[];

  static const allowedKeys = <String>{
    'event',
    'method',
    'route',
    'status',
    'duration_ms',
    'sync_state',
    'outbox_kind',
    'error_class',
    'retry_count',
  };

  static final _secretLike = RegExp(
    r'(bearer\s+[a-z0-9._\-+=/]+)|(authorization)|(token)|(password)|(pin)|(secret)|'
    r'(encryption[_-]?key)|(api[_-]?key)|(ssn)|(patient[_-]?id)|(sender[_-]?id)|'
    r'(thread[_-]?id)|(alert[_-]?id)|(body)|(subject)',
    caseSensitive: false,
  );

  static void _noop(String _) {}

  void event(String name, [Map<String, Object?> fields = const {}]) {
    final safe = <String, String>{'event': _sanitize(name)};
    for (final entry in fields.entries) {
      if (!allowedKeys.contains(entry.key)) {
        continue;
      }
      safe[entry.key] = _sanitize('${entry.value}');
    }
    final line = safe.entries.map((e) => '${e.key}=${e.value}').join(' ');
    lines.add(line);
    _sink(line);
  }

  String redact(String input) => _sanitize(input);

  String _sanitize(String value) {
    var out = value.replaceAll(RegExp(r'[\r\n\t]'), ' ');
    if (_secretLike.hasMatch(out)) {
      return '[redacted]';
    }
    if (out.length > 80) {
      out = '${out.substring(0, 80)}…';
    }
    return out;
  }
}

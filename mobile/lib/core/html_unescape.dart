// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

/// staffmissive HTML-escapes text fields on output. Display as plain text after unescape.
String unescapeHtml(String input) {
  return input
      .replaceAll('&lt;', '<')
      .replaceAll('&gt;', '>')
      .replaceAll('&quot;', '"')
      .replaceAll('&#x27;', "'")
      .replaceAll('&#39;', "'")
      .replaceAll('&amp;', '&');
}

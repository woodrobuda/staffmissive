// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

/// Product-wide copy. staffmissive is research / non-clinical / synthetic-data only.
class AppCopy {
  static const productName = 'staffmissive';
  static const copyright = 'Copyright 2026 Roy Woods';
  static const license = 'Apache-2.0';

  static const syntheticBanner =
      'SYNTHETIC DATA ONLY. staffmissive is not a medical device, is not validated '
      'for clinical use, and must never hold real patient data (PHI).';

  static const nonClinical =
      'Research, educational, and non-clinical evaluation only. Use synthetic data only.';

  static const emergency =
      'staffmissive is not for emergencies. Call 911, or call or text 988 in a mental health crisis. '
      'Messages are not monitored for emergencies.';

  static const ephemeralKeyWarning =
      'This session is using a development or demo backend. staffmissive development servers may '
      'generate an EPHEMERAL encryption key that is never stored in git and is lost on restart. '
      'Do not enter real patient data. Production deployments must set STAFFMISSIVE_ENCRYPTION_KEYS '
      'from a secret manager.';

  static const aiAdvisory =
      'AI-generated summary — for care team only; verify against the thread. Advisory and read-only. '
      'Nothing is sent or changed until you approve a separate action.';

  static const aiDraftLabel = 'AI-drafted — review before sending';
}

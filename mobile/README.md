# staffmissive mobile

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

Care-team iOS and Android client for the staffmissive API.

> **SYNTHETIC DATA ONLY.** Not a medical device. Not for clinical use. Never enter real PHI.

See [ARCHITECTURE.md](ARCHITECTURE.md), [THREAT_MODEL.md](THREAT_MODEL.md), [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md), and the illustrated [docs/MOBILE_USER_MANUAL.md](docs/MOBILE_USER_MANUAL.md) ([DOCX](docs/MOBILE_USER_MANUAL.docx)).

```bash
flutter pub get
flutter analyze --fatal-infos
flutter test
flutter run --dart-define=STAFFMISSIVE_BASE_URL=https://api.example.invalid
```

Use **Open synthetic demo** on the sign-in screen for a local fixture with no server.

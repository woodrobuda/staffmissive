# staffmissive mobile deployment guide

Copyright 2026 Roy Woods. Licensed under the Apache License, Version 2.0.

> Synthetic data only. Do not ship real PHI. Do not commit signing keys, keystores, certificates, or `STAFFMISSIVE_ENCRYPTION_KEYS`.

## Prerequisites

- Flutter 3.50.x (Dart 3.14+)
- Android SDK 35/36, JDK 17+
- Xcode 16+ on macOS for iOS

```bash
cd mobile
flutter pub get
flutter analyze --fatal-infos
flutter test
```

Runtime defines (never commit secrets):

```bash
flutter run \
  --dart-define=STAFFMISSIVE_BASE_URL=https://api.example.invalid \
  --dart-define=STAFFMISSIVE_TLS_PINS= \
  --dart-define=STAFFMISSIVE_IDLE_TIMEOUT_MINUTES=5
```

Demo identity (`STAFFMISSIVE_ALLOW_DEMO_IDENTITY`) is ignored in release builds.

## Android

### Debug

```bash
flutter build apk --debug
```

Debug cleartext is limited to localhost / `10.0.2.2`.

### Release APK / AAB

```bash
flutter build apk --release
flutter build appbundle --release
```

Release uses R8/ProGuard (`android/app/proguard-rules.pro`), `FLAG_SECURE`, `android:allowBackup="false"`, and `res/xml/data_extraction_rules.xml`.

### Play App Signing

1. Create an upload keystore **outside git**.
2. Put `key.properties` and `*.jks` in the already git-ignored Android paths.
3. Enroll the app in Play App Signing.
4. Never commit the keystore, passwords, or Play service-account JSON.

CI release-check builds sign with the debug keystore only so no production secret is required.

### Network

`android/app/src/main/res/xml/network_security_config.xml` sets `cleartextTrafficPermitted="false"`.

## iOS

1. Open `ios/Runner.xcworkspace` in Xcode.
2. Set the team and bundle id `org.roywoods.staffmissive`.
3. Use a development or distribution provisioning profile stored outside git.
4. Archive → Distribute to TestFlight / App Store Connect.

ATS is enabled (`NSAllowsArbitraryLoads=false`). `NSFaceIDUsageDescription` is set. `PrivacyInfo.xcprivacy` declares no tracking. Local documents/application support are excluded from backup. A native privacy cover is shown when the app resigns active.

CI iOS check (macOS):

```bash
flutter build ios --release --no-codesign
```

## Server alignment

Point the app at a staffmissive API that has:

- `STAFFMISSIVE_ENCRYPTION_KEYS` and `STAFFMISSIVE_FINGERPRINT_KEY` from a secret manager (production refuses to start without keys)
- OIDC issuer/audience/JWKS
- TLS terminated at the edge

If a development server logs `Using an EPHEMERAL encryption key`, treat all data as disposable and keep the mobile warning banner in mind.

## What not to do

- Do not embed Fernet keys, OIDC client secrets, or PIN values in the binary.
- Do not enable cloud backup of the local cache.
- Do not use this build for clinical care.

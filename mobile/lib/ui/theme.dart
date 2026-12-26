// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:material_ui/material_ui.dart';

/// Calm, high-contrast clinical palette. Body text on background meets WCAG AAA.
class StaffmissiveTheme {
  static const background = Color(0xFFF4F7F6);
  static const surface = Color(0xFFFFFFFF);
  static const ink = Color(0xFF102A33);
  static const muted = Color(0xFF3D5560);
  static const primary = Color(0xFF0B4F6C);
  static const primaryOn = Color(0xFFFFFFFF);
  static const urgent = Color(0xFF9B2226);
  static const high = Color(0xFF8B1E3F);
  static const ok = Color(0xFF1B4332);
  static const banner = Color(0xFFFFF3CD);
  static const bannerInk = Color(0xFF3D2E00);

  static ThemeData light() {
    final scheme = ColorScheme.fromSeed(
      seedColor: primary,
      brightness: Brightness.light,
      primary: primary,
      onPrimary: primaryOn,
      surface: surface,
      onSurface: ink,
      error: urgent,
    );
    return ThemeData(
      useMaterial3: true,
      fontFamily: 'Roboto',
      colorScheme: scheme,
      scaffoldBackgroundColor: background,
      visualDensity: VisualDensity.standard,
      materialTapTargetSize: MaterialTapTargetSize.padded,
      appBarTheme: const AppBarTheme(
        backgroundColor: primary,
        foregroundColor: primaryOn,
        elevation: 0,
      ),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          minimumSize: const Size(48, 48),
          textStyle: const TextStyle(fontFamily: 'Roboto', fontWeight: FontWeight.w700),
        ),
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(minimumSize: const Size(48, 48)),
      ),
      inputDecorationTheme: const InputDecorationTheme(
        border: OutlineInputBorder(),
        filled: true,
        fillColor: surface,
      ),
    );
  }
}

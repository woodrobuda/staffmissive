// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:material_ui/material_ui.dart';

import '../core/constants.dart';
import '../sync/outbox.dart';
import 'theme.dart';

class DisclaimerBanner extends StatelessWidget {
  const DisclaimerBanner({super.key, this.extra});
  final String? extra;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      liveRegion: true,
      label: AppCopy.syntheticBanner,
      child: Container(
        width: double.infinity,
        color: StaffmissiveTheme.banner,
        padding: const EdgeInsets.all(12),
        child: Text(
          extra == null ? AppCopy.syntheticBanner : '${AppCopy.syntheticBanner}\n$extra',
          style: const TextStyle(color: StaffmissiveTheme.bannerInk, height: 1.3),
        ),
      ),
    );
  }
}

class SyncBadge extends StatelessWidget {
  const SyncBadge({super.key, required this.state});
  final String state;

  @override
  Widget build(BuildContext context) {
    final color = switch (state) {
      'synced' => StaffmissiveTheme.ok,
      'conflict' => StaffmissiveTheme.urgent,
      'failed' => StaffmissiveTheme.high,
      'syncing' => StaffmissiveTheme.primary,
      _ => StaffmissiveTheme.muted,
    };
    return Semantics(
      label: 'Sync state $state',
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
        decoration: BoxDecoration(
          border: Border.all(color: color),
          borderRadius: BorderRadius.circular(4),
        ),
        child: Text(state, style: TextStyle(color: color, fontWeight: FontWeight.w600)),
      ),
    );
  }
}

class PriorityChip extends StatelessWidget {
  const PriorityChip({super.key, required this.priority});
  final String priority;

  @override
  Widget build(BuildContext context) {
    final color = switch (priority) {
      'urgent' => StaffmissiveTheme.urgent,
      'high' => StaffmissiveTheme.high,
      _ => StaffmissiveTheme.primary,
    };
    return Semantics(
      label: 'Priority $priority',
      child: Text(
        priority.toUpperCase(),
        style: TextStyle(color: color, fontWeight: FontWeight.w700),
      ),
    );
  }
}

class ErrorText extends StatelessWidget {
  const ErrorText(this.message, {super.key});
  final String? message;

  @override
  Widget build(BuildContext context) {
    if (message == null || message!.isEmpty) {
      return const SizedBox.shrink();
    }
    return Padding(
      padding: const EdgeInsets.only(top: 8),
      child: Text(message!, style: const TextStyle(color: StaffmissiveTheme.urgent)),
    );
  }
}

String syncLabel(SyncState state) => state.name;

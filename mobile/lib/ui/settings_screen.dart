// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:material_ui/material_ui.dart';

import '../core/constants.dart';
import '../state/care_team_controller.dart';
import 'sync_inspector_screen.dart';
import 'widgets.dart';

class SettingsScreen extends StatelessWidget {
  const SettingsScreen({super.key, required this.controller, required this.onLock});
  final CareTeamController controller;
  final VoidCallback onLock;

  @override
  Widget build(BuildContext context) {
    final c = controller;
    return ListView(
      padding: const EdgeInsets.all(12),
      children: [
        const DisclaimerBanner(),
        const SizedBox(height: 12),
        Text('Signed in as ${c.me?.id ?? ''} (${c.me?.role ?? ''})'),
        Text('Server: ${c.config.baseUrl}'),
        Text('Idle timeout: ${c.lock.idleTimeout.inMinutes} minutes'),
        Text('TLS pins configured: ${c.config.spkiPins.length}'),
        const SizedBox(height: 8),
        const Text(AppCopy.nonClinical),
        const SizedBox(height: 12),
        FilledButton(onPressed: onLock, child: const Text('Lock now')),
        const SizedBox(height: 8),
        OutlinedButton(
          onPressed: () {
            Navigator.of(context).push(
              MaterialPageRoute<void>(
                builder: (_) => SyncInspectorScreen(controller: c),
              ),
            );
          },
          child: const Text('Sync queue and conflicts'),
        ),
        const SizedBox(height: 8),
        SwitchListTile(
          title: const Text('Show optional read-only AI helpers'),
          subtitle: Text(
            c.aiStatus.enabled
                ? 'Backend AI is enabled. Helpers stay advisory and off until you turn this on.'
                : 'Backend AI is disabled. AI UI is hidden.',
          ),
          value: c.aiUiEnabled && c.aiStatus.enabled,
          onChanged: c.aiStatus.enabled ? c.setAiUiEnabled : null,
        ),
        const SizedBox(height: 8),
        OutlinedButton(
          onPressed: () => c.flushOutbox(),
          child: const Text('Retry sync'),
        ),
        const SizedBox(height: 8),
        OutlinedButton(
          onPressed: () => c.signOut(),
          child: const Text('Sign out and wipe local cache'),
        ),
      ],
    );
  }
}

// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:material_ui/material_ui.dart';

import '../state/care_team_controller.dart';
import 'widgets.dart';

class HandoffScreen extends StatefulWidget {
  const HandoffScreen({super.key, required this.controller});
  final CareTeamController controller;

  @override
  State<HandoffScreen> createState() => _HandoffScreenState();
}

class _HandoffScreenState extends State<HandoffScreen> {
  final _note = TextEditingController();
  final Map<String, bool> _checks = <String, bool>{
    'Open urgent alerts reviewed': false,
    'Unreviewed survey results noted': false,
    'Active threads listed': false,
    'Follow-up owner named': false,
  };
  bool _confirm = false;

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final c = widget.controller;
    return ListView(
      padding: const EdgeInsets.all(12),
      children: [
        const Text(
          'Shift handoff checklist. This records a local audit trail and, when a thread is available, queues a sensitive handoff note. Clinician departure reassignment remains an admin API action.',
        ),
        const SizedBox(height: 8),
        for (final entry in _checks.entries)
          CheckboxListTile(
            value: entry.value,
            onChanged: (v) => setState(() => _checks[entry.key] = v ?? false),
            title: Text(entry.key),
            controlAffinity: ListTileControlAffinity.leading,
          ),
        TextField(
          controller: _note,
          minLines: 2,
          maxLines: 4,
          decoration: const InputDecoration(labelText: 'Handoff note'),
        ),
        CheckboxListTile(
          value: _confirm,
          onChanged: (v) => setState(() => _confirm = v ?? false),
          title: const Text('I confirm this handoff is complete'),
          controlAffinity: ListTileControlAffinity.leading,
        ),
        FilledButton(
          onPressed: !_confirm || _checks.values.any((v) => !v)
              ? null
              : () async {
                  final threadId = c.threads.isEmpty ? null : c.threads.first.id;
                  await c.queueHandoff(
                    successorNote: _note.text,
                    checklist: _checks.keys.toList(),
                    threadId: threadId,
                  );
                  if (context.mounted) {
                    ScaffoldMessenger.of(context).showSnackBar(
                      const SnackBar(content: Text('Handoff queued.')),
                    );
                  }
                },
          child: const Text('Submit handoff'),
        ),
        const SizedBox(height: 16),
        const Text('Handoff audit trail', style: TextStyle(fontWeight: FontWeight.w700)),
        for (final item in c.handoffs.reversed)
          ListTile(
            title: Text(item['note'] as String? ?? ''),
            subtitle: Text(item['created_at'] as String? ?? ''),
          ),
        ErrorText(c.lastError),
      ],
    );
  }
}

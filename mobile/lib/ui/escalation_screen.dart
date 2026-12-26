// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:material_ui/material_ui.dart';

import '../api/models.dart';
import '../state/care_team_controller.dart';
import 'widgets.dart';

class EscalationScreen extends StatefulWidget {
  const EscalationScreen({super.key, required this.controller, required this.alert});
  final CareTeamController controller;
  final CareAlert alert;

  @override
  State<EscalationScreen> createState() => _EscalationScreenState();
}

class _EscalationScreenState extends State<EscalationScreen> {
  final _reason = TextEditingController();
  bool _confirm = false;

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Escalate')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          const DisclaimerBanner(),
          const SizedBox(height: 12),
          Text('Alert ${widget.alert.kind} · ${widget.alert.priority}'),
          Text('Version ${widget.alert.versionToken}'),
          const SizedBox(height: 12),
          TextField(
            controller: _reason,
            minLines: 3,
            maxLines: 5,
            decoration: const InputDecoration(labelText: 'Escalation reason (12–500 characters)'),
          ),
          CheckboxListTile(
            value: _confirm,
            onChanged: (v) => setState(() => _confirm = v ?? false),
            title: const Text('I confirm this escalation and understand it is queued until synced'),
            controlAffinity: ListTileControlAffinity.leading,
          ),
          FilledButton(
            onPressed: !_confirm
                ? null
                : () async {
                    await widget.controller.queueEscalation(
                      alert: widget.alert,
                      reason: _reason.text,
                    );
                    if (context.mounted) {
                      Navigator.pop(context);
                    }
                  },
            child: const Text('Queue escalation'),
          ),
          const SizedBox(height: 16),
          const Text('Escalation audit trail', style: TextStyle(fontWeight: FontWeight.w700)),
          for (final item in widget.controller.escalations.reversed)
            ListTile(
              title: Text(item['reason'] as String? ?? ''),
              subtitle: Text('alert ${item['alert_id']} · ${item['created_at']}'),
            ),
          ErrorText(widget.controller.lastError),
        ],
      ),
    );
  }
}

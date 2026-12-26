// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:material_ui/material_ui.dart';

import '../api/models.dart';
import '../state/care_team_controller.dart';
import 'escalation_screen.dart';
import 'theme.dart';
import 'widgets.dart';

class InboxScreen extends StatelessWidget {
  const InboxScreen({super.key, required this.controller});
  final CareTeamController controller;

  @override
  Widget build(BuildContext context) {
    final alerts = controller.visibleAlerts;
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(12, 12, 12, 0),
          child: Wrap(
            spacing: 8,
            children: [
              for (final filter in ['open', 'urgent', 'high', 'assigned', 'acknowledged'])
                FilterChip(
                  label: Text(filter),
                  selected: controller.inboxFilter == filter,
                  onSelected: (_) => controller.setInboxFilter(filter),
                ),
            ],
          ),
        ),
        Expanded(
          child: alerts.isEmpty
              ? const Center(child: Text('No alerts in this queue.'))
              : ListView.builder(
                  itemCount: alerts.length,
                  itemBuilder: (context, index) {
                    final alert = alerts[index];
                    return _AlertTile(controller: controller, alert: alert);
                  },
                ),
        ),
      ],
    );
  }
}

class _AlertTile extends StatelessWidget {
  const _AlertTile({required this.controller, required this.alert});
  final CareTeamController controller;
  final CareAlert alert;

  @override
  Widget build(BuildContext context) {
    return Card(
      margin: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                PriorityChip(priority: alert.priority),
                const SizedBox(width: 8),
                Expanded(child: Text(alert.kind, style: const TextStyle(fontWeight: FontWeight.w600))),
              ],
            ),
            const SizedBox(height: 4),
            Text('Patient ${alert.patientId ?? 'n/a'} · ref ${alert.ref}'),
            Text(alert.open ? 'Open' : 'Acknowledged', style: const TextStyle(color: StaffmissiveTheme.muted)),
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              children: [
                if (alert.open)
                  FilledButton(
                    onPressed: () => _confirmAck(context),
                    child: const Text('Acknowledge'),
                  ),
                OutlinedButton(
                  onPressed: () {
                    Navigator.of(context).push(
                      MaterialPageRoute<void>(
                        builder: (_) => EscalationScreen(controller: controller, alert: alert),
                      ),
                    );
                  },
                  child: const Text('Escalate'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _confirmAck(BuildContext context) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Acknowledge alert?'),
        content: const Text(
          'Acknowledgement is audited on the server. If another clinician already changed this alert, you will see a conflict.',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('Confirm')),
        ],
      ),
    );
    if (ok == true) {
      await controller.queueAcknowledge(alert);
    }
  }
}

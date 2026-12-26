// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:material_ui/material_ui.dart';

import '../state/care_team_controller.dart';
import '../sync/outbox.dart';
import 'widgets.dart';

class SyncInspectorScreen extends StatelessWidget {
  const SyncInspectorScreen({super.key, required this.controller});
  final CareTeamController controller;

  @override
  Widget build(BuildContext context) {
    final items = controller.outbox.items;
    return Scaffold(
      appBar: AppBar(title: const Text('Sync queue')),
      body: items.isEmpty
          ? const Center(child: Text('Outbox is empty.'))
          : ListView.builder(
              itemCount: items.length,
              itemBuilder: (context, index) {
                final item = items[index];
                return Card(
                  margin: const EdgeInsets.all(8),
                  child: Padding(
                    padding: const EdgeInsets.all(12),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(item.kind.name, style: const TextStyle(fontWeight: FontWeight.w700)),
                        Text('Request ${item.clientRequestId}'),
                        SyncBadge(state: item.state.name),
                        if (item.lastError != null) Text(item.lastError!),
                        if (item.state == SyncState.conflict)
                          Wrap(
                            spacing: 8,
                            children: [
                              FilledButton(
                                onPressed: () => controller.resolveConflict(item.clientRequestId, retry: true),
                                child: const Text('Retry after review'),
                              ),
                              OutlinedButton(
                                onPressed: () => controller.resolveConflict(item.clientRequestId, retry: false),
                                child: const Text('Keep local, do not send'),
                              ),
                            ],
                          ),
                      ],
                    ),
                  ),
                );
              },
            ),
    );
  }
}

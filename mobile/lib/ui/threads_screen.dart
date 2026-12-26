// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:material_ui/material_ui.dart';

import '../core/constants.dart';
import '../state/care_team_controller.dart';
import 'widgets.dart';

class ThreadsScreen extends StatelessWidget {
  const ThreadsScreen({super.key, required this.controller});
  final CareTeamController controller;

  @override
  Widget build(BuildContext context) {
    if (!controller.me!.can('messages.read') && controller.me!.role != 'patient') {
      return const Center(child: Text('Your role cannot read clinical threads.'));
    }
    final threads = controller.threads;
    if (threads.isEmpty) {
      return const Center(child: Text('No threads.'));
    }
    return ListView.builder(
      itemCount: threads.length,
      itemBuilder: (context, index) {
        final thread = threads[index];
        return ListTile(
          minVerticalPadding: 12,
          title: Text(thread.subject),
          subtitle: Text('Patient ${thread.patientId}'),
          trailing: const Icon(Icons.chevron_right),
          onTap: () {
            Navigator.of(context).push(
              MaterialPageRoute<void>(
                builder: (_) => ThreadDetailScreen(controller: controller, threadId: thread.id),
              ),
            );
          },
        );
      },
    );
  }
}

class ThreadDetailScreen extends StatefulWidget {
  const ThreadDetailScreen({super.key, required this.controller, required this.threadId});
  final CareTeamController controller;
  final int threadId;

  @override
  State<ThreadDetailScreen> createState() => _ThreadDetailScreenState();
}

class _ThreadDetailScreenState extends State<ThreadDetailScreen> {
  final _composer = TextEditingController();
  bool _sensitive = false;
  String? _aiText;

  @override
  void initState() {
    super.initState();
    widget.controller.openThread(widget.threadId);
  }

  @override
  void dispose() {
    _composer.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final c = widget.controller;
    final messages = c.messages[widget.threadId] ?? const [];
    return Scaffold(
      appBar: AppBar(title: const Text('Thread')),
      body: Column(
        children: [
          const DisclaimerBanner(),
          Padding(
            padding: const EdgeInsets.all(8),
            child: Text(AppCopy.emergency, style: Theme.of(context).textTheme.bodySmall),
          ),
          Expanded(
            child: ListView.builder(
              itemCount: messages.length,
              itemBuilder: (context, index) {
                final m = messages[index];
                return ListTile(
                  title: Text(m.body ?? '[redacted]'),
                  subtitle: Text(m.senderId),
                  trailing: m.localSyncState == null ? null : SyncBadge(state: m.localSyncState!),
                );
              },
            ),
          ),
          if (c.aiStatus.enabled && c.aiUiEnabled)
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  OutlinedButton(
                    onPressed: () async {
                      final summary = await c.requestSummary(widget.threadId);
                      if (summary != null && mounted) {
                        setState(() => _aiText = '${summary.label}\n${summary.summary}');
                      }
                    },
                    child: const Text('Request read-only AI summary'),
                  ),
                  if (_aiText != null)
                    Card(
                      child: Padding(
                        padding: const EdgeInsets.all(12),
                        child: Text(_aiText!),
                      ),
                    ),
                ],
              ),
            ),
          Padding(
            padding: const EdgeInsets.all(12),
            child: Column(
              children: [
                TextField(
                  controller: _composer,
                  minLines: 2,
                  maxLines: 5,
                  decoration: const InputDecoration(labelText: 'Reply (queued if offline)'),
                ),
                CheckboxListTile(
                  value: _sensitive,
                  onChanged: (v) => setState(() => _sensitive = v ?? false),
                  title: const Text('Label sensitive'),
                  controlAffinity: ListTileControlAffinity.leading,
                ),
                FilledButton(
                  onPressed: () async {
                    await c.queueReply(
                      threadId: widget.threadId,
                      body: _composer.text,
                      sensitive: _sensitive,
                    );
                    _composer.clear();
                  },
                  child: const Text('Queue reply'),
                ),
                ErrorText(c.lastError),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

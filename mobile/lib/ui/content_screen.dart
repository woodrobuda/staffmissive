// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:material_ui/material_ui.dart';

import '../state/care_team_controller.dart';
import 'widgets.dart';

class ContentScreen extends StatefulWidget {
  const ContentScreen({super.key, required this.controller, this.slug = 'wellbeing-guide'});
  final CareTeamController controller;
  final String slug;

  @override
  State<ContentScreen> createState() => _ContentScreenState();
}

class _ContentScreenState extends State<ContentScreen> {
  @override
  void initState() {
    super.initState();
    widget.controller.loadPinnedContent(slug: widget.slug);
  }

  @override
  Widget build(BuildContext context) {
    final content = widget.controller.pinnedContent;
    return Scaffold(
      appBar: AppBar(title: const Text('Pinned education')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          const DisclaimerBanner(),
          const SizedBox(height: 12),
          const Text(
            'Read-only guidopress snapshot pinned by staffmissive. The mobile app never authors or publishes content.',
          ),
          const SizedBox(height: 12),
          if (content == null)
            const Text('Loading pinned content…')
          else ...[
            Text(content.title, style: Theme.of(context).textTheme.titleLarge),
            const SizedBox(height: 8),
            Text('Slug ${content.slug} · revision ${content.revision}'),
            Text('SHA-256 ${content.sha256}'),
            const SizedBox(height: 12),
            Text(content.body),
          ],
          ErrorText(widget.controller.lastError),
        ],
      ),
    );
  }
}

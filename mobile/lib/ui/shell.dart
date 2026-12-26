// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:material_ui/material_ui.dart';

import '../core/constants.dart';
import '../state/care_team_controller.dart';
import 'handoff_screen.dart';
import 'inbox_screen.dart';
import 'settings_screen.dart';
import 'threads_screen.dart';
import 'widgets.dart';

class CareTeamShell extends StatefulWidget {
  const CareTeamShell({super.key, required this.controller, required this.onLock});
  final CareTeamController controller;
  final VoidCallback onLock;

  @override
  State<CareTeamShell> createState() => _CareTeamShellState();
}

class _CareTeamShellState extends State<CareTeamShell> {
  int _index = 0;

  @override
  Widget build(BuildContext context) {
    final c = widget.controller;
    final pages = <Widget>[
      InboxScreen(controller: c),
      ThreadsScreen(controller: c),
      HandoffScreen(controller: c),
      SettingsScreen(controller: c, onLock: widget.onLock),
    ];
    return Scaffold(
      appBar: AppBar(
        title: const Text(AppCopy.productName),
        actions: [
          IconButton(
            tooltip: 'Refresh',
            onPressed: c.refresh,
            icon: const Icon(Icons.refresh),
          ),
          IconButton(
            tooltip: 'Lock',
            onPressed: widget.onLock,
            icon: const Icon(Icons.lock),
          ),
        ],
      ),
      body: Column(
        children: [
          DisclaimerBanner(extra: c.banner),
          if (c.lastError != null) ErrorText(c.lastError),
          Expanded(child: pages[_index]),
        ],
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _index,
        onDestinationSelected: (i) => setState(() => _index = i),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.inbox), label: 'Inbox'),
          NavigationDestination(icon: Icon(Icons.forum), label: 'Threads'),
          NavigationDestination(icon: Icon(Icons.assignment), label: 'Handoff'),
          NavigationDestination(icon: Icon(Icons.security), label: 'Security'),
        ],
      ),
    );
  }
}

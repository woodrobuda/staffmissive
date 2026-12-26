// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:material_ui/material_ui.dart';

import '../core/constants.dart';
import '../state/care_team_controller.dart';
import 'widgets.dart';

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key, required this.controller});
  final CareTeamController controller;

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _url = TextEditingController(text: 'https://staffmissive.example.invalid');
  final _token = TextEditingController();
  final _demo = TextEditingController();

  @override
  void dispose() {
    _url.dispose();
    _token.dispose();
    _demo.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final c = widget.controller;
    return Scaffold(
      appBar: AppBar(title: const Text(AppCopy.productName)),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          DisclaimerBanner(
            extra: c.config.warnEphemeralDevKeys ? AppCopy.ephemeralKeyWarning : null,
          ),
          const SizedBox(height: 12),
          Text(AppCopy.nonClinical, style: Theme.of(context).textTheme.bodyMedium),
          const SizedBox(height: 8),
          Text(AppCopy.emergency),
          const SizedBox(height: 8),
          Text('Transport: HTTPS with TLS 1.3. Release builds refuse cleartext HTTP.'),
          Text('TLS pins configured: ${c.config.spkiPins.length}'),
          const SizedBox(height: 16),
          TextField(
            controller: _url,
            decoration: const InputDecoration(labelText: 'Server URL (HTTPS)'),
            keyboardType: TextInputType.url,
            textInputAction: TextInputAction.next,
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _token,
            decoration: const InputDecoration(labelText: 'OIDC access token'),
            obscureText: true,
            enableSuggestions: false,
            autocorrect: false,
          ),
          if (c.config.demoIdentityAllowed) ...[
            const SizedBox(height: 12),
            TextField(
              controller: _demo,
              decoration: const InputDecoration(
                labelText: 'Demo person id (development/test only)',
              ),
            ),
          ],
          const SizedBox(height: 16),
          FilledButton(
            onPressed: c.busy
                ? null
                : () => c.signIn(
                      baseUrl: _url.text,
                      token: _token.text,
                      demoUser: _demo.text.isEmpty ? null : _demo.text,
                    ),
            child: const Text('Sign in'),
          ),
          const SizedBox(height: 8),
          OutlinedButton(
            onPressed: c.busy
                ? null
                : () => c.signIn(baseUrl: _url.text, synthetic: true),
            child: const Text('Open synthetic demo (no server)'),
          ),
          ErrorText(c.lastError),
        ],
      ),
    );
  }
}

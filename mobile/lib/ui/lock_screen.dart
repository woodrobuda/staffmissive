// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'package:material_ui/material_ui.dart';

import '../core/constants.dart';
import '../security/session_lock.dart';
import 'widgets.dart';

class LockScreen extends StatefulWidget {
  const LockScreen({
    super.key,
    required this.lock,
    required this.onUnlocked,
  });

  final SessionLock lock;
  final VoidCallback onUnlocked;

  @override
  State<LockScreen> createState() => _LockScreenState();
}

class _LockScreenState extends State<LockScreen> {
  final _pin = TextEditingController();
  final _confirm = TextEditingController();
  String? _error;
  bool _hasPin = false;

  @override
  void initState() {
    super.initState();
    widget.lock.pinConfigured.then((value) {
      if (mounted) {
        setState(() => _hasPin = value);
      }
    });
  }

  @override
  void dispose() {
    _pin.dispose();
    _confirm.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    setState(() => _error = null);
    if (!_hasPin) {
      if (_pin.text != _confirm.text) {
        setState(() => _error = 'PIN entries do not match.');
        return;
      }
      try {
        await widget.lock.setPin(_pin.text);
        widget.lock.unlock();
        widget.onUnlocked();
      } catch (e) {
        setState(() => _error = e.toString());
      }
      return;
    }
    final ok = await widget.lock.unlockWithPin(_pin.text);
    if (ok) {
      widget.onUnlocked();
    } else {
      setState(() => _error = 'PIN not accepted.');
    }
  }

  @override
  Widget build(BuildContext context) {
    final reason = widget.lock.lastReason?.name ?? 'locked';
    return Scaffold(
      appBar: AppBar(title: const Text('${AppCopy.productName} locked')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          const DisclaimerBanner(),
          const SizedBox(height: 16),
          Text('App locked ($reason). Shared-device protection is on.'),
          const SizedBox(height: 12),
          TextField(
            controller: _pin,
            decoration: InputDecoration(labelText: _hasPin ? 'PIN' : 'Create PIN (4–8 digits)'),
            obscureText: true,
            keyboardType: TextInputType.number,
          ),
          if (!_hasPin) ...[
            const SizedBox(height: 12),
            TextField(
              controller: _confirm,
              decoration: const InputDecoration(labelText: 'Confirm PIN'),
              obscureText: true,
              keyboardType: TextInputType.number,
            ),
          ],
          const SizedBox(height: 16),
          FilledButton(onPressed: _submit, child: Text(_hasPin ? 'Unlock' : 'Save PIN and unlock')),
          const SizedBox(height: 8),
          OutlinedButton(
            onPressed: () async {
              final ok = await widget.lock.unlockWithBiometrics();
              if (ok) {
                widget.onUnlocked();
              } else {
                setState(() => _error = 'Biometric unlock unavailable. Use PIN.');
              }
            },
            child: const Text('Unlock with biometrics'),
          ),
          ErrorText(_error),
        ],
      ),
    );
  }
}

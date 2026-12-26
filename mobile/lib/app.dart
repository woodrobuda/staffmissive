// Copyright 2026 Roy Woods
// Licensed under the Apache License, Version 2.0

import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:local_auth/local_auth.dart';
import 'package:material_ui/material_ui.dart';
import 'package:path_provider/path_provider.dart';

import 'api/http_staffmissive_api.dart';
import 'core/config.dart';
import 'core/constants.dart';
import 'core/redacting_logger.dart';
import 'security/secret_store.dart';
import 'security/session_lock.dart';
import 'state/care_team_controller.dart';
import 'storage/encrypted_store.dart';
import 'ui/lock_screen.dart';
import 'ui/login_screen.dart';
import 'ui/shell.dart';
import 'ui/theme.dart';

class StaffmissiveApp extends StatefulWidget {
  const StaffmissiveApp({super.key, this.controller, this.lock});

  final CareTeamController? controller;
  final SessionLock? lock;

  @override
  State<StaffmissiveApp> createState() => _StaffmissiveAppState();
}

class _StaffmissiveAppState extends State<StaffmissiveApp> with WidgetsBindingObserver {
  CareTeamController? _controller;
  SessionLock? _lock;
  Timer? _idleTimer;
  bool _privacyCover = false;
  Object? _bootError;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _boot();
  }

  Future<void> _boot() async {
    try {
      if (widget.controller != null && widget.lock != null) {
        _controller = widget.controller;
        _lock = widget.lock;
      } else {
        final logger = RedactingLogger();
        final secrets = kIsWeb ? MemorySecretStore() : KeychainSecretStore();
        final dir = await getApplicationSupportDirectory();
        final store = EncryptedLocalStore(
          secrets: secrets,
          file: File('${dir.path}/staffmissive-cache.enc'),
        );
        final auth = LocalAuthentication();
        final lock = SessionLock(
          secrets: secrets,
          idleTimeout: AppConfig.fromEnvironment().idleTimeout,
          biometricAuthenticate: () => auth.authenticate(
            localizedReason: 'Unlock staffmissive',
            biometricOnly: false,
          ),
        );
        final config = AppConfig.fromEnvironment();
        final api = HttpStaffmissiveApi(config: config, logger: logger);
        _lock = lock;
        _controller = CareTeamController(
          config: config,
          api: api,
          secrets: secrets,
          store: store,
          lock: lock,
          logger: logger,
        );
        await _controller!.bootstrap();
      }
      _idleTimer = Timer.periodic(const Duration(seconds: 15), (_) {
        final lock = _lock;
        if (lock != null && lock.evaluateIdle() && mounted) {
          setState(() {});
        }
      });
    } catch (e) {
      _bootError = e;
    }
    if (mounted) {
      setState(() {});
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final lock = _lock;
    if (lock == null) {
      return;
    }
    if (state == AppLifecycleState.inactive || state == AppLifecycleState.paused) {
      lock.onBackgrounded();
      setState(() => _privacyCover = true);
    }
    if (state == AppLifecycleState.resumed) {
      setState(() => _privacyCover = false);
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _idleTimer?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: AppCopy.productName,
      theme: StaffmissiveTheme.light(),
      builder: (context, child) {
        final media = MediaQuery.of(context);
        final clamped = media.textScaler.clamp(minScaleFactor: 1, maxScaleFactor: 2);
        return MediaQuery(
          data: media.copyWith(textScaler: clamped),
          child: child ?? const SizedBox.shrink(),
        );
      },
      home: _home(),
    );
  }

  Widget _home() {
    if (_bootError != null) {
      return Scaffold(body: Center(child: Text('Unable to start staffmissive.')));
    }
    final controller = _controller;
    final lock = _lock;
    if (controller == null || lock == null) {
      return const Scaffold(body: Center(child: CircularProgressIndicator()));
    }
    return AnimatedBuilder(
      animation: controller,
      builder: (context, _) {
        Widget page;
        if (lock.locked) {
          page = LockScreen(
            lock: lock,
            onUnlocked: () => setState(() {}),
          );
        } else if (!controller.signedIn) {
          page = LoginScreen(controller: controller);
        } else {
          page = CareTeamShell(
            controller: controller,
            onLock: () {
              lock.lock(LockReason.manual);
              setState(() {});
            },
          );
        }
        return Listener(
          onPointerDown: (_) => lock.touch(),
          child: Stack(
            children: [
              page,
              if (_privacyCover)
                const Positioned.fill(
                  child: ColoredBox(
                    color: Color(0xFF0B4F6C),
                    child: Center(
                      child: Text(
                        'staffmissive locked for privacy',
                        style: TextStyle(color: Colors.white, fontSize: 18),
                      ),
                    ),
                  ),
                ),
            ],
          ),
        );
      },
    );
  }
}

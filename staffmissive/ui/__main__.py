# Copyright 2026 Roy Woods
"""Run the staffmissive web UI: ``python -m staffmissive.ui [--host 127.0.0.1] [--port 8101]``. Localhost by default."""

from __future__ import annotations

import argparse
import ipaddress
import sys

from staffmissive.ui.kit import LOOPBACK_HOSTS


def _loopback(host: str) -> bool:
    if host in LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m staffmissive.ui", description="staffmissive web UI (see docs/WEB_UI.md)"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8101)
    parser.add_argument("--tls-cert")
    parser.add_argument("--tls-key")
    parser.add_argument("--behind-tls-proxy", action="store_true", help="a TLS-terminating proxy is in front")
    parser.add_argument("--allowed-host", action="append", default=[], help="Host header to accept (repeatable)")
    args = parser.parse_args(argv)
    tls = bool(args.tls_cert and args.tls_key)
    if not _loopback(args.host) and not ((tls or args.behind_tls_proxy) and args.allowed_host):
        print("refusing non-loopback bind without TLS (or --behind-tls-proxy) and --allowed-host", file=sys.stderr)
        return 2
    import uvicorn

    from staffmissive.ui.app import create_ui_app

    hosts = frozenset(LOOPBACK_HOSTS | {h.lower() for h in args.allowed_host})
    app = create_ui_app(allowed_hosts=hosts, secure_cookies=tls or args.behind_tls_proxy)
    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        ssl_certfile=args.tls_cert,
        ssl_keyfile=args.tls_key,
        server_header=False,
        access_log=False,
        proxy_headers=False,
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

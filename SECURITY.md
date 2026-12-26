# Security policy

staffmissive is a private reference implementation that must only process **synthetic** data.

## Reporting a vulnerability
Do not open a public issue. Report privately to the repository owner (GitHub private vulnerability
reporting / Security Advisories on this repository). Include reproduction steps and impact. Expect an
acknowledgement within 5 business days.

## Scope
In scope: authentication/authorization bypass, IDOR, crypto misuse, audit-chain bypass, injection,
information leakage in logs or errors, dependency vulnerabilities.

## Practices
- CI (workflows staged in `ci/github-workflows/` until moved to `.github/workflows/`) runs ruff, mypy, bandit, pip-audit, pytest and CodeQL on every push/PR; Dependabot updates pip,
  Docker and Actions weekly.
- Dependencies are hash-pinned (`pip install --require-hashes`).
- Secrets come only from the environment / a secret manager; `.env` is git-ignored.
- If real PHI is ever found in this system, treat it as an incident: stop processing, notify the owner.

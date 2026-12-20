# Security policy

## Reporting a vulnerability

**Please do not open a public issue for security vulnerabilities.**

Use GitHub's private security advisory feature: open
https://github.com/fluder/mrgr/security/advisories/new, or:
1. Go to the **Security** tab of this repository.
2. Click **Report a vulnerability**.
3. Describe the issue. We'll respond via the advisory thread.

## Scope

In scope: the mrgr server, agent container, and the deploy tool (`d`, from https://github.com/fluder/dtool).

Out of scope: third-party services and packages mrgr depends on (report those upstream),
issues that require physical access to the server, and social-engineering attacks.

## Alpha status

mrgr is currently in **alpha**. Security response is best-effort. We aim to
acknowledge reports within a few days and release fixes for critical issues as
quickly as possible.

## Supported versions

Only the **latest release** receives security fixes.

# Security policy

[繁體中文](SECURITY.md)

## Supported versions

| Version | Supported |
| --- | --- |
| 1.0.x | ✅ |
| < 1.0 | ❌ |

## Reporting a vulnerability

Keep security reports private. In this repository, go to **Security → Report a vulnerability** to report privately through GitHub.

## Sensitive data handled by this project

- The **IBM Quantum API token** is stored only in Windows Credential Manager (keyring). It is never written to files, logs, project files, or exported settings. Logs and error messages redact secret values.
- Parameter expressions use an allowlist parser and avoid `eval` and `exec`.
- Plugins are **code** that runs with your permissions. New plugins are disabled by default. Enable only plugins you trust.

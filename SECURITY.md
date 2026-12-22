# Security

## Reporting a problem

Please report vulnerabilities privately through the repository's **Security advisories** page, not in a public issue. Include steps to reproduce. You will get a reply within a few days.

## Design rules

* Repositories are always **private**.
* The GitHub token is kept in the OS keychain, never in a config file.
* Signing passwords are kept in the OS keychain; secrets are encrypted locally (libsodium sealed boxes) with the repository's public key before upload.
* Secrets are only visible to the installer/signing step of the generated workflow.
* Third-party GitHub Actions are pinned to commit SHAs at build time.
* `.env`, key and certificate files in a project are never uploaded.
* The token is never sent to download hosts (redirects are followed manually).
* Nothing is uploaded until the user has agreed and pressed Build.

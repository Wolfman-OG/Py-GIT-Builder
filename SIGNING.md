# Signing your installers

Signing is optional. Without it, installers work but people see a warning:

| System | Unsigned | Signed |
| --- | --- | --- |
| Windows | SmartScreen: "Windows protected your PC" (More info, Run anyway) | Publisher name shown; reputation builds over time |
| macOS | Ad-hoc signed; users right-click, Open | With Developer ID and notarization: opens normally |
| Linux | Installs normally | A detached `.asc` GPG signature is written next to the `.deb` |

**You sign with your own credentials.** Py Builder never signs with anyone else's identity, and does not provide certificates.

## What you need

* **Windows:** a code-signing certificate as a `.pfx` file, plus its password. Cloud services (Azure Trusted Signing, SignPath) are not supported yet.
* **macOS:** an Apple Developer Program membership and a *Developer ID Application* certificate exported as `.p12`. For notarization: your Apple ID, Team ID and an app-specific password.
* **Linux:** an ASCII-armoured private GPG key (`gpg --export-secret-keys --armor KEYID`), optionally with a passphrase.

## How credentials are handled

1. Passwords are kept in your computer's keychain (never in Py Builder's settings file). If no keychain exists they are held only until you close the app.
2. Certificate files are read when you press Build. Only their *path* is remembered.
3. Values are encrypted on your computer with your repository's public key before upload, and stored as repository secrets.
4. The generated workflow gives secrets only to the single step that builds and signs the installer. The app build, tests and downloads never see them.
5. Unticking a system removes its secrets from the repository on the next build.
6. A temporary keychain (macOS) or key ring (Linux) and the temporary certificate file (Windows) are deleted when signing ends.

If signing is switched on and fails, the build fails. It never silently ships unsigned files.

## Status

Linux GPG signing is tested end to end. Windows signing, macOS signing and notarization are tested with mocked tools only; they have not yet run on real Windows or macOS with real certificates. Please report problems.

# Py Builder user guide

Py Builder turns a Python project folder into installers for Windows, macOS (Intel and Apple Silicon) and Linux. You never need a terminal.

## The five steps

1. **Project.** Choose your project folder. Py Builder reads it and works out the entry point, app type (window or console), dependencies, data files and hidden imports.
2. **Review.** Check what it found. Change the name, version, publisher, icon and entry point if needed. Press Save to write `packager.toml` into your project (nothing else in your project is changed).
3. **Targets.** Choose **Build on GitHub** (all four targets) or **Build here** (only the system you are on).
4. **Signing (optional).** Skip it to build unsigned. See [SIGNING.md](../SIGNING.md).
5. **Build.** Press Build and watch the log. When it finishes, Open folder shows the installers.

## Building on GitHub

Windows and macOS apps can only be built on those systems, so Py Builder uses GitHub Actions.

1. Register a GitHub OAuth App once (Settings, Developer settings, OAuth Apps) and tick **Enable Device Flow**. Paste its Client ID into the sign-in window.
2. Click **Sign in to GitHub**, open the address shown and enter the code. Your token is stored in your computer's keychain, never in a file.
3. The first time you build, Py Builder asks whether it may upload your project to a **private repository in your own account**. It creates one repository per project and reuses it. Files such as `.env`, keys and certificates are never uploaded.
4. Each build is a new workflow run. Installers are downloaded for you when it finishes.

GitHub's free plan includes private-repository build minutes. macOS minutes count for more than Linux minutes, so a four-target build uses a noticeable share of them.

## Outputs

| System | Installer |
| --- | --- |
| Windows | `.exe` (Inno Setup) |
| macOS | `.dmg` |
| Linux | `.deb` (Debian, Ubuntu, Linux Mint) |

## Smaller apps

Py Builder leaves out Qt modules your code never imports. You can also list modules and file patterns to leave out on the Review screen. Check "Run a launch check" to confirm each app starts before it is packaged.

## When something goes wrong

* **Build failed on one target.** The log shows the failing step and the last lines of the job log. Fix the cause (usually a missing dependency in `requirements.txt` or a hidden import) and build again.
* **Sign-in fails.** Check the Client ID, and that Device Flow is enabled on the OAuth App.
* **Signing fails.** The build fails on purpose rather than shipping an unsigned file you thought was signed. The message names the step.

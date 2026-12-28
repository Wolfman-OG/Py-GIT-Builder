# Building Py Builder for macOS

GitHub builds the macOS installers for you. You do not need a Mac to make them.

## Build it

1. Open your repository on GitHub and click the **Actions** tab.
2. In the list on the left, click **Build macOS**.
3. Click **Run workflow**. The box lists the builds to make: `macos-arm64,macos-x64` makes both. Use `macos-arm64` alone for Apple silicon (M1 and later) or `macos-x64` alone for Intel Macs. Then click the green **Run workflow** button.
4. Wait several minutes (macOS builds are slower than the others). The run shows a green tick when it has finished. A red cross means it failed; open the run to read which step stopped.
5. Open the finished run. Under **Artifacts** at the bottom, download **Py-Builder-0.1.0-macos-arm64** and/or **Py-Builder-0.1.0-macos-x64**.

Each download is a `.zip`. Unzip it. Inside are:

* A `.dmg` disk image, the installer to give to people.
* A `.tar.gz` with the app, for people who do not want the disk image.

macOS build time counts for more of GitHub's free minutes than Linux, so build only the version you need.

GitHub keeps the downloads for 14 days, so keep a copy of anything you want to keep.

## Install it

1. Open the `.dmg`.
2. Drag **Py Builder** into **Applications**.
3. The first time, **right-click** Py Builder in Applications and choose **Open**, then click **Open** again.

The app is not signed with an Apple certificate, so macOS stops a normal double-click the first time. Right-click then Open is the usual way around it, and it only has to be done once. Signing and notarization remove the warning (see below).

Which one do I need? Click the Apple menu, then **About This Mac**. "Apple M1" (or M2, M3 and so on) means Apple silicon, so use `macos-arm64`. "Intel" means use `macos-x64`.

## The app on macOS

Once installed, the app looks the same as on other systems. Help opens the guide and Theme switches between light and dark.

![Py Builder in dark mode](images/07-dark.png)

See the [user guide](USER_GUIDE.md) for the five steps.

## Sign it (optional)

You need an Apple Developer Program membership and a Developer ID Application certificate (`.p12`). To notarize, you also need your Apple ID, Team ID and an app-specific password. Add them on the Signing screen in Py Builder, or follow [SIGNING.md](../SIGNING.md).

![The Signing screen](images/04-signing.png)

macOS signing and notarization have been tested with mock tools only, not yet with a real Apple account.

## If the build fails

* Run it again once. GitHub sometimes fails to start a machine.
* If **Build macOS** is not in the list, check that `.github/workflows/build-macos.yml` is in your repository.
* The step name in the failed run says what went wrong. Send it along when you ask for help.

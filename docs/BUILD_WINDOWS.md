# Building Py Builder for Windows

GitHub builds the Windows installer for you. You do not need a Windows computer to make it.

## Build it

1. Open your repository on GitHub and click the **Actions** tab.
2. In the list on the left, click **Build Windows**.
3. Click **Run workflow**, leave the settings as they are and click the green **Run workflow** button.
4. Wait a few minutes. The run shows a green tick when it has finished. A red cross means it failed; open the run to read which step stopped.
5. Open the finished run. Under **Artifacts** at the bottom, download **Py-Builder-0.1.0-windows-x64**.

The download is a `.zip`. Unzip it. Inside are:

* `Py-Builder-0.1.0-setup.exe`, the installer to give to people.
* `Py-Builder-0.1.0-windows-x64.zip`, the app as a plain folder, for people who do not want to install it.

GitHub keeps the download for 14 days, so keep a copy of anything you want to keep.

## Install it

Double-click `Py-Builder-0.1.0-setup.exe` and follow the steps. Py Builder then appears in the Start menu, and Windows lists it under Installed apps so it can be removed there.

Because the installer is not signed, Windows shows **"Windows protected your PC"**. Click **More info**, then **Run anyway**. This is normal for unsigned software. Signing removes the warning (see below).

## The app on Windows

Once installed, the app looks the same as on other systems. Help opens the guide and Theme switches between light and dark.

![Py Builder on the Review screen](images/02-review.png)

See the [user guide](USER_GUIDE.md) for the five steps.

## Sign it (optional)

You need a code-signing certificate (`.pfx`) and its password. Add them on the Signing screen in Py Builder, or follow [SIGNING.md](../SIGNING.md).

![The Signing screen](images/04-signing.png)

Windows signing has been tested with mock tools only, not yet with a real certificate.

## If the build fails

* Run it again once. GitHub sometimes fails to start a machine.
* If **Build Windows** is not in the list, check that `.github/workflows/build-windows.yml` is in your repository.
* The step name in the failed run says what went wrong. Send it along when you ask for help.

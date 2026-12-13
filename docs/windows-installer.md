# Windows MSI installer

Windows releases ship two files:

| File | What it is |
|---|---|
| `carveracontroller-community-<ver>-windows-x64.exe` | Portable app. A single self-extracting exe that runs without installing. |
| `carveracontroller-community-<ver>-windows-x64.msi` | Installer. Adds Start Menu and Desktop shortcuts and a Settings > Apps entry, and upgrades in place. |

The MSI is built with the [WiX Toolset](https://wixtoolset.org/) from
[`assets/packaging/windows/carveracontroller.wxs`](../assets/packaging/windows/carveracontroller.wxs).
The comments in that file explain each part.

## How it works

```
PyInstaller --onedir  ->  dist/carveracontroller/        (about 1,200 files)
                                     |
carveracontroller.wxs  --------------+  wix build
                                     v
              dist/carveracontroller-community-<ver>-windows-x64.msi
```

An MSI is not a program. It is a database of tables (`File`, `Directory`,
`Component`, `Shortcut`, ...) that Windows Installer (`msiexec`) reads and
applies. Uninstall, repair, rollback on failure and silent installs come from
Windows Installer itself.

Key ideas:

- **UpgradeCode** is the permanent identity of a product. **Never change it.** A new
  version uses it to find and replace the installed one. A different UpgradeCode installs
  a second, separate app, which is how the stable and RC products below are kept apart.
  ProductCode and PackageCode are generated fresh for every build.
- **Components** are the smallest units Windows Installer tracks, with one file each
  here. Each has a GUID and a **KeyPath**, which is what Windows checks to decide "is this
  installed?". `<Files Include="...\**">` harvests the PyInstaller folder and gives each
  file a GUID derived from its install path, so the GUID stays stable between builds.
  A shortcut cannot be a KeyPath, so each shortcut component also writes an HKCU
  registry value to serve as its KeyPath (rule ICE38).
- **Features** are the parts a user can choose. `Main` is required. `Desktop shortcut`
  is optional: it can be turned off under Advanced, or with `ADDLOCAL=Main`.
- **MajorUpgrade** removes the installed version when a new one installs.
  `AllowDowngrades="yes"` lets any version replace any other, so dated dev builds and
  releases can replace each other and people can roll back. Settings live in the
  user profile (`~/.kivy` and the app's user-data folder under `%APPDATA%`), not the
  install folder, so they survive.

## Versions

MSI versions are `major.minor.build`. Major and minor are at most 255, build is at
most 65535, and a fourth field is ignored when versions are compared.
`msi_version()` in `scripts/msi_installer.py` maps project versions:

| Project version | MSI ProductVersion | exe FileVersion |
|---|---|---|
| `2.3.0` | `2.3.0` | `2.3.0` |
| `2.3.0-RC2` | `2.3.0` | `2.3.0.2` |
| `2026.11.28` (dev build) | `26.11.28` | `2026.11.28` |

The app's own window title always shows the full version (`v2.3.0-RC2`).

## Stable and RC products

Windows Installer has no "beta channel". Instead, one `.wxs` builds two products, picked
by `msi_channel()` from the version (VS Code and VS Code Insiders work the same way):

| Version | Product | UpgradeCode |
|---|---|---|
| `2.3.0` | Carvera Controller Community | `76618db6-ebdf-41e2-a41f-905c8877389a` |
| `2.3.0-RC2`, `2026.11.28` (dev) | Carvera Controller Community (RC) | `7a6aa9c9-0748-43d5-ab49-b74cefbd28f7` |

Each product has its own name, install folder, Start Menu and Desktop shortcuts,
Settings > Apps entry and registry key, so both can be installed side by side, and each
MSI only upgrades its own product. RC2 replaces RC1 even though both are MSI version
`2.3.0`, because `AllowDowngrades` leaves no upper version bound.

As with every desktop build (portable exe, AppImage, macOS), both apps share the same
settings: `~/.kivy` and the app's user-data folder.

## In-app update check

The Controller's update window links to the release file for the running platform. The
app detects an MSI install from how PyInstaller runs it: the portable exe is a onefile
build that unpacks to a temp folder, while the MSI installs the onedir build, whose
`_internal` folder sits next to the exe (`is_msi_install()` in
`carveracontroller/updater/platform.py`). MSI installs get the `.msi` link instead of
the `.exe`.

Which release is offered follows the existing "Include pre-releases" setting, which
turns on by itself when running a pre-release. The RC app therefore offers newer RCs and
newer stable releases. The stable app offers stable releases unless the setting is on.
The downloaded MSI installs into its own product: a stable MSI run from the RC app
installs the stable app alongside, after which the RC app can be removed.

## Install scope: all users or just you

The installer can install **for all users** (`C:\Program Files\...`, needs admin) or
**just for you** (`%LocalAppData%\Apps\...`, no admin). The quick **Install** button
installs for all users. The choice is under **Advanced**.

Only one scope may be installed at a time:

| Already installed | Quick Install does | Choosing the other scope |
|---|---|---|
| nothing | installs for all users | allowed |
| for all users | upgrades it | blocked: "already installed for all users" |
| just for you | upgrades it (stays just-you) | blocked: "remove it in Settings > Apps first" |

Why: both scopes use the same component GUIDs, and Windows Installer
reference-counts components across scopes. With both installed, removing one would
leave its files behind ("another client exists"). MajorUpgrade also only finds
installs in its own scope. Each install writes an `InstallScope` marker under
`HKMU\Software\Carvera-Community\Carvera Controller Community`, which is HKLM for all
users and HKCU for just you. The next install reads the marker back to choose the
default and enforce the rule.

Moving from just-you to all-users automatically would need a WiX Burn bootstrapper
(`setup.exe`), because one MSI cannot uninstall another while it runs.

### Pitfalls the `.wxs` works around

These are commented in place. Keep them in mind when editing:

1. `Scope="perUserOrMachine"` defaults `MSIINSTALLPERUSER=1`, so Windows Installer
   starts per-user. `ALLUSERS=1` is set in the UI sequence to make all users the
   default.
2. Standard folders such as `ProgramFiles64Folder` are resolved once at startup for the
   starting scope, so the all-users folder uses `[%ProgramW6432]` instead.
3. `FindRelatedProducts`, the upgrade search, only searches the current scope and is
   not repeated on the server. It is moved after `AppSearch` and the scope default.

## Building locally (Windows)

Prerequisites, in addition to the normal Windows build (Python 3.12, Poetry, Visual
Studio C++ build tools, gettext):

```powershell
winget install --id Microsoft.DotNet.SDK.8 --exact
dotnet tool install --global wix --version 7.0.1
```

Build:

```powershell
poetry run python scripts/build.py --os windows --msi --version 2.3.0-RC2
```

`build.py` checks the WiX version and adds the `WixToolset.UI.wixext` extension if it
is missing. It also generates `build/License.rtf` from `LICENSE` (the licence dialog
only accepts RTF). The build runs `wix build` with `-wx`, so warnings fail it. For
example, a payload path that harvests zero files (`WIX8600`) fails the build instead of
producing an empty installer.

To change only the `.wxs`, rebuild the MSI without rerunning PyInstaller:

```powershell
wix build assets\packaging\windows\carveracontroller.wxs -arch x64 -acceptEula wix7 `
  -ext WixToolset.UI.wixext -wx -pdbtype none -d Version=1.2.3 `
  -d "PayloadDir=$PWD\dist\carveracontroller" `
  -d "IconFile=$PWD\assets\packaging\icon-src.ico" `
  -d "LicenseRtf=$PWD\build\License.rtf" -o dist\test.msi
```

`PayloadDir` must be absolute, because `<Files Include>` resolves relative paths
against the `.wxs` file's folder.

## Testing

Always log (`/l*v`). The log answers almost every question.

```powershell
msiexec /i dist\<file>.msi /l*v install.log                 # full UI
msiexec /i dist\<file>.msi /qn ALLUSERS=1 /l*v install.log  # silent, all users (admin)
msiexec /i dist\<file>.msi /qn MSIINSTALLPERUSER=1 /l*v install.log  # silent, just you
msiexec /x dist\<file>.msi /l*v uninstall.log               # uninstall
```

Silent installs skip the UI sequence, so pass the scope explicitly as above.

`msiexec` exit codes: `0` success, `1602` cancelled, `1603` fatal error or blocked by the
scope guard (search the log for `Return value 3`), `3010` success but a reboot is needed.

Useful log searches: `FindRelatedProducts` (did the upgrade find the old version?),
`Disallowing uninstallation of component` (a component is shared with another
install), and `Property(S): APPLICATIONFOLDER` (where files went).

A release check: install the previous version and then the new one. Make sure there
is one Settings > Apps entry, that the shortcut launches the app, and that uninstall
removes the folder while the settings in `~/.kivy` and `%APPDATA%` stay.

## CI

`.github/workflows/release.yaml` installs the .NET 8 SDK and WiX 7.0.1, then builds with
`--msi`. The MSI is uploaded as its own artifact (`windows-msi-assets-win64`), so the
SignPath `windows-portable-exe` signing configuration still receives only the
portable exe. Keep the WiX version in the workflow equal to `WIX_VERSION` in
`build.py`.

## Licensing (WiX v7)

WiX v7 requires accepting the Open Source Maintenance Fee (OSMF) EULA. The build
passes `-acceptEula wix7`. According to the EULA, the fee applies only to use in
revenue-generating activities by users with annual gross revenue of US$10,000 or
more. See <https://wixtoolset.org/osmf/>.

## Not done yet

- **Code signing the MSI.** This needs a SignPath artifact configuration for MSI files,
  set up by a maintainer. Ideally it signs the files inside first (deep signing), then
  the MSI itself. Until then, Windows SmartScreen shows "unknown publisher" for the MSI.
- **Automatic just-you to all-users migration** (see above). This would need a Burn
  bootstrapper.

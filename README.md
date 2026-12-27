# Hades Accessibility Mods Installer

Installs the [Hades Accessibility Mods](https://github.com/MichaelJohann1/hades-accessibility-mods) to your game directory. It finds your Hades install automatically through Steam, downloads the mod files, and copies them to the right place. Checks for installer updates on startup.

The files normally go in the game's `x64` folder. If there is no `x64` folder, the installer looks for `Hades.exe` in the folder you chose, and up to two folders inside it, and puts the files next to it. This means it should also work with the game from PC stores other than Steam, such as the Epic Games Store. For those, browse to your game folder yourself, because only Steam copies are found automatically.

[Download the latest installer](https://github.com/MichaelJohann1/hades-accessibility-mods-installer/releases/latest/download/HadesAccessibilityInstaller.exe)

If old versions of the accessibility mods are in the game's `Content\Mods` folder, the installer removes them. It leaves mods from other people alone. If those mods use an outdated [ModUtil](https://github.com/SGG-Modding/ModUtil), the installer updates it to 2.10.0, the last version for this game, and keeps the old one in `Content\ModUtil-old`.

ModUtil comes with the installer, in the `ModUtil` folder, under the MIT License (see `ModUtil/LICENSE`).

## Building from source

Python 3.12+ required.

```
pip install wxPython pyinstaller
pyinstaller --clean HadesAccessibilityInstaller.spec
```

Output goes to `dist/`.

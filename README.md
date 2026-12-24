# Hades Accessibility Mods Installer

Installs the [Hades Accessibility Mods](https://github.com/MichaelJohann1/hades-accessibility-mods) to your game directory. It finds your Hades install automatically through Steam, downloads the mod files, and copies them to the right place. Checks for installer updates on startup.

The files normally go in the game's `x64` folder. If there is no `x64` folder, the installer looks for `Hades.exe` in the folder you chose, and up to two folders inside it, and puts the files next to it. This means it should also work with the game from PC stores other than Steam, such as the Epic Games Store. For those, browse to your game folder yourself, because only Steam copies are found automatically.

[Download the latest installer](https://github.com/MichaelJohann1/hades-accessibility-mods-installer/releases/latest/download/HadesAccessibilityInstaller.exe)

## Building from source

Python 3.12+ required.

```
pip install wxPython pyinstaller
pyinstaller --clean HadesAccessibilityInstaller.spec
```

Output goes to `dist/`.

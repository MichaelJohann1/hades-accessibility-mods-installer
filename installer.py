"""
Hades Accessibility Mods Installer
Downloads the latest mod files from GitHub and installs them to the Hades game directory.
"""

import datetime
import hashlib
import os
import re
import shutil
import sys
import ctypes
import urllib.request
import json
import threading
import winreg
import string
import zipfile
import tempfile
import webbrowser
import wx

# Installer version
INSTALLER_VERSION = "1.13"

# GitHub repo info
GITHUB_MOD_REPO = "MichaelJohann1/hades-accessibility-mods"
GITHUB_INSTALLER_REPO = "MichaelJohann1/hades-accessibility-mods-installer"
GITHUB_BRANCH = "main"
GITHUB_RAW_BASE = f"https://raw.githubusercontent.com/{GITHUB_MOD_REPO}/{GITHUB_BRANCH}/"
GITHUB_MOD_API_RELEASES = f"https://api.github.com/repos/{GITHUB_MOD_REPO}/releases"
GITHUB_INSTALLER_API_RELEASES = f"https://api.github.com/repos/{GITHUB_INSTALLER_REPO}/releases"
LICENSE_FILE = "LICENSE.txt"
ORIGINAL_LICENSE_FILE = "LICENSE-ORIGINAL.txt"
THIRD_PARTY_LICENSE_FILE = "THIRD-PARTY-LICENSES.md"

# Files to download and install next to Hades.exe (the x64 folder)
INSTALL_FILES = [
    "xinput1_4.dll",
]

# Speech files that mod versions up to 37 need. Newer versions have speech built in, so these
# are installed if the release has them, and removed if it does not.
OLD_SPEECH_FILES = [
    "Tolk.dll",
    "nvdaControllerClient64.dll",
]

# Our own mods that old versions installed as folders in Content/Mods
OLD_MOD_FOLDERS = [
    "AccesibilityDoor-MenuVer", "AccesibilityResourceMenu", "AccesibilityStoreMenu", "AccessibleBoonInfo",
    "AccessibleBoons", "AccessibleBroker", "AccessibleCodex", "AccessibleContractor",
    "AccessibleFountainBeacon", "AccessibleGameStats", "AccessibleKeepsakes", "AccessibleMirror",
    "AccessibleMusicPlayer", "AccessibleNotifications", "AccessiblePact", "AccessiblePool",
    "AccessibleQuestLog", "AccessibleRunClear", "AccessibleRunHistory", "AccessibleScrying",
    "AccessibleTraitTray", "AccessibleWeaponUpgrade", "AccessibleWell", "GodGaugeSounds", "NoTrapDamage",
    "RelationshipMenu", "RewardMenu",
]

# ModUtil, which other mods need. 2.10.0 is the last version for this game (3.0 and later are for
# Hades II). It comes with the installer, in the ModUtil folder.
MODUTIL_VERSION = "2.10.0"
MODUTIL_SCRIPTS = ["ModUtil.lua", "ModUtil.Extra.lua", "ModUtil.Main.lua", "ModUtil.Compat.lua", "ModUtil.Hades.lua"]

# ModUtil has no version number in it, so older releases are known by the start of the SHA-256 of
# ModUtil.lua (with Unix line ends)
OLD_MODUTIL_HASHES = {
    "c33608b5872f1c50": "2.0.9",
    "7dcfd5f94493a61d": "2.1.0",
    "ec9e758cb05acbf6": "2.2.0",
    "5ac8ced23daed2a2": "2.3",
    "959e90092e80f04a": "2.4.0",
    "fa0391f0d0c1a505": "2.5.0",
    "28e371d62ae935b1": "2.6.0",
    "d1631d14340c6ab1": "2.6 or 2.7",
    "df4509de1fac5404": "2.8.0",
    "bbe8acc68ca84154": "2.8.1",
    "873f98950c380864": "2.9.0",
}

# Extra files (for saving to installer folder)
README_FILE = "readme.html"
CHANGELOG_FILE = "changelog.txt"

# Installer exe name on GitHub releases
INSTALLER_EXE_NAME = "HadesAccessibilityInstaller.exe"

# The game program. The mod files go in the same folder.
GAME_EXE = "Hades.exe"

# Folders with other builds of the game (32-bit and Vulkan), which the mod does not work with
OTHER_BUILDS = ("x86", "x64vk")

# Version tracking file in game's x64 directory
VERSION_FILE = ".mod_version"


def _load_nvda():
    """Try to load NVDA controller client for speech output."""
    try:
        # Try bundled path first (PyInstaller)
        if getattr(sys, '_MEIPASS', None):
            dll_path = os.path.join(sys._MEIPASS, "nvdaControllerClient64.dll")
            if os.path.isfile(dll_path):
                lib = ctypes.windll.LoadLibrary(dll_path)
                if lib.nvdaController_testIfRunning() == 0:
                    return lib
        # Try system/PATH
        lib = ctypes.windll.LoadLibrary("nvdaControllerClient64")
        if lib.nvdaController_testIfRunning() == 0:
            return lib
    except (OSError, AttributeError):
        pass
    return None


_nvda = _load_nvda()


def nvda_speak(text):
    """Speak text through NVDA if available."""
    if _nvda:
        try:
            _nvda.nvdaController_speakText(text)
        except Exception:
            pass


def get_latest_mod_release():
    """Get the latest mod release from GitHub.
    Returns (tag, assets_dict, body) or (None, None, None).
    assets_dict maps filename -> download_url.
    The assets_dict may contain a special key '_zip_url' with the download URL
    for a HadesAccessibilityMods*.zip asset if one exists.
    """
    try:
        req = urllib.request.Request(
            GITHUB_MOD_API_RELEASES,
            headers={"Accept": "application/vnd.github.v3+json", "User-Agent": "HadesAccessibilityInstaller"}
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            releases = json.loads(resp.read().decode("utf-8"))

        for release in releases:
            tag = release.get("tag_name", "")
            # Skip installer-tagged releases
            if tag.startswith("installer-"):
                continue
            assets = {}
            for asset in release.get("assets", []):
                name = asset["name"]
                url = asset["browser_download_url"]
                assets[name] = url
                # Track zip asset specially
                if name.lower().startswith("hadesaccessibilitymods") and name.lower().endswith(".zip"):
                    assets["_zip_url"] = url
                    assets["_zip_name"] = name
            body = release.get("body", "")
            return tag, assets, body
        return None, None, None
    except Exception:
        return None, None, None


def get_installed_mod_version(x64_dir):
    """Read the installed mod version from the game directory."""
    version_file = os.path.join(x64_dir, VERSION_FILE)
    try:
        with open(version_file, "r") as f:
            return f.read().strip()
    except Exception:
        return None


def save_installed_mod_version(x64_dir, version):
    """Save the installed mod version to the game directory."""
    version_file = os.path.join(x64_dir, VERSION_FILE)
    try:
        with open(version_file, "w") as f:
            f.write(version)
    except Exception:
        pass


def _mod_version_newer(remote_tag, local_tag):
    """Return True if remote mod version is newer than local."""
    try:
        remote = tuple(int(x) for x in remote_tag.lstrip("v").split("."))
        local = tuple(int(x) for x in local_tag.lstrip("v").split("."))
        return remote > local
    except (ValueError, AttributeError):
        return remote_tag != local_tag


def find_steam_libraries():
    """Find all Steam library folders from the registry and libraryfolders.vdf."""
    libraries = []

    # Try to get the main Steam install path from the registry
    steam_path = None
    for key_path in [r"SOFTWARE\Valve\Steam", r"SOFTWARE\WOW6432Node\Valve\Steam"]:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path) as key:
                steam_path, _ = winreg.QueryValueEx(key, "InstallPath")
                break
        except (OSError, FileNotFoundError):
            pass

    if not steam_path:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"SOFTWARE\Valve\Steam") as key:
                steam_path, _ = winreg.QueryValueEx(key, "SteamPath")
        except (OSError, FileNotFoundError):
            pass

    if steam_path:
        libraries.append(os.path.join(steam_path, "steamapps", "common"))

        # Parse libraryfolders.vdf for additional library paths
        vdf_path = os.path.join(steam_path, "steamapps", "libraryfolders.vdf")
        if os.path.isfile(vdf_path):
            try:
                with open(vdf_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if '"path"' in line:
                            parts = line.split('"')
                            if len(parts) >= 4:
                                lib_path = parts[3].replace("\\\\", "\\")
                                common = os.path.join(lib_path, "steamapps", "common")
                                if common not in libraries:
                                    libraries.append(common)
            except Exception:
                pass

    # Also check common default locations as fallback
    for path in [
        r"C:\Program Files (x86)\Steam\steamapps\common",
        r"C:\Program Files\Steam\steamapps\common",
    ]:
        if path not in libraries:
            libraries.append(path)

    # Check all drive letters for Steam libraries
    for letter in string.ascii_uppercase:
        for steam_dir in [
            f"{letter}:\\SteamLibrary\\steamapps\\common",
            f"{letter}:\\Steam\\steamapps\\common",
            f"{letter}:\\Program Files (x86)\\Steam\\steamapps\\common",
        ]:
            if steam_dir not in libraries:
                libraries.append(steam_dir)

    return libraries


def find_game_directory():
    """Search for Hades.exe across all Steam libraries and return the game directory."""
    for common_dir in find_steam_libraries():
        hades_dir = os.path.join(common_dir, "Hades")
        hades_exe = os.path.join(hades_dir, "x64", "Hades.exe")
        if os.path.isfile(hades_exe):
            return hades_dir
    return ""


def find_exe_dir(path):
    """Find the folder that holds Hades.exe, starting from the folder the user chose.
    That is its x64 folder in a normal install. Copies without one, such as some from
    other stores, have the exe in the folder itself or up to two folders down.
    Returns "" if there is no Hades.exe.
    """
    if os.path.isfile(path):
        path = os.path.dirname(path)
    if os.path.basename(os.path.normpath(path)).lower() in OTHER_BUILDS:
        path = os.path.dirname(os.path.normpath(path))
    for folder in (os.path.join(path, "x64"), path):
        if os.path.isfile(os.path.join(folder, GAME_EXE)):
            return folder
    level = [path]
    for _ in range(2):
        subfolders = []
        for parent in level:
            try:
                with os.scandir(parent) as entries:
                    subfolders += sorted(e.path for e in entries if e.is_dir() and e.name.lower() not in OTHER_BUILDS)
            except OSError:
                continue
        for folder in subfolders:
            if os.path.isfile(os.path.join(folder, GAME_EXE)):
                return folder
        level = subfolders
    return ""


def get_installer_dir():
    """Get the directory where the installer is located."""
    if getattr(sys, 'frozen', False):
        # Running as PyInstaller bundle
        return os.path.dirname(sys.executable)
    else:
        # Running as script
        return os.path.dirname(os.path.abspath(sys.argv[0]))


def get_installer_path():
    """Get the full path of the current installer executable."""
    if getattr(sys, 'frozen', False):
        return sys.executable
    else:
        return os.path.abspath(sys.argv[0])


def get_resource_path(name):
    """Get the path of a file that comes with the installer."""
    return os.path.join(getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__)), name)


def old_modutil_version(folder):
    """The version of an out-of-date ModUtil, or "" if it is current, unknown or not there.
    Those before 2.0.9, such as the one our old versions came with, are one file, and with them
    the current game freezes when you change rooms. An unknown one may be somebody's own
    version, so it is not called old.
    """
    try:
        with open(os.path.join(folder, "ModUtil.lua"), "rb") as f:
            data = f.read().replace(b"\r\n", b"\n")
    except OSError:
        return ""
    if not os.path.isfile(os.path.join(folder, "ModUtil.Main.lua")):
        return "from 2021"
    return OLD_MODUTIL_HASHES.get(hashlib.sha256(data).hexdigest()[:16], "")


def import_modutil(content_dir, log_func):
    """Load the updated ModUtil in the game's scripts, the way the mod importer does it, so that
    the player does not have to run the importer. Does nothing if ModUtil was not loaded before.
    Returns False if the scripts could not be changed; they are then as they were.
    """
    scripts = os.path.join(content_dir, "Scripts")
    main = os.path.join(scripts, "Main.lua")
    backup = os.path.join(content_dir, "Backup", "Scripts", "Main.lua")
    ours = re.compile(rb'^[ \t]*Import[ \t]+"\.\./Mods/ModUtil/[^"\r\n]*"[ \t]*(?:\r?\n|\Z)', re.I | re.M)
    before = {}
    try:
        for name in os.listdir(scripts) if os.path.isdir(scripts) else []:
            if name.lower().endswith(".lua"):
                with open(os.path.join(scripts, name), "rb") as f:
                    data = f.read()
                if ours.search(data):
                    before[os.path.join(scripts, name)] = data
        if not before:
            return True
        after = {path: ours.sub(b"", data) for path, data in before.items()}
        if main not in before:
            with open(main, "rb") as f:
                before[main] = after[main] = f.read()
        text = after[main]
        # The importer needs its mark in a file it changed, and the unchanged file in Backup.
        # Without them it would add every line a second time.
        marked = b"MODIFIED by Mod Importer @" in text
        if not marked:
            os.makedirs(os.path.dirname(backup), exist_ok=True)
            with open(backup, "wb") as f:
                f.write(text)
        lines = [b'Import "../Mods/ModUtil/' + name.encode() + b'"' for name in MODUTIL_SCRIPTS]
        # Before the other mods, which need it, at the end of the file
        mods = re.search(rb'(?:^[ \t]*Import[ \t]+"\.\./Mods/[^\r\n]*(?:\r?\n|\Z))+(?=\s*(?:-- MODIFIED[^\r\n]*\s*)?\Z)', text, re.M)
        mark = re.search(rb'^-- MODIFIED by Mod Importer @[^\r\n]*\s*\Z', text, re.M)
        at = mods.start() if mods else mark.start() if mark else len(text)
        head = text[:at]
        if head and not head.endswith(b"\n"):
            head += b"\r\n"
        text = head + b"\r\n".join(lines[1:]) + b"\r\n" + text[at:]
        bom = b"\xef\xbb\xbf" if text.startswith(b"\xef\xbb\xbf") else b""
        text = bom + lines[0] + b"\r\n" + text[len(bom):]
        if not marked:
            text += b"-- MODIFIED by Mod Importer @ " + str(datetime.datetime.now()).encode() + b" "
        after[main] = text
        for path, data in after.items():
            with open(path, "wb") as f:
                f.write(data)
        return True
    except OSError as e:
        log_func(f"  Warning: Could not change the game's scripts: {e}")
        for path, data in before.items():
            try:
                with open(path, "wb") as f:
                    f.write(data)
            except OSError:
                pass
        return False


def update_modutil(content_dir, log_func):
    """Replace an out-of-date ModUtil with the version that comes with the installer. The old one is
    kept in Content/ModUtil-old, where the mod importer does not look. If anything goes wrong,
    the old one is put back.
    """
    folder = os.path.join(content_dir, "Mods", "ModUtil")
    version = old_modutil_version(folder)
    if not version:
        return False
    old = os.path.join(content_dir, "ModUtil-old")
    number = 2
    while os.path.exists(old):
        old = os.path.join(content_dir, f"ModUtil-old-{number}")
        number += 1
    moved = False
    try:
        source = get_resource_path("ModUtil")
        if not all(os.path.isfile(os.path.join(source, name)) for name in MODUTIL_SCRIPTS + ["modfile.txt"]):
            raise OSError("the new version is missing from the installer")
        os.rename(folder, old)
        moved = True
        shutil.copytree(source, folder)
        if not import_modutil(content_dir, log_func):
            raise OSError("the game's scripts did not change")
    except OSError as e:
        if moved:
            try:
                shutil.rmtree(folder, ignore_errors=True)
                os.rename(old, folder)
            except OSError:
                log_func(f"  Your old ModUtil is in Content/{os.path.basename(old)}.")
        log_func(f"  Warning: Could not update ModUtil: {e}")
        log_func("  Please update ModUtil yourself. With an old one, the game can freeze when you change rooms.")
        return False
    log_func(f"  Updated ModUtil ({version}) to {MODUTIL_VERSION} for your other mods.")
    log_func(f"  The old one is in Content/{os.path.basename(old)}. You can delete it if your mods work.")
    return True


def remove_old_imports(content_dir, folders, log_func):
    """Take the lines that load mods from these folders out of the game's scripts. The mod
    importer put them there. Lines of other mods stay.
    """
    names = b"|".join(re.escape(name.encode()) for name in folders)
    line = re.compile(rb'^[ \t]*Import[ \t]+"\.\./Mods/(?:' + names + rb')/[^"\r\n]*"[ \t]*(?:\r?\n|\Z)', re.I | re.M)
    scripts = os.path.join(content_dir, "Scripts")
    changed = []
    for name in sorted(os.listdir(scripts)) if os.path.isdir(scripts) else []:
        if not name.lower().endswith(".lua"):
            continue
        path = os.path.join(scripts, name)
        try:
            with open(path, "rb") as f:
                old = f.read()
            new = line.sub(b"", old)
            if new != old:
                with open(path, "wb") as f:
                    f.write(new)
                changed.append(name)
        except OSError as e:
            log_func(f"  Warning: Could not take old mods out of {name}: {e}")
    return changed


def remove_old_mod_files(game_dir, log_func):
    """Remove the files of our own old versions, which had each mod in a folder in Content/Mods.
    They are now built into the DLL, and would run twice. Mods from other people are not touched.
    ModUtil and the mod importer are shared, so they only go if no other mod is left to use them.
    If there are other mods, an out-of-date ModUtil is updated.
    Returns a list of what was removed.
    """
    content_dir = os.path.join(game_dir, "Content")
    mods_dir = os.path.join(content_dir, "Mods")
    ours = {name.lower() for name in OLD_MOD_FOLDERS}
    removed = []

    def remove(path, name):
        try:
            if os.path.isdir(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
            removed.append(name)
        except OSError as e:
            log_func(f"  Warning: Could not remove {name}: {e}")

    found = sorted(os.listdir(mods_dir)) if os.path.isdir(mods_dir) else []
    for name in found:
        if name.lower() in ours and os.path.isdir(os.path.join(mods_dir, name)):
            remove(os.path.join(mods_dir, name), f"Content/Mods/{name}")
    old_imports = list(OLD_MOD_FOLDERS)

    others = [name for name in found if name.lower() not in ours and name.lower() != "modutil"]
    modutil = os.path.join(mods_dir, "ModUtil")
    update = False
    if others:
        update = bool(old_modutil_version(modutil))
    elif os.path.isdir(modutil) and (removed or old_modutil_version(modutil)):
        remove(modutil, "Content/Mods/ModUtil")
        old_imports.append("ModUtil")
    for name in remove_old_imports(content_dir, old_imports, log_func):
        log_func(f"  Took the old accessibility mods out of Content/Scripts/{name}.")
    if update:
        update_modutil(content_dir, log_func)

    if removed and not os.listdir(mods_dir):
        for name in ("Mods", "modimporter.py", "mod.log"):
            if os.path.exists(os.path.join(content_dir, name)):
                remove(os.path.join(content_dir, name), f"Content/{name}")
    if others:
        log_func(f"  Left your other mods alone: {', '.join(others)}")
    return removed


def check_for_installer_update():
    """Check GitHub releases for a newer installer version.
    Returns (new_version, download_url) if update available, else (None, None).
    """
    try:
        req = urllib.request.Request(
            GITHUB_INSTALLER_API_RELEASES,
            headers={"Accept": "application/vnd.github.v3+json", "User-Agent": "HadesAccessibilityInstaller"}
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            releases = json.loads(resp.read().decode("utf-8"))

        for release in releases:
            tag = release.get("tag_name", "")
            # Only look at installer-tagged releases (e.g. "installer-1.2")
            if not tag.startswith("installer-"):
                continue
            remote_version = tag.replace("installer-", "", 1)

            if _version_newer(remote_version, INSTALLER_VERSION):
                # Find the exe asset
                for asset in release.get("assets", []):
                    if asset["name"].lower() == INSTALLER_EXE_NAME.lower():
                        return remote_version, asset["browser_download_url"]
        return None, None
    except Exception:
        return None, None


def _version_newer(remote, local):
    """Return True if remote version is newer than local version."""
    try:
        remote_parts = [int(x) for x in remote.split(".")]
        local_parts = [int(x) for x in local.split(".")]
        return remote_parts > local_parts
    except (ValueError, AttributeError):
        return False


def _clean_release_body(body):
    """Strip basic Markdown (heading hashes) from a GitHub release body so it
    reads cleanly in a plain wx dialog / to a screen reader. Bullet dashes are
    left intact."""
    out = []
    for line in body.replace("\r\n", "\n").split("\n"):
        line = line.rstrip()
        if line.lstrip().startswith("#"):
            line = line.lstrip("#").strip()
        out.append(line)
    text = "\n".join(out)
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    return text.strip()


class InstallerFrame(wx.Frame):
    def __init__(self):
        super().__init__(None, title=f"Hades Accessibility Mods Installer v{INSTALLER_VERSION}", style=wx.DEFAULT_FRAME_STYLE & ~(wx.RESIZE_BORDER | wx.MAXIMIZE_BOX))

        self.game_dir = find_game_directory()
        self.installed = False
        self.game_x64_dir = ""
        self.latest_release = None  # (tag, assets, body) from get_latest_mod_release

        panel = wx.Panel(self)
        main_sizer = wx.BoxSizer(wx.VERTICAL)

        # Select Folder label
        label = wx.StaticText(panel, label="Select Folder:")
        main_sizer.Add(label, 0, wx.LEFT | wx.TOP, 10)

        # Path field + Browse button
        path_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.dir_text = wx.TextCtrl(panel, value=self.game_dir, size=(400, -1))
        path_sizer.Add(self.dir_text, 1, wx.EXPAND)
        self.browse_btn = wx.Button(panel, label="Browse for Folder...")
        path_sizer.Add(self.browse_btn, 0, wx.LEFT, 5)
        main_sizer.Add(path_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 10)

        # Checkboxes
        self.readme_cb = wx.CheckBox(panel, label="Save readme to installer folder")
        main_sizer.Add(self.readme_cb, 0, wx.LEFT | wx.TOP, 10)

        self.changelog_cb = wx.CheckBox(panel, label="Save changelog to installer folder")
        main_sizer.Add(self.changelog_cb, 0, wx.LEFT | wx.TOP, 5)

        # Buttons
        btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.install_btn = wx.Button(panel, label="Install Hades Mods")
        btn_sizer.Add(self.install_btn, 0)
        self.log_btn = wx.Button(panel, label="Open Debug Log Folder")
        self.log_btn.Disable()
        btn_sizer.Add(self.log_btn, 0, wx.LEFT, 5)
        self.exit_btn = wx.Button(panel, label="Exit")
        btn_sizer.Add(self.exit_btn, 0, wx.LEFT, 5)
        main_sizer.Add(btn_sizer, 0, wx.LEFT | wx.TOP, 10)

        # License buttons
        license_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.license_btn = wx.Button(panel, label="View License")
        license_sizer.Add(self.license_btn, 0)
        self.original_license_btn = wx.Button(panel, label="View Original License")
        license_sizer.Add(self.original_license_btn, 0, wx.LEFT, 5)
        self.third_party_license_btn = wx.Button(panel, label="View Third-Party Licenses")
        license_sizer.Add(self.third_party_license_btn, 0, wx.LEFT, 5)
        main_sizer.Add(license_sizer, 0, wx.LEFT | wx.TOP | wx.BOTTOM, 10)

        # Log area (read-only)
        self.log_text = wx.TextCtrl(panel, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_DONTWRAP, size=(500, 250))
        main_sizer.Add(self.log_text, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        panel.SetSizer(main_sizer)
        main_sizer.Fit(self)

        # Bind events
        self.browse_btn.Bind(wx.EVT_BUTTON, self.on_browse)
        self.install_btn.Bind(wx.EVT_BUTTON, self.on_install)
        self.log_btn.Bind(wx.EVT_BUTTON, self.on_open_debug_log_folder)
        self.license_btn.Bind(wx.EVT_BUTTON, self.on_view_license)
        self.original_license_btn.Bind(wx.EVT_BUTTON, self.on_view_original_license)
        self.third_party_license_btn.Bind(wx.EVT_BUTTON, self.on_view_third_party_license)
        self.exit_btn.Bind(wx.EVT_BUTTON, self.on_exit)

        self.Centre()

        # Check for mod updates after frame is shown
        wx.CallAfter(self._start_mod_update_check)

    def _start_mod_update_check(self):
        """Start checking for mod updates in a background thread."""
        thread = threading.Thread(target=self._mod_update_check_thread, daemon=True)
        thread.start()

    def _mod_update_check_thread(self):
        """Background thread: fetch latest release and check for updates."""
        tag, assets, body = get_latest_mod_release()
        if tag and assets:
            self.latest_release = (tag, assets, body)
        wx.CallAfter(self._show_mod_update_if_available, tag, body)

    def _show_mod_update_if_available(self, tag, body):
        """On startup, show the latest GitHub release info.

        If no mod is installed yet, show the most recent release notes so the
        user sees what they're about to install. If an older version is
        installed, offer to update to the newer one.
        """
        if not self.game_dir or not tag:
            return

        x64_dir = find_exe_dir(self.game_dir)
        installed_version = get_installed_mod_version(x64_dir)
        if not installed_version:
            # No mod installed yet — show the most recent release message.
            nvda_speak(f"Latest version available: {tag}.")
            msg = f"Latest version available: {tag}\n"
            if body:
                msg += f"\nWhat's new:\n{_clean_release_body(body)}"
            msg += "\n\nClick \"Install Hades Mods\" to install it."
            wx.MessageBox(msg, "Latest Version Available", wx.OK | wx.ICON_INFORMATION, self)
            return

        if not _mod_version_newer(tag, installed_version):
            return  # Already up to date

        msg = f"A new mod version is available: {tag}\nYou currently have: {installed_version}\n"
        if body:
            msg += f"\nChanges:\n{_clean_release_body(body)}"
        msg += "\n\nWould you like to install the update?"

        nvda_speak(f"New mod version available: {tag}. You have {installed_version}.")
        result = wx.MessageBox(msg, "Mod Update Available", wx.YES_NO | wx.ICON_INFORMATION, self)
        if result == wx.YES:
            self.on_install(None)

    def log(self, message):
        """Append a message to the log area (thread-safe)."""
        wx.CallAfter(self._log, message)

    def _log(self, message):
        self.log_text.AppendText(message + "\n")
        nvda_speak(message)

    def on_browse(self, event):
        dlg = wx.DirDialog(self, "Select Hades Game Directory", style=wx.DD_DEFAULT_STYLE)
        if dlg.ShowModal() == wx.ID_OK:
            self.dir_text.SetValue(dlg.GetPath())
        dlg.Destroy()

    def on_install(self, event):
        game_dir = self.dir_text.GetValue().strip()
        if not game_dir:
            self.log("Error: Please select the Hades game directory.")
            return

        x64_dir = find_exe_dir(game_dir)
        if not x64_dir:
            x64_dir = os.path.join(game_dir, "x64")
            if not os.path.isdir(x64_dir):
                self.log("Error: Could not find Hades.exe in the selected folder.")
                self.log("Please select the folder Hades is installed in (e.g. Steam\\steamapps\\common\\Hades).")
                return
            result = wx.MessageBox(
                "Hades.exe was not found in the x64 folder.\nAre you sure this is the correct Hades directory?",
                "Warning", wx.YES_NO | wx.ICON_WARNING, self)
            if result != wx.YES:
                return
        elif os.path.basename(x64_dir).lower() != "x64":
            self.log("No x64 folder found. Installing next to Hades.exe instead.")

        self.game_x64_dir = x64_dir
        self.install_btn.Disable()
        self.log("Starting installation...")
        self.log(f"Target: {x64_dir}")

        # Run install in a thread so the UI doesn't freeze
        thread = threading.Thread(target=self.install, args=(x64_dir,), daemon=True)
        thread.start()

    def install(self, x64_dir):
        """Download files from GitHub release and install."""
        errors = []
        copied = 0
        installer_dir = get_installer_dir()
        installed_tag = None

        # Get release info (use cached if available from update check)
        tag, assets, body = None, None, None
        if self.latest_release:
            tag, assets, body = self.latest_release
        else:
            self.log("Fetching latest release...")
            tag, assets, body = get_latest_mod_release()

        if tag:
            self.log(f"Installing mod version {tag}...")
            installed_tag = tag
        else:
            self.log("Warning: Could not find latest release. Downloading from main branch...")

        try:
            # Check if release has a zip file (new workflow)
            zip_url = assets.get("_zip_url") if assets else None

            if zip_url:
                # Download and extract from zip
                self.log("Downloading mod package...")
                tmp_zip = None
                try:
                    tmp_fd, tmp_zip = tempfile.mkstemp(suffix=".zip")
                    os.close(tmp_fd)
                    urllib.request.urlretrieve(zip_url, tmp_zip)
                    self.log("  Download complete. Extracting files...")

                    with zipfile.ZipFile(tmp_zip, "r") as zf:
                        # Find files inside the zip (may be in a subfolder)
                        zip_contents = zf.namelist()

                        # Extract DLL files to x64 directory
                        for filename in INSTALL_FILES + OLD_SPEECH_FILES:
                            # Find the file in the zip (could be at root or in a subfolder)
                            zip_path = self._find_in_zip(zip_contents, filename)
                            if zip_path:
                                try:
                                    dest = os.path.join(x64_dir, filename)
                                    with zf.open(zip_path) as src, open(dest, "wb") as dst:
                                        dst.write(src.read())
                                    copied += 1
                                    self.log(f"  {filename} installed.")
                                except PermissionError:
                                    msg = f"Permission denied writing {filename}. Is Hades running? Close the game and try again."
                                    errors.append(msg)
                                    self.log(f"  Error: {msg}")
                                except Exception as e:
                                    msg = f"Error installing {filename}: {e}"
                                    errors.append(msg)
                                    self.log(f"  Error: {msg}")
                            elif filename in OLD_SPEECH_FILES:
                                if not errors:
                                    self._remove_old_speech_file(x64_dir, filename)
                            else:
                                msg = f"{filename} not found in zip."
                                errors.append(msg)
                                self.log(f"  Warning: {msg}")

                        # Save readme to installer folder if checked
                        if self.readme_cb.GetValue():
                            zip_path = self._find_in_zip(zip_contents, README_FILE)
                            if zip_path:
                                try:
                                    dest = os.path.join(installer_dir, README_FILE)
                                    with zf.open(zip_path) as src, open(dest, "wb") as dst:
                                        dst.write(src.read())
                                    self.log(f"  Readme saved to {installer_dir}")
                                except Exception as e:
                                    self.log(f"  Error saving readme: {e}")

                        # Save changelog to installer folder if checked
                        if self.changelog_cb.GetValue():
                            zip_path = self._find_in_zip(zip_contents, CHANGELOG_FILE)
                            if zip_path:
                                try:
                                    dest = os.path.join(installer_dir, CHANGELOG_FILE)
                                    with zf.open(zip_path) as src, open(dest, "wb") as dst:
                                        dst.write(src.read())
                                    self.log(f"  Changelog saved to {installer_dir}")
                                except Exception as e:
                                    self.log(f"  Error saving changelog: {e}")

                        # Extract language files to x64/languages/
                        lang_entries = [e for e in zip_contents if "/languages/" in e and e.endswith(".lua")]
                        if lang_entries:
                            lang_dir = os.path.join(x64_dir, "languages")
                            os.makedirs(lang_dir, exist_ok=True)
                            lang_count = 0
                            for entry in lang_entries:
                                fname = entry.rsplit("/", 1)[-1]
                                try:
                                    dest = os.path.join(lang_dir, fname)
                                    with zf.open(entry) as src, open(dest, "wb") as dst:
                                        dst.write(src.read())
                                    lang_count += 1
                                except Exception as e:
                                    self.log(f"  Error installing language file {fname}: {e}")
                            if lang_count > 0:
                                self.log(f"  {lang_count} language files installed.")

                        # Extract subtitle files to x64/subtitles/
                        sub_entries = [e for e in zip_contents if "/subtitles/" in e and e.endswith(".lua")]
                        if sub_entries:
                            sub_dir = os.path.join(x64_dir, "subtitles")
                            os.makedirs(sub_dir, exist_ok=True)
                            sub_count = 0
                            for entry in sub_entries:
                                fname = entry.rsplit("/", 1)[-1]
                                try:
                                    dest = os.path.join(sub_dir, fname)
                                    with zf.open(entry) as src, open(dest, "wb") as dst:
                                        dst.write(src.read())
                                    sub_count += 1
                                except Exception as e:
                                    self.log(f"  Error installing subtitle file {fname}: {e}")
                            if sub_count > 0:
                                self.log(f"  {sub_count} subtitle files installed.")

                        # Extract license files to x64 directory
                        lic_count = 0
                        for lic_file in [LICENSE_FILE, ORIGINAL_LICENSE_FILE, THIRD_PARTY_LICENSE_FILE]:
                            zip_path = self._find_in_zip(zip_contents, lic_file)
                            if zip_path:
                                try:
                                    dest = os.path.join(x64_dir, lic_file)
                                    with zf.open(zip_path) as src, open(dest, "wb") as dst:
                                        dst.write(src.read())
                                    lic_count += 1
                                except Exception as e:
                                    self.log(f"  Error installing {lic_file}: {e}")
                        if lic_count > 0:
                            self.log(f"  {lic_count} license files installed.")

                except urllib.error.URLError as e:
                    msg = f"Failed to download mod package: {e}"
                    errors.append(msg)
                    self.log(f"  Error: {msg}")
                except zipfile.BadZipFile:
                    msg = "Downloaded file is not a valid zip archive."
                    errors.append(msg)
                    self.log(f"  Error: {msg}")
                except Exception as e:
                    msg = f"Error extracting mod package: {e}"
                    errors.append(msg)
                    self.log(f"  Error: {msg}")
                finally:
                    if tmp_zip and os.path.isfile(tmp_zip):
                        try:
                            os.remove(tmp_zip)
                        except Exception:
                            pass
            else:
                # Fallback: download individual files (old workflow or main branch)
                for filename in INSTALL_FILES:
                    try:
                        self.log(f"Downloading {filename}...")
                        dest = os.path.join(x64_dir, filename)
                        if assets and filename in assets:
                            download_url = assets[filename]
                        else:
                            download_url = GITHUB_RAW_BASE + filename
                        urllib.request.urlretrieve(download_url, dest)
                        copied += 1
                        self.log(f"  {filename} installed.")
                    except PermissionError:
                        msg = f"Permission denied writing {filename}. Is Hades running? Close the game and try again."
                        errors.append(msg)
                        self.log(f"  Error: {msg}")
                    except urllib.error.URLError as e:
                        msg = f"Failed to download {filename}: {e}"
                        errors.append(msg)
                        self.log(f"  Error: {msg}")
                    except Exception as e:
                        msg = f"Error installing {filename}: {e}"
                        errors.append(msg)
                        self.log(f"  Error: {msg}")

                # Save readme to installer folder if checked
                if self.readme_cb.GetValue():
                    try:
                        self.log("Saving readme...")
                        dest = os.path.join(installer_dir, README_FILE)
                        if assets and README_FILE in assets:
                            download_url = assets[README_FILE]
                        else:
                            download_url = GITHUB_RAW_BASE + README_FILE
                        urllib.request.urlretrieve(download_url, dest)
                        self.log(f"  Readme saved to {installer_dir}")
                    except Exception as e:
                        msg = f"Failed to save readme: {e}"
                        errors.append(msg)
                        self.log(f"  Error: {msg}")

                # Save changelog to installer folder if checked
                if self.changelog_cb.GetValue():
                    try:
                        self.log("Saving changelog...")
                        dest = os.path.join(installer_dir, CHANGELOG_FILE)
                        if assets and CHANGELOG_FILE in assets:
                            download_url = assets[CHANGELOG_FILE]
                        else:
                            download_url = GITHUB_RAW_BASE + CHANGELOG_FILE
                        urllib.request.urlretrieve(download_url, dest)
                        self.log(f"  Changelog saved to {installer_dir}")
                    except Exception as e:
                        msg = f"Failed to save changelog: {e}"
                        errors.append(msg)
                        self.log(f"  Error: {msg}")

        except Exception as e:
            errors.append(f"Unexpected error: {e}")

        # Clean up the folders our old versions installed in Content/Mods
        # Content is next to the x64 folder, or next to Hades.exe if there is no x64 folder
        game_dir = os.path.dirname(x64_dir) if os.path.basename(x64_dir).lower() == "x64" else x64_dir
        self.log("Checking for old mod files...")
        removed = remove_old_mod_files(game_dir, self.log)
        if removed:
            self.log(f"  Removed old accessibility mod files: {', '.join(removed)}")
            self.log("  They are now built into the mod.")
        else:
            self.log("  No old mod files found.")

        # Update UI on main thread
        def finish():
            self.install_btn.Enable()
            if errors:
                self.log(f"\nInstallation completed with errors. {copied} files installed.")
            else:
                self.log(f"\nInstallation complete! {copied} files installed to {x64_dir}")
                self.installed = True
                self.log_btn.Enable()
                if installed_tag:
                    save_installed_mod_version(x64_dir, installed_tag)
                    self.log(f"Installed version: {installed_tag}")

        wx.CallAfter(finish)

    def _remove_old_speech_file(self, x64_dir, filename):
        """Remove a speech file of an older mod version that the installed one does not use."""
        path = os.path.join(x64_dir, filename)
        if not os.path.isfile(path):
            return
        try:
            os.remove(path)
            self.log(f"  Removed {filename}. The mod no longer needs it.")
        except OSError as e:
            self.log(f"  Could not remove {filename}, which the mod no longer needs: {e}")

    @staticmethod
    def _find_in_zip(zip_contents, filename):
        """Find a file in a zip archive, checking both root and subfolders."""
        filename_lower = filename.lower()
        for entry in zip_contents:
            # Match exact filename at any folder depth
            basename = entry.rsplit("/", 1)[-1] if "/" in entry else entry
            if basename.lower() == filename_lower:
                return entry
        return None

    def on_open_debug_log_folder(self, event):
        if not self.installed:
            self.log("Error: Please install the mods first.")
            return

        logs_dir = os.path.join(self.game_x64_dir, "logs")
        if not os.path.isdir(logs_dir):
            self.log("Debug log folder not found. Run Hades with the mods installed first to generate logs.")
            return

        try:
            os.startfile(logs_dir)
            self.log(f"Opened debug log folder: {logs_dir}")
        except Exception as e:
            self.log(f"Error: Failed to open log folder: {e}")

    def _get_x64_dir(self):
        if self.game_x64_dir:
            return self.game_x64_dir
        game_dir = self.dir_text.GetValue().strip()
        return find_exe_dir(game_dir) if game_dir else ""

    def on_view_license(self, event):
        x64 = self._get_x64_dir()
        if x64:
            path = os.path.join(x64, LICENSE_FILE)
            if os.path.isfile(path):
                os.startfile(path)
                return
        self.log("License file not found. Install the mods first.")

    def on_view_original_license(self, event):
        x64 = self._get_x64_dir()
        if x64:
            path = os.path.join(x64, ORIGINAL_LICENSE_FILE)
            if os.path.isfile(path):
                os.startfile(path)
                return
        self.log("Original license file not found. Install the mods first.")

    def on_view_third_party_license(self, event):
        x64 = self._get_x64_dir()
        if x64:
            path = os.path.join(x64, THIRD_PARTY_LICENSE_FILE)
            if os.path.isfile(path):
                os.startfile(path)
                return
        self.log("Third-party license file not found. Install the mods first.")

    def on_exit(self, event):
        self.Close()


def download_update(download_url, new_version):
    """Download new installer next to the current one.
    Downloads to a temp name, then schedule_self_replace will swap them.
    Returns the path to the downloaded file, or None on failure.
    """
    installer_dir = get_installer_dir()
    # Download to a temp name — the batch script will rename it after the old exe exits
    new_exe_path = os.path.join(installer_dir, "_HadesAccessibilityInstaller_update.exe")

    try:
        urllib.request.urlretrieve(download_url, new_exe_path)
        # Verify the download is a real exe (PE header starts with MZ)
        with open(new_exe_path, "rb") as f:
            header = f.read(2)
        if header != b"MZ":
            os.remove(new_exe_path)
            return None
        return new_exe_path
    except Exception:
        if os.path.isfile(new_exe_path):
            try:
                os.remove(new_exe_path)
            except Exception:
                pass
        return None


def schedule_self_replace(new_exe_path):
    """Schedule replacement of the current exe after the process exits.
    Deletes the old exe, renames the new one to HadesAccessibilityInstaller.exe,
    then cleans up the batch script.
    """
    if not getattr(sys, 'frozen', False):
        return
    import subprocess
    current_exe = sys.executable
    installer_dir = os.path.dirname(current_exe)
    final_name = os.path.join(installer_dir, "HadesAccessibilityInstaller.exe")
    bat_path = os.path.join(installer_dir, "_cleanup.bat")
    try:
        with open(bat_path, "w") as bat:
            bat.write("@echo off\n")
            bat.write("timeout /t 2 /nobreak >nul\n")
            bat.write(f'del /f "{current_exe}"\n')
            bat.write(f'move /y "{new_exe_path}" "{final_name}"\n')
            bat.write(f'del /f "%~f0"\n')
        subprocess.Popen(
            ["cmd.exe", "/c", bat_path],
            creationflags=0x08000000,
            close_fds=True
        )
    except Exception:
        pass


def main():
    app = wx.App()

    # Check for installer updates
    nvda_speak("Checking for installer updates...")
    new_version, download_url = check_for_installer_update()
    if new_version and download_url:
        result = wx.MessageBox(
            f"A new version of the installer is available (v{new_version}).\n"
            f"You are currently running v{INSTALLER_VERSION}.\n\n"
            f"Would you like to download it now?",
            "Installer Update Available",
            wx.YES_NO | wx.ICON_INFORMATION
        )
        if result == wx.YES:
            nvda_speak(f"Downloading installer version {new_version}...")
            new_path = download_update(download_url, new_version)
            if new_path:
                nvda_speak("Download complete.")
                wx.MessageBox(
                    f"Installer v{new_version} has been downloaded.\n\n"
                    f"This installer will now close and be replaced with the new version.",
                    "Update Downloaded",
                    wx.OK | wx.ICON_INFORMATION
                )
                schedule_self_replace(new_path)
                sys.exit(0)
            else:
                wx.MessageBox(
                    "Failed to download the update. Continuing with current version.",
                    "Update Error",
                    wx.OK | wx.ICON_WARNING
                )

    frame = InstallerFrame()
    frame.Show()
    app.MainLoop()


if __name__ == "__main__":
    main()

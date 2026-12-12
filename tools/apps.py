"""Apertura de aplicaciones instaladas y busquedas en el Opera del usuario.

Zero solo sabia abrir tres ejecutables de una allowlist y, para la web, lanzaba
una instancia de Playwright con su propio perfil (sin la sesion del usuario y
detectada como bot por Google). Estos atajos resuelven cualquier programa
instalado (PATH, App Paths, menu Inicio, Microsoft Store y Steam) y abren las
busquedas en el Opera real del usuario.
"""

import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote_plus, unquote, urlparse

from tools.registry import tools_registry


SEARCH_ENGINES = {
    "google": "https://www.google.com/search?q={query}",
    "duckduckgo": "https://duckduckgo.com/?q={query}",
    "bing": "https://www.bing.com/search?q={query}",
    "wikipedia": "https://es.wikipedia.org/w/index.php?search={query}",
    "youtube": "https://www.youtube.com/results?search_query={query}",
    "mercadolibre": "https://listado.mercadolibre.com.co/{query}",
    "steam": "https://store.steampowered.com/search/?term={query}",
    "amazon": "https://www.amazon.com/s?k={query}",
    "netflix": "https://www.netflix.com/search?q={query}",
    "crunchyroll": "https://www.crunchyroll.com/es/search?q={query}",
    "spotify": "https://open.spotify.com/search/{query}",
    "disney": "https://www.disneyplus.com/search?q={query}",
    "primevideo": "https://www.primevideo.com/search/ref=atv_nb_sr?phrase={query}",
    "max": "https://play.max.com/search?q={query}",
    "hbomax": "https://play.max.com/search?q={query}",
}

ENGINE_ALIASES = {
    "opera": "google",
    "operagx": "google",
    "navegador": "google",
    "elnavegador": "google",
    "minavegador": "google",
    "ddg": "duckduckgo",
    "mercadolibre": "mercadolibre",
}

# Sitios cuya busqueda tambien se puede resolver con search_web_data.
_RESULT_SITES = {"google", "duckduckgo", "bing"}
# Dominio usado para pedir evidencia de una busqueda dentro de un sitio concreto.
_SITE_DOMAINS = {
    "wikipedia": "es.wikipedia.org",
    "youtube": "youtube.com",
    "mercadolibre": "mercadolibre.com.co",
    "steam": "store.steampowered.com",
    "amazon": "amazon.com",
    "netflix": "netflix.com",
    "crunchyroll": "crunchyroll.com",
}

# Alias cortos -> nombres que se resuelven con PATH o con los App Paths.
_ALIASES: Dict[str, Tuple[str, ...]] = {
    "calculadora": ("calc.exe",),
    "calc": ("calc.exe",),
    "calculator": ("calc.exe",),
    "bloc de notas": ("notepad.exe",),
    "blocdenotas": ("notepad.exe",),
    "bloc": ("notepad.exe",),
    "notas": ("notepad.exe",),
    "notepad": ("notepad.exe",),
    "explorador": ("explorer.exe",),
    "explorador de archivos": ("explorer.exe",),
    "archivos": ("explorer.exe",),
    "explorer": ("explorer.exe",),
    "paint": ("mspaint.exe",),
    "pintura": ("mspaint.exe",),
    "cmd": ("cmd.exe",),
    "simbolo del sistema": ("cmd.exe",),
    "consola": ("cmd.exe",),
    "powershell": ("powershell.exe",),
    "terminal": ("wt.exe", "powershell.exe"),
    "administrador de tareas": ("taskmgr.exe",),
    "task manager": ("taskmgr.exe",),
    "panel de control": ("control.exe",),
    "configuracion": ("ms-settings:",),
    "ajustes": ("ms-settings:",),
    "settings": ("ms-settings:",),
    "regedit": ("regedit.exe",),
    "editor del registro": ("regedit.exe",),
    "administracion de discos": ("diskmgmt.msc",),
    "servicios": ("services.msc",),
    "administracion de equipos": ("compmgmt.msc",),
    "informacion del sistema": ("msinfo32.exe",),
    "administrador de dispositivos": ("devmgmt.msc",),
    "conexiones de red": ("ncpa.cpl",),
}

_NOISE_WORDS = (
    "uninstall", "desinstalar", "readme", "leeme", "manual", "documentation",
    "documentacion", "localization", "localizacion", "skin", "samples",
    "ejemplos", "website", "sitio web", "license", "licencia", "release notes",
    "notas de la version", "changelog", "help", "ayuda", "support center",
    "unins", "setup", "install", "installer", "update", "updater", "redist",
    "vcredist", "vc redist", "crashpad", "crash report", "crashreport",
    "diagnostic", "diag", "elevate", "migrator", "repair", "notification",
)

_app_paths_cache: Optional[Dict[str, str]] = None
_start_menu_cache: Optional[Dict[str, str]] = None
_start_apps_cache: Optional[Dict[str, str]] = None
_programs_cache: Optional[Dict[str, str]] = None
_voice_catalog_cache: Optional[Dict[str, str]] = None
_start_apps_lock = threading.Lock()
_start_apps_thread: Optional[threading.Thread] = None

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
_TITLE_PATTERN = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def page_title(url: str, timeout: float = 6.0) -> str:
    """Titulo real de una pagina via HTTP simple: no abre navegador ni captcha."""
    try:
        import httpx

        response = httpx.get(
            url,
            headers={"User-Agent": _USER_AGENT},
            timeout=timeout,
            follow_redirects=True,
        )
        match = _TITLE_PATTERN.search(response.text or "")
    except Exception:
        return ""
    if not match:
        return ""
    return " ".join(html.unescape(match.group(1)).split())


def _normalize(text: str) -> str:
    """Minusculas sin tildes ni puntuacion, para comparar nombres."""
    decomposed = unicodedata.normalize("NFD", str(text or ""))
    plain = "".join(c for c in decomposed if unicodedata.category(c) != "Mn").lower()
    plain = re.sub(r"\.(exe|lnk|url|msc|cpl)$", "", plain)
    plain = re.sub(r"[^a-z0-9+]+", " ", plain)
    return " ".join(plain.split())


def _is_noise(key: str) -> bool:
    return any(word in key for word in _NOISE_WORDS)


def _best_match(index: Dict[str, str], key: str) -> Optional[str]:
    if not key:
        return None
    if key in index:
        return index[key]
    if len(key) < 3:
        return None
    prefixed = sorted(
        ((name, value) for name, value in index.items() if name.startswith(key)),
        key=lambda item: len(item[0]),
    )
    if prefixed:
        return prefixed[0][1]
    contained = [value for name, value in index.items() if key in name]
    return contained[0] if len(contained) == 1 else None


def _app_paths_index() -> Dict[str, str]:
    global _app_paths_cache
    if _app_paths_cache is not None:
        return _app_paths_cache

    index: Dict[str, str] = {}
    try:
        import winreg
    except ImportError:
        _app_paths_cache = index
        return index

    subkey = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, subkey) as root:
                total = winreg.QueryInfoKey(root)[0]
                for position in range(total):
                    try:
                        name = winreg.EnumKey(root, position)
                        with winreg.OpenKey(root, name) as entry:
                            value, _ = winreg.QueryValueEx(entry, "")
                    except OSError:
                        continue
                    resolved = Path(os.path.expandvars(str(value)))
                    if resolved.is_file():
                        index.setdefault(_normalize(Path(name).stem), str(resolved))
        except OSError:
            continue

    _app_paths_cache = index
    return index


def _start_menu_dirs() -> List[Path]:
    dirs = []
    for env, suffix in (
        ("APPDATA", "Microsoft/Windows/Start Menu/Programs"),
        ("PROGRAMDATA", "Microsoft/Windows/Start Menu/Programs"),
    ):
        base = os.getenv(env)
        if base:
            dirs.append(Path(base) / suffix)
    return dirs


def _start_menu_index() -> Dict[str, str]:
    global _start_menu_cache
    if _start_menu_cache is not None:
        return _start_menu_cache

    index: Dict[str, str] = {}
    for directory in _start_menu_dirs():
        if not directory.is_dir():
            continue
        try:
            entries = list(directory.rglob("*.lnk")) + list(directory.rglob("*.url"))
        except OSError:
            continue
        for path in entries:
            key = _normalize(path.stem)
            if not key or _is_noise(key) or key in index:
                continue
            index[key] = str(path)

    _start_menu_cache = index
    return index


def _query_start_apps() -> Dict[str, str]:
    """Lee el catalogo del menu Inicio (incluye apps de la Store y de Steam)."""
    if os.name != "nt":
        return {}

    output = Path(tempfile.gettempdir()) / f"zero_start_apps_{os.getpid()}.txt"
    script = (
        "Get-StartApps | ForEach-Object { $_.Name + '|' + $_.AppID } | "
        f"Set-Content -LiteralPath '{output}' -Encoding UTF8"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, timeout=60, check=False,
        )
        lines = output.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except Exception:
        return {}
    finally:
        try:
            output.unlink()
        except OSError:
            pass

    index: Dict[str, str] = {}
    for line in lines:
        name, _, app_id = line.partition("|")
        app_id = app_id.strip()
        key = _normalize(name)
        if not app_id or not key or _is_noise(key) or key in index:
            continue
        if "://" in app_id:
            target = app_id
        else:
            target = f"shell:AppsFolder\\{app_id}"
        index[key] = target
    return index


def _fill_start_apps() -> None:
    global _start_apps_cache, _voice_catalog_cache
    catalog = _query_start_apps()
    with _start_apps_lock:
        _start_apps_cache = catalog
        # El catálogo de voz se reconstruye ya con las apps de la Store.
        _voice_catalog_cache = None


def _load_start_apps_async() -> None:
    """Pide el catálogo del menú Inicio en segundo plano, sin bloquear la interfaz."""
    global _start_apps_thread
    with _start_apps_lock:
        if _start_apps_cache is not None:
            return
        if _start_apps_thread is not None and _start_apps_thread.is_alive():
            return
        thread = threading.Thread(target=_fill_start_apps, name="zero-start-apps", daemon=True)
        _start_apps_thread = thread
    thread.start()


def _start_apps_index(*, blocking: bool = True) -> Dict[str, str]:
    global _start_apps_cache
    with _start_apps_lock:
        cache = _start_apps_cache
    if cache is not None:
        return cache
    if not blocking:
        _load_start_apps_async()
        return {}
    with _start_apps_lock:
        if _start_apps_cache is None:
            _start_apps_cache = _query_start_apps()
        return _start_apps_cache


def _running_opera_executable() -> Optional[Path]:
    """Ejecutable del Opera que ya está abierto (así se reutiliza su sesión)."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        TH32CS_SNAPPROCESS = 0x00000002
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260),
            ]

        kernel32 = ctypes.windll.kernel32
        snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snapshot or snapshot == -1:
            return None
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        found: list[Path] = []
        try:
            alive = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
            while alive:
                if entry.szExeFile.lower().startswith("opera"):
                    handle = kernel32.OpenProcess(
                        PROCESS_QUERY_LIMITED_INFORMATION, False, entry.th32ProcessID,
                    )
                    if handle:
                        buffer = ctypes.create_unicode_buffer(1024)
                        size = wintypes.DWORD(1024)
                        if kernel32.QueryFullProcessImageNameW(
                            handle, 0, buffer, ctypes.byref(size),
                        ):
                            candidate = Path(buffer.value)
                            if candidate.is_file():
                                found.append(candidate)
                        kernel32.CloseHandle(handle)
                alive = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
        finally:
            kernel32.CloseHandle(snapshot)
        return found[0] if found else None
    except Exception:
        return None


def opera_executable() -> Optional[Path]:
    """Ruta del Opera que se debe usar: el que ya está abierto, si existe.

    Abrir el mismo ejecutable que el usuario tiene en marcha añade la pestaña a
    la ventana existente, con su perfil, cookies y sesión.
    """
    configured = os.getenv("ZERO_OPERA_PATH")
    if configured and Path(configured).is_file():
        return Path(configured)

    running = _running_opera_executable()
    if running is not None:
        return running

    roots: List[Path] = []
    local = os.getenv("LOCALAPPDATA")
    if local:
        roots.extend(Path(local) / "Programs" / product for product in ("Opera GX", "Opera"))
    for env in ("PROGRAMFILES", "PROGRAMFILES(X86)"):
        base = os.getenv(env)
        if base:
            roots.extend(Path(base) / product for product in ("Opera GX", "Opera"))

    best: Optional[Path] = None
    best_version: Tuple[int, ...] = ()
    for root in roots:
        candidates = [root / "opera.exe", *root.glob("*/opera.exe")]
        for candidate in candidates:
            if not candidate.is_file():
                continue
            parts = tuple(int(part) for part in candidate.parent.name.split(".") if part.isdigit())
            if parts and parts > best_version:
                best, best_version = candidate, parts
            elif not parts and best is None:
                best = candidate
    return best


def _resolve_executable(name: str) -> Optional[str]:
    if name.endswith(":"):
        return name
    expanded = os.path.expandvars(name)
    if os.path.isabs(expanded) and Path(expanded).is_file():
        return expanded
    for candidate in (expanded, expanded + ".exe"):
        found = shutil.which(candidate)
        if found:
            return found
    return _best_match(_app_paths_index(), _normalize(expanded))


def _steam_game_entries():
    roots = [Path(os.environ.get(key, r"C:\Program Files (x86)")) / "Steam"
             for key in ("ProgramFiles(x86)", "ProgramFiles")]
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                roots.insert(0, Path(winreg.QueryValueEx(key, "SteamPath")[0]))
        except OSError:
            pass
    libraries = set(roots)
    for root in roots:
        catalog = root / "steamapps/libraryfolders.vdf"
        try:
            text = catalog.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        else:
            libraries.update(Path(path.replace("\\\\", "\\")) for path in re.findall(r'"path"\s+"([^"]+)"', text))

    for library in libraries:
        for manifest in (library / "steamapps").glob("appmanifest_*.acf"):
            try:
                text = manifest.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            fields = dict(re.findall(r'^\s*"(appid|name|StateFlags)"\s+"([^"]+)"', text, re.M))
            if (
                fields.get("name")
                and fields.get("appid", "").isdigit()
                and fields.get("StateFlags", "").isdigit()
                and int(fields["StateFlags"]) & 4
            ):
                yield fields["name"], fields["appid"]


def _installed_steam_game(name: str) -> str | None:
    matches = {app_id for title, app_id in _steam_game_entries() if _normalize(title) == name}
    if len(matches) == 1:
        return f"steam://rungameid/{matches.pop()}"
    return None


def installed_voice_names() -> tuple[list[str], list[str]]:
    apps = set(_start_menu_index()) | set(_start_apps_index()) | set(_app_paths_index())
    games = {title for title, _ in _steam_game_entries()}
    game_keys = {_normalize(title) for title in games}
    return sorted(apps - game_keys), sorted(games, key=str.casefold)


def exact_voice_app(name: str, *, steam_only: bool = False) -> str | None:
    key = _normalize(name)
    if len(key) < 2:
        return None
    if _installed_steam_game(key):
        return key
    if not steam_only and (
        key in _start_menu_index() or key in _app_paths_index()
        or key in _start_apps_index(blocking=False)
    ):
        return key
    return None


def _voice_catalog(steam_only: bool = False) -> Dict[str, str]:
    """Nombre normalizado -> nombre normalizado, solo de apps realmente instaladas."""
    global _voice_catalog_cache
    if steam_only:
        return {
            _normalize(title): _normalize(title)
            for title, _ in _steam_game_entries()
            if len(_normalize(title).replace(" ", "")) >= 4
        }
    loading = _start_apps_cache is None
    if _voice_catalog_cache is None or loading:
        names = set(_start_menu_index()) | set(_start_apps_index(blocking=False)) | set(_app_paths_index())
        catalog = {name: name for name in names if len(name.replace(" ", "")) >= 4}
        if loading:
            # Todavía se están leyendo las apps de la Store: no se guarda.
            return catalog
        _voice_catalog_cache = catalog
    return _voice_catalog_cache


def _edit_distance(left: str, right: str, limit: int = 1) -> int:
    """Distancia de Levenshtein con corte: devuelve limit+1 si se pasa."""
    if abs(len(left) - len(right)) > limit:
        return limit + 1
    previous = list(range(len(right) + 1))
    for row, lchar in enumerate(left, 1):
        current = [row]
        for column, rchar in enumerate(right, 1):
            cost = 0 if lchar == rchar else 1
            current.append(min(
                previous[column] + 1, current[column - 1] + 1, previous[column - 1] + cost,
            ))
        if min(current) > limit:
            return limit + 1
        previous = current
    return previous[-1]


def close_voice_app(name: str, *, steam_only: bool = False) -> str | None:
    """App instalada que suena parecido a lo dictado («bloomstreet» -> «blood strike»).

    Solo acepta coincidencias claras: exactas, de prefijo único, una palabra
    distintiva del nombre («filmora») o una primera palabra casi igual
    («jalo» -> «halo the master chief collection»).
    """
    from difflib import SequenceMatcher

    from core.voice_intent import _skeleton

    key = _normalize(name)
    compact = key.replace(" ", "")
    if len(compact) < 4:
        return None
    catalog = _voice_catalog(steam_only)
    if key in catalog:
        return key
    compact_index = {candidate.replace(" ", ""): candidate for candidate in catalog.values()}
    if compact in compact_index:
        return compact_index[compact]

    tokens = key.split()
    if len(tokens) == 1:
        # «abre filmora» -> «wondershare filmora 14»
        contained = [candidate for candidate in catalog if tokens[0] in candidate.split()]
        if len(contained) == 1:
            return contained[0]
        # «abre jalo» -> «halo ...» (la h muda y la j se confunden al dictar)
        if len(tokens[0]) >= 4:
            near = [
                candidate for candidate in catalog
                if len(candidate.split()[0]) >= 4
                and _edit_distance(tokens[0], candidate.split()[0]) <= 1
            ]
            if len(near) == 1:
                return near[0]
    elif len(tokens) >= 2:
        # «abre filmora 14» / «abre master chief»: todas las palabras del nombre.
        subset = [candidate for candidate in catalog if set(tokens) <= set(candidate.split())]
        if len(subset) == 1:
            return subset[0]

    prefixed = [candidate for candidate in catalog if candidate.startswith(key + " ")]
    if prefixed:
        return prefixed[0] if len(prefixed) == 1 else None

    scored = []
    heard_skeleton = _skeleton(key)
    for candidate in catalog:
        candidate_compact = candidate.replace(" ", "")
        # Nombres de longitud muy distinta no son el mismo («ventana en mi casa»).
        if abs(len(compact) - len(candidate_compact)) > max(3, int(0.4 * len(candidate_compact))):
            continue
        candidate_skeleton = _skeleton(candidate)
        # En frases cortas la primera consonante debe coincidir: evita
        # «en mi casa» -> «msaccess». En frases largas ya basta el parecido.
        if (len(compact) < 12 and heard_skeleton and candidate_skeleton
                and heard_skeleton[0] != candidate_skeleton[0]
                and compact[0] != candidate_compact[0]):
            continue
        direct = SequenceMatcher(None, compact, candidate_compact).ratio()
        score = direct
        if len(heard_skeleton) >= 3 and len(candidate_skeleton) >= 4:
            if abs(len(heard_skeleton) - len(candidate_skeleton)) <= 2:
                score = max(score, SequenceMatcher(None, heard_skeleton, candidate_skeleton).ratio())
        scored.append((score, candidate))
    if not scored:
        return None
    scored.sort(reverse=True)
    best = scored[0]
    second = scored[1] if len(scored) > 1 else (0.0, "")
    # Un nombre de una sola palabra exige más parecido: «discovery» no es Discord.
    required = 0.72 if " " in best[1] else 0.85
    if best[0] >= required and best[0] - second[0] >= 0.05:
        return best[1]
    return None


def warm_voice_indexes() -> None:
    """Prepara los índices de apps en segundo plano (evita la primera espera)."""
    _load_start_apps_async()
    try:
        _voice_catalog()
        _programs_index()
    except Exception:
        pass


def _menu_via(path: str) -> str:
    """Steam si el acceso directo del menú Inicio apunta a un juego de Steam."""
    shortcut = Path(path)
    if shortcut.suffix.lower() == ".url":
        text = ""
        for encoding in ("utf-8", "latin-1"):
            try:
                text = shortcut.read_text(encoding=encoding, errors="replace")
                break
            except OSError:
                return "menu inicio"
        if re.search(r"^URL=steam://", text, re.IGNORECASE | re.MULTILINE):
            return "Steam"
        return "menu inicio"
    if shortcut.suffix.lower() == ".lnk" and os.name == "nt":
        try:
            import win32com.client

            shell = win32com.client.Dispatch("WScript.Shell")
            link = shell.CreateShortcut(str(shortcut))
            target = Path(str(link.TargetPath or "")).name.lower()
            if target == "steam.exe" and "-applaunch" in str(link.Arguments or ""):
                return "Steam"
        except Exception:
            pass
    return "menu inicio"


def _installed_epic_game(name: str) -> str | None:
    program_data = os.environ.get("ProgramData")
    matches = set()
    manifests = Path(program_data) / "Epic/EpicGamesLauncher/Data/Manifests" if program_data else None
    for manifest in manifests.glob("*.item") if manifests is not None else ():
        try:
            data = json.loads(manifest.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or data.get("bIsIncompleteInstall"):
            continue
        if _normalize(data.get("DisplayName", "")) != name:
            continue
        location = data.get("InstallLocation")
        executable = data.get("LaunchExecutable")
        if not location or not executable or not (Path(location) / executable).is_file():
            continue
        identifiers = [data.get(field) for field in ("CatalogNamespace", "CatalogItemId", "AppName")]
        if all(isinstance(value, str) and value for value in identifiers):
            matches.add(quote_plus(":".join(identifiers)))

    if len(matches) == 1:
        return f"com.epicgames.launcher://apps/{matches.pop()}?action=launch&silent=true"
    if matches:
        return None
    registered = _registered_epic_game(name)
    if registered or name != "fortnite" or os.name != "nt":
        return registered
    return _fortnite_desktop_uri()


def _fortnite_desktop_uri() -> str | None:
    """Recupera el enlace de Epic creado en el escritorio para Fortnite."""
    from win32com.shell import shell, shellcon

    try:
        desktop = Path(shell.SHGetFolderPath(0, shellcon.CSIDL_DESKTOPDIRECTORY, None, 0))
    except OSError:
        desktop = _user_folder("Desktop")

    matches = set()
    for shortcut in desktop.rglob("Fortnite.url"):
        try:
            body = shortcut.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        match = re.search(
            r"^URL=com\.epicgames\.launcher://apps/([\w:%.-]+)\?action=launch(?:&silent=true)?\r?$",
            body, re.I | re.M,
        )
        if match:
            identifier = unquote(match[1])
            if re.fullmatch(r"[\w.-]+:[\w.-]+:Fortnite", identifier, re.I):
                matches.add(identifier)
    if len(matches) == 1:
        return f"com.epicgames.launcher://apps/{quote_plus(matches.pop())}?action=launch&silent=true"
    return None


def _registered_epic_game(name: str) -> str | None:
    if os.name != "nt":
        return None

    import winreg

    # Las instalaciones recientes de Epic pueden registrar el juego por usuario.
    registration = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\EpicGames-{name}"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, registration) as game:
            display, _ = winreg.QueryValueEx(game, "DisplayName")
            location, _ = winreg.QueryValueEx(game, "InstallLocation")
            icon, _ = winreg.QueryValueEx(game, "DisplayIcon")
            uninstall, _ = winreg.QueryValueEx(game, "UninstallString")
    except OSError:
        return None

    icon_path, _, icon_index = icon.rpartition(",")
    executable = Path((icon_path if icon_index.lstrip("-").isdigit() else icon).strip(' "'))
    if (_normalize(display) != name or not location or executable.suffix.lower() != ".exe"
            or not executable.is_relative_to(Path(location)) or not executable.is_file()):
        return None
    match = re.search(r'"com\.epicgames\.launcher://apps/([\w:%.-]+)\?action=uninstall"', uninstall, re.I)
    if match:
        # Solo se reutiliza el identificador. El comando de desinstalación nunca se ejecuta.
        return f"com.epicgames.launcher://apps/{match[1]}?action=launch&silent=true"
    return None


def _user_folder(child: str) -> Path:
    home = Path(os.getenv("USERPROFILE") or Path.home())
    candidate = home / child
    if candidate.is_dir():
        return candidate
    onedrive = os.getenv("OneDrive") or os.getenv("OneDriveConsumer") or os.getenv("OneDriveCommercial")
    if onedrive and child in {"Documents", "Pictures", "Desktop", "Music", "Videos"}:
        alternative = Path(onedrive) / child
        if alternative.is_dir():
            return alternative
    return candidate


def _downloads_folder() -> Path:
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders",
        ) as key:
            value, _ = winreg.QueryValueEx(
                key, "{374DE290-123F-4565-9164-39C4925E467B}",
            )
        redirected = Path(os.path.expandvars(value))
        if redirected.is_dir():
            return redirected
    except OSError:
        pass
    return _user_folder("Downloads")


_FOLDER_ALIASES = {
    "descargas": ("downloads",), "downloads": ("downloads",),
    "documentos": ("documents",), "documents": ("documents",),
    "escritorio": ("desktop",), "desktop": ("desktop",),
    "imagenes": ("pictures",), "fotos": ("pictures",), "pictures": ("pictures",),
    "musica": ("music",), "music": ("music",),
    "videos": ("videos",), "peliculas": ("videos",), "videos folder": ("videos",),
    "capturas": ("_screenshots",), "capturas de pantalla": ("_screenshots",),
    "screenshots": ("_screenshots",),
    "onedrive": ("_onedrive",),
    "inicio": ("_home",), "usuario": ("_home",), "carpeta personal": ("_home",),
    "home": ("_home",),
}
_SHELL_FOLDERS = {
    "papelera": "shell:RecycleBinFolder", "papelera de reciclaje": "shell:RecycleBinFolder",
    "recycle bin": "shell:RecycleBinFolder", "recycle": "shell:RecycleBinFolder",
    "mi pc": "shell:MyComputerFolder", "equipo": "shell:MyComputerFolder",
    "this pc": "shell:MyComputerFolder",
}


def _folder_catalog() -> Dict[str, Path]:
    catalog: Dict[str, Path] = {}
    for alias, (kind,) in _FOLDER_ALIASES.items():
        if kind == "_home":
            catalog[alias] = Path(os.getenv("USERPROFILE") or Path.home())
        elif kind == "_onedrive":
            base = os.getenv("OneDrive") or os.getenv("OneDriveConsumer")
            if base:
                catalog[alias] = Path(base)
        elif kind == "_screenshots":
            catalog[alias] = _user_folder("Pictures") / "Screenshots"
        elif kind == "downloads":
            catalog[alias] = _downloads_folder()
        else:
            catalog[alias] = _user_folder(kind.capitalize())
    return catalog


def resolve_folder(name: str, *, loose: bool = False) -> Optional[str]:
    """Ruta de una carpeta conocida («descargas») o de una ruta existente.

    Por defecto no adivina carpetas arbitrarias por nombre: así «abre
    minecraft» no acaba abriendo una carpeta llamada Minecraft. Para buscar
    entre las carpetas del usuario hay que decirlo («abre la carpeta X») o
    pasar loose=True.
    """
    raw = (name or "").strip().strip('"').strip("'")
    if not raw:
        return None
    explicit = bool(re.search(r"\b(?:carpeta|directorio|folder)\b", raw, re.IGNORECASE))
    cleaned = re.sub(
        r"^(?:la|el|mi|mis|una?)\s+(?:carpeta|directorio)\s+(?:de\s+|del\s+)?",
        "", raw, flags=re.IGNORECASE,
    )
    key = _normalize(cleaned) or _normalize(raw)
    if key in _SHELL_FOLDERS:
        return _SHELL_FOLDERS[key]

    catalog = _folder_catalog()
    if key in catalog and catalog[key].is_dir():
        return str(catalog[key])

    direct = Path(os.path.expandvars(raw))
    if direct.is_dir():
        return str(direct)

    if not (loose or explicit):
        return None

    pool: Dict[str, Path] = {}
    bases = [
        Path(os.getenv("USERPROFILE") or Path.home()),
        _user_folder("Desktop"),
        _user_folder("Documents"),
        _downloads_folder(),
    ]
    onedrive = os.getenv("OneDrive") or os.getenv("OneDriveConsumer")
    if onedrive:
        bases.append(Path(onedrive))
    for base in bases:
        if not base.is_dir():
            continue
        try:
            children = list(base.iterdir())
        except OSError:
            continue
        for child in children:
            if child.is_dir() and not child.name.startswith((".", "$")):
                pool.setdefault(_normalize(child.name), child)
    if key in pool:
        return str(pool[key])
    if len(key) >= 3:
        prefixed = sorted((item for item in pool if item.startswith(key)), key=len)
        if prefixed:
            return str(pool[prefixed[0]])
        contained = [value for item, value in pool.items() if key in item]
        if len(contained) == 1:
            return str(contained[0])
    return None


def _program_roots() -> List[Path]:
    roots: List[Path] = []
    local = os.getenv("LOCALAPPDATA")
    if local:
        roots.append(Path(local) / "Programs")
    for env in ("PROGRAMFILES", "PROGRAMFILES(X86)"):
        base = os.getenv(env)
        if base:
            roots.append(Path(base))
    return [root for root in roots if root.is_dir()]


def _programs_index() -> Dict[str, str]:
    """Ejecutables instalados sin entrada en Inicio (portables, lanzadores)."""
    global _programs_cache
    if _programs_cache is not None:
        return _programs_cache

    index: Dict[str, str] = {}
    heavy = {"steam", "steamapps", "windowsapps", "temp", "cache", "installer", "installers", "uninstall"}
    for root in _program_roots():
        base_depth = len(root.parts)
        for dirpath, dirnames, filenames in os.walk(root):
            depth = len(Path(dirpath).parts) - base_depth
            dirnames[:] = [
                name for name in dirnames
                if depth < 4 and name.lower() not in heavy and not name.startswith(("$", "."))
            ]
            for filename in filenames:
                if not filename.lower().endswith(".exe"):
                    continue
                key = _normalize(Path(filename).stem)
                if len(key) < 4 or _is_noise(key) or key in index:
                    continue
                folder_key = _normalize(dirpath)
                if any(word in folder_key for word in ("install", "setup", "redist", "update")):
                    continue
                index[key] = os.path.join(dirpath, filename)
    _programs_cache = index
    return index


def _resolve_target(name: str) -> Tuple[str, str]:
    raw = (name or "").strip().strip('"').strip("'")
    if not raw:
        raise ValueError("Indica el nombre de la aplicacion a abrir.")

    direct = Path(os.path.expandvars(raw))
    if direct.is_file():
        return str(direct), "ruta"

    key = _normalize(raw)
    if not key:
        raise ValueError(f"No entendi el nombre de la aplicacion '{name}'.")

    for candidate in _ALIASES.get(key, ()):
        resolved = _resolve_executable(candidate)
        if resolved:
            return resolved, "alias"

    folder = resolve_folder(raw)
    if folder:
        return folder, "carpeta"

    game = _installed_steam_game(key)
    if game:
        return game, "Steam"

    game = _installed_epic_game(key)
    if game:
        return game, "Epic Games"

    resolved = _resolve_executable(raw)
    if resolved:
        return resolved, "ejecutable"

    start_menu = _start_menu_index()
    start_apps = _start_apps_index()
    if key in start_menu:
        return start_menu[key], _menu_via(start_menu[key])
    if key in start_apps:
        return start_apps[key], "catalogo de inicio"

    for entries, source in ((lambda: start_menu, "menu inicio"), (lambda: start_apps, "catalogo de inicio"),
                            (_programs_index, "programas")):
        match = _best_match(entries(), key)
        if match:
            return match, _menu_via(match) if source == "menu inicio" else source

    head = key.split(" ")[0]
    suggestions = sorted(
        {
            " ".join(label.split())
            for source in (_start_menu_index(), _start_apps_index(), _programs_index())
            for label in source
            if head in label
        }
    )[:8]
    hint = f" Parecidos: {', '.join(suggestions)}." if suggestions else ""
    raise ValueError(f"No encontre ninguna aplicacion instalada llamada '{name}'.{hint}")


LAUNCHER_PROCESSES = {
    "steam", "steamwebhelper", "steamservice", "gameoverlayui", "epicgameslauncher",
    "eosoverlayrenderer", "battle.net", "galaxyclient", "riotclientux",
}
FORTNITE_CLIENT = "fortniteclient-win64-shipping"
FORTNITE_STARTUP = ("fortnitebootstrapper", "fortnitelauncher", f"{FORTNITE_CLIENT}_eac_eos")


def _steam_game_processes() -> set[str]:
    """Ejecutables en marcha desde steamapps\\common (para verificar juegos)."""
    if os.name != "nt":
        return set()
    import ctypes
    from ctypes import wintypes
    from pathlib import Path

    TH32CS_SNAPPROCESS = 0x00000002
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == -1:
        return set()
    entry = PROCESSENTRY32W()
    entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
    found: set[str] = set()
    try:
        alive = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while alive:
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, entry.th32ProcessID)
            if handle:
                path = ctypes.create_unicode_buffer(1024)
                size = wintypes.DWORD(1024)
                if kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
                    if "steamapps\\common" in path.value.lower():
                        found.add(Path(path.value).stem.lower())
                kernel32.CloseHandle(handle)
            alive = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return found


def _launch(target: str) -> None:
    if os.name == "nt":
        os.startfile(target)  # type: ignore[attr-defined]
        return
    subprocess.Popen([target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _window_key(title: str) -> tuple[str, set[str]]:
    compact = re.sub(r"[^a-z0-9]", "", _normalize(title))
    # Las versiones («14») no aparecen siempre en el título de la ventana.
    words = {word for word in _normalize(title).split() if len(word) >= 3 and not word.isdigit()}
    return compact, words


def _window_matches(title: str, wanted: list[tuple[str, set[str]]]) -> bool:
    """«Blood Stroke» vs «BloodStrike»: se compara sin espacios ni signos."""
    observed = _normalize(title)
    if observed.startswith("steam"):
        return False
    compact = re.sub(r"[^a-z0-9]", "", observed)
    tokens = set(observed.split())
    for needle, words in wanted:
        if needle and needle in compact:
            return True
        if words and words <= tokens:
            return True
    return False


def _verify_launch(titles, via: str, before_games: set[str], timeout: float) -> Dict[str, Any] | None:
    """Busca la ventana real de la app (ignorando los lanzadores de tienda)."""
    from tools.windows_control import window_entries

    wanted = [_window_key(title) for title in titles if len(title) >= 3]
    discord = wanted == [_window_key("discord")]
    fortnite = wanted == [_window_key("fortnite")]
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for entry in window_entries():
            if entry.get("process") in LAUNCHER_PROCESSES:
                continue
            if fortnite:
                if entry.get("process") == FORTNITE_CLIENT:
                    return {"window_title": entry["title"]}
            elif discord:
                title = entry["title"].casefold()
                if entry.get("process") == "discord" and (title == "discord" or title.endswith(" - discord")):
                    return {"window_title": entry["title"]}
            elif _window_matches(entry["title"], wanted):
                return {"window_title": entry["title"]}
        if via == "Steam":
            started = _steam_game_processes() - before_games
            if started:
                return {"process": sorted(started)[0]}
        time.sleep(0.3)
    return None


@tools_registry.register(
    name="open_application",
    description=(
        "Abre cualquier aplicacion instalada en Windows por su nombre, incluso si no "
        "esta en la allowlist (menu Inicio, App Paths, Microsoft Store o Steam)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "app": {
                "type": "string",
                "description": "Nombre de la aplicacion, por ejemplo 'steam', 'discord' o 'calculadora'.",
            }
        },
        "required": ["app"],
    },
)
def open_application(app: str) -> Dict[str, Any]:
    key = _normalize(app)
    if key == "fortnite" and os.name == "nt":
        processes = subprocess.run(
            ["tasklist.exe", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, errors="replace",
            check=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW,
        ).stdout.casefold()
        if f'"{FORTNITE_CLIENT}.exe",' in processes:
            return {"status": "already_running", "app": "Fortnite", "via": "Windows"}
        if any(f'"{name}.exe",' in processes for name in FORTNITE_STARTUP):
            return {"status": "launching", "app": "Fortnite", "via": "Windows"}
    target, via = _resolve_target(app)
    before_games = _steam_game_processes() if via == "Steam" else set()
    _launch(target)
    result = {"status": "started", "app": app.strip(), "resolved": target, "via": via}
    aliases = {
        "calc": ("calculadora", "calculator"), "calculadora": ("calculadora", "calculator"),
        "bloc de notas": ("bloc de notas", "notepad"), "notepad": ("bloc de notas", "notepad"),
        "minecraft": ("minecraft",), "minecraft launcher": ("minecraft",),
    }
    titles = aliases.get(key, (key,) if via in {"Steam", "Epic Games", "menu inicio", "catalogo de inicio"} else ())
    if (titles or via == "Steam") and os.name == "nt":
        # Steam/Epic tardan en levantar (a veces arrancan Steam primero).
        if via in {"Steam", "Epic Games"} or key in {"minecraft", "minecraft launcher"}:
            timeout = 40
        elif via in {"menu inicio", "catalogo de inicio"}:
            # Editores y apps pesadas (Filmora) tardan en mostrar su ventana.
            timeout = 14
        else:
            timeout = 4
        found = _verify_launch(titles, via, before_games, timeout)
        if found:
            return {**result, **found}
    return result


@tools_registry.register(
    name="open_folder",
    description=(
        "Abre una carpeta en el Explorador: alias en español ('descargas', 'documentos', "
        "'escritorio', 'imagenes', 'musica', 'videos') o una ruta existente."
    ),
    parameters={
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Alias de carpeta o ruta, por ejemplo 'descargas' o 'C:\\Trabajo'.",
            }
        },
        "required": ["path"],
    },
)
def open_folder(path: str) -> Dict[str, Any]:
    resolved = resolve_folder(path)
    if not resolved:
        raise ValueError(f"No encontré la carpeta '{path}'.")
    _launch(resolved)
    return {"status": "opened", "folder": str(path).strip(), "resolved": resolved}


@tools_registry.register(
    name="open_in_opera",
    description=(
        "Abre una URL en el Opera del usuario, con su perfil y su sesion real "
        "(no en la instancia automatizada de Playwright, que sufre captchas)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "url": {"type": "string"},
            "read_title": {
                "type": "boolean",
                "description": "Lee el titulo real de la pagina para verificar la apertura.",
            },
        },
        "required": ["url"],
    },
)
def open_in_opera(url: str, read_title: bool = False) -> Dict[str, Any]:
    raw = (url or "").strip()
    if raw and not re.match(r"^[a-zA-Z][\w+.-]*://", raw):
        raw = "https://" + raw
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Solo se permiten URLs HTTP(S) validas.")

    target = parsed.geturl()
    opera = opera_executable()
    if opera is None:
        import webbrowser

        webbrowser.open(target, new=2)
        result: Dict[str, Any] = {"status": "opened", "url": target, "browser": "navegador predeterminado"}
    else:
        subprocess.Popen(
            [str(opera), target],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd=str(opera.parent),
        )
        result = {"status": "opened", "url": target, "browser": "Opera"}

    if read_title:
        title = page_title(target)
        if title:
            result["title"] = title
    return result


def search_url(site: str, query: str) -> Tuple[str, str]:
    """Devuelve (sitio normalizado, URL de busqueda)."""
    key = re.sub(r"[^a-z]", "", _normalize(site)) or "google"
    key = ENGINE_ALIASES.get(key, key)
    if key.startswith("disney"):
        key = "disney"
    if key.startswith("primevideo") or key.startswith("prime"):
        key = "primevideo"
    if key.startswith("hbo"):
        key = "hbomax"
    if key not in SEARCH_ENGINES:
        key = "google"
    return key, SEARCH_ENGINES[key].format(query=quote_plus(query))


def _opera_titles() -> List[str]:
    try:
        from tools.windows_control import window_titles

        return [title for title in window_titles() if "opera" in _normalize(title)]
    except Exception:
        return []


def _wait_new_opera_title(before: List[str], query: str, timeout: float = 3.5) -> str:
    """Titulo de la pestaña nueva de Opera (o de la que coincide con la busqueda)."""
    wanted = _normalize(query)
    tokens = [token for token in wanted.split(" ") if len(token) > 2][:3]
    deadline = time.time() + timeout
    first_new = ""
    while time.time() < deadline:
        current = _opera_titles()
        new = [title for title in current if title not in before]
        for title in new:
            plain = _normalize(title)
            if tokens and all(token in plain for token in tokens):
                return title
        if new and not first_new:
            # Aparecio una pestaña nueva: alcanza como evidencia; se da un
            # margen corto por si el titulo real con la busqueda llega despues.
            first_new = new[0]
            deadline = min(deadline, time.time() + 1.2)
        time.sleep(0.35)
    if first_new:
        return first_new
    for title in _opera_titles():
        plain = _normalize(title)
        if tokens and all(token in plain for token in tokens):
            return title
    return ""


@tools_registry.register(
    name="search_in_opera",
    description=(
        "Busca un texto en Internet abriendo la busqueda en el Opera real del usuario "
        "y devuelve ademas los resultados encontrados."
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "site": {
                "type": "string",
                "enum": sorted(SEARCH_ENGINES),
                "description": "Motor o sitio donde buscar. Por defecto google.",
            },
            "profile": {
                "type": "string",
                "description": "Perfil de la plataforma donde buscar (ej. 'Messi' en Netflix).",
            },
        },
        "required": ["query"],
    },
)
def search_in_opera(query: str, site: str = "google", profile: str = "") -> Dict[str, Any]:
    text = (query or "").strip().strip('"').strip("'")
    if not text:
        raise ValueError("La busqueda necesita un texto.")

    key, url = search_url(site, text)
    before = _opera_titles()
    opened = open_in_opera(url)
    result: Dict[str, Any] = {
        **opened,
        "query": text,
        "site": key,
        "url": url,
        "results": [],
    }
    if profile.strip():
        result["profile"] = profile.strip()
        result["profile_note"] = (
            "La busqueda se abrio en el perfil que Netflix tenga activo; "
            "los perfiles no se pueden elegir por URL."
        )
    if key in _RESULT_SITES or key in _SITE_DOMAINS:
        domain = _SITE_DOMAINS.get(key)
        try:
            from tools.web_search import search_web_data

            result["results"] = search_web_data(
                f"{text} site:{domain}" if domain else text, 5
            ).get("results", [])
        except Exception:
            result["results"] = []

    if not result["results"]:
        # Sin fragmentos: la pestaña nueva de Opera confirma la apertura; si no
        # aparece, se intenta el titulo por HTTP.
        title = _wait_new_opera_title(before, text) or page_title(url, timeout=4.0)
        if title:
            result["title"] = title
    return result

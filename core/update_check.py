"""Comprueba si el repositorio de Zero tiene cambios nuevos en el remoto."""

from __future__ import annotations

import subprocess
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _git(base_dir: Path, *args, timeout=25) -> tuple[int, str]:
    result = subprocess.run(
        ["git", "--no-pager", *args], cwd=str(base_dir), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout, creationflags=NO_WINDOW,
    )
    return result.returncode, (result.stdout or result.stderr).strip()


def _upstream(base_dir: Path) -> str:
    code, name = _git(base_dir, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}", timeout=10)
    return name if code == 0 and name else "origin/main"


def check(base_dir=None, *, fetch=True, timeout=45) -> dict:
    """Devuelve el estado de la copia local frente al remoto; nunca lanza."""
    base = Path(base_dir or BASE_DIR)
    info = {"state": "sin-git", "behind": 0, "ahead": 0, "branch": "", "dirty": False,
            "commits": [], "detail": ""}
    try:
        code, branch = _git(base, "rev-parse", "--abbrev-ref", "HEAD", timeout=10)
        if code != 0:
            info["detail"] = branch or "no hay repositorio git"
            return info
        info["branch"] = branch
        code, dirty = _git(base, "status", "--porcelain", timeout=15)
        info["dirty"] = code == 0 and bool(dirty)
        upstream = _upstream(base)
        if fetch:
            code, error = _git(base, "fetch", "--quiet", upstream.split("/")[0], timeout=timeout)
            if code != 0:
                info.update(state="sin-red", detail=error.splitlines()[-1] if error else "sin conexión")
                return info
        code, counts = _git(base, "rev-list", "--left-right", "--count", f"HEAD...{upstream}", timeout=15)
        if code != 0:
            info.update(state="sin-red", detail=counts or f"no encuentro {upstream}")
            return info
        # --left-right --count HEAD...upstream → izquierda: solo en HEAD (adelante),
        # derecha: solo en el remoto (atrás).
        ahead, behind = (int(value) for value in counts.split())
        info.update(behind=behind, ahead=ahead, state="nuevos" if behind else "al-dia")
        if behind:
            code, log = _git(base, "log", "--oneline", "--no-decorate", f"HEAD..{upstream}",
                             "--max-count=12", timeout=15)
            info["commits"] = [line for line in log.splitlines() if line.strip()] if code == 0 else []
        info["detail"] = upstream
        return info
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        info.update(state="error", detail=f"{type(exc).__name__}: {exc}")
        return info


def apply(base_dir=None, *, timeout=60) -> tuple[bool, str]:
    """Trae los cambios nuevos solo si la copia local no tiene cambios propios."""
    base = Path(base_dir or BASE_DIR)
    try:
        code, dirty = _git(base, "status", "--porcelain", timeout=15)
        if code != 0:
            return False, dirty or "no hay repositorio git"
        if dirty:
            return False, "Tienes cambios sin confirmar: no se actualiza solo."
        upstream = _upstream(base)
        code, output = _git(base, "merge", "--ff-only", upstream, timeout=timeout)
        if code != 0:
            return False, output.splitlines()[-1] if output else "no pude actualizar"
        return True, output.splitlines()[-1] if output else "actualizado"
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"{type(exc).__name__}: {exc}"

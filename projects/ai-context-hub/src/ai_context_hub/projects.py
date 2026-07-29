from __future__ import annotations

import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from .models import ProjectIdentity


NON_SLUG_RE = re.compile(r"[^a-z0-9]+")


def normalize_alias(value: str) -> str:
    value = value.replace("\\", "-").replace("/", "-").replace(":", "-").lower()
    return NON_SLUG_RE.sub("-", value).strip("-")


def remote_name(remote: str) -> str:
    value = remote.strip().rstrip("/")
    if not value:
        return ""
    if value.startswith("git@") and ":" in value:
        value = value.split(":", 1)[1]
    else:
        parsed = urlsplit(value)
        if parsed.scheme:
            value = parsed.path
    return Path(value.removesuffix(".git")).name


class ProjectResolver:
    def __init__(self, repo_roots: list[Path] | None = None) -> None:
        self._projects: dict[str, ProjectIdentity] = {}
        self._alias_to_key: dict[str, str] = {}
        self._root_to_key: dict[str, str] = {}
        self._git_cache: dict[str, tuple[Path, str]] = {}
        for root in repo_roots or []:
            self.register_root(root)

    @property
    def projects(self) -> list[ProjectIdentity]:
        return sorted(self._projects.values(), key=lambda item: item.name.lower())

    def register_root(self, root: Path, remote: str | None = None) -> ProjectIdentity:
        resolved = root.expanduser().resolve()
        git_root, detected_remote = self._git_identity(resolved)
        resolved = git_root
        remote = remote if remote is not None else detected_remote
        name = remote_name(remote) or resolved.name or "unknown-project"
        key = normalize_alias(name) or "unknown-project"
        aliases = {
            key,
            normalize_alias(name),
            normalize_alias(str(resolved)),
            normalize_alias(resolved.name),
        }
        if remote:
            aliases.add(normalize_alias(remote.removesuffix(".git")))
        project = self._projects.get(key)
        if project is None:
            project = ProjectIdentity(key=key, name=name, root=str(resolved), remote=remote or "")
            self._projects[key] = project
        elif not project.root:
            project.root = str(resolved)
        project.aliases.update(alias for alias in aliases if alias)
        self._root_to_key[str(resolved).lower()] = key
        for alias in project.aliases:
            self._alias_to_key.setdefault(alias, key)
        return project

    def resolve_path(self, path_value: str | Path | None) -> ProjectIdentity:
        if not path_value:
            return self.resolve_slug("unknown-project")
        path = Path(path_value).expanduser()
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path.absolute()

        best: tuple[int, ProjectIdentity] | None = None
        lower = str(resolved).lower()
        for root_value, key in self._root_to_key.items():
            if lower == root_value or lower.startswith(root_value + str(Path("/"))):
                candidate = (len(root_value), self._projects[key])
                if best is None or candidate[0] > best[0]:
                    best = candidate
        if best:
            return best[1]
        if resolved.exists():
            return self.register_root(resolved)
        return self.resolve_slug(resolved.name or str(resolved))

    def resolve_slug(self, slug: str) -> ProjectIdentity:
        alias = normalize_alias(slug) or "unknown-project"
        key = self._alias_to_key.get(alias)
        if key:
            return self._projects[key]

        suffix_matches = [
            project
            for project in self._projects.values()
            if alias.endswith(f"-{normalize_alias(project.name)}")
        ]
        if len(suffix_matches) == 1:
            project = suffix_matches[0]
            project.aliases.add(alias)
            self._alias_to_key[alias] = project.key
            return project

        name = slug or "unknown-project"
        project = ProjectIdentity(key=alias, name=name, aliases={alias})
        self._projects[alias] = project
        self._alias_to_key[alias] = alias
        return project

    def _git_identity(self, path: Path) -> tuple[Path, str]:
        cache_key = str(path).lower()
        if cache_key in self._git_cache:
            return self._git_cache[cache_key]
        root = path
        remote = ""
        try:
            result = subprocess.run(
                ["git", "-C", str(path), "rev-parse", "--show-toplevel"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            if result.returncode == 0 and result.stdout.strip():
                root = Path(result.stdout.strip()).resolve()
                remote_result = subprocess.run(
                    ["git", "-C", str(root), "config", "--get", "remote.origin.url"],
                    capture_output=True,
                    text=True,
                    timeout=2,
                    check=False,
                )
                if remote_result.returncode == 0:
                    remote = remote_result.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
        self._git_cache[cache_key] = (root, remote)
        return root, remote

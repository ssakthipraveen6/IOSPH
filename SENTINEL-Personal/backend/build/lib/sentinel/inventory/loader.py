from dataclasses import dataclass, field
from pathlib import Path
import re

import yaml
from pydantic import ValidationError

from sentinel.correlate.settings import CorrelationSettings, load_correlation_file
from sentinel.inventory.anomaly_config import AnomalyConfig, load_anomaly_file
from sentinel.inventory.hostsfile import HostsFileError, apply_hosts_file, parse_hosts_ini, uses_hosts_file
from sentinel.inventory.models import AppFile, Component, GoldenPath, GoldenPathFile, TeamConfig, TeamsFile
from sentinel.inventory.shared import SharedFile, SharedItem


_RE2_UNSUPPORTED = re.compile(r"\(\?[=!<]|\\[1-9]")


def validate_re2_pattern(pattern: str) -> str | None:
    """Validate that a log pattern regex compiles in Python and avoids lookarounds/backrefs rejected by ClickHouse RE2."""
    try:
        re.compile(pattern)
    except re.error as exc:
        return f"invalid regex '{pattern}': {exc}"
    if _RE2_UNSUPPORTED.search(pattern):
        return f"regex '{pattern}' uses lookarounds or back-references unsupported by ClickHouse RE2"
    return None


@dataclass
class FileError:
    """Validation or load error for a single inventory file."""

    file: str
    message: str


@dataclass(eq=False)
class Inventory:
    """Validated collection of apps, components, and shared items keyed by id."""

    apps: dict[str, AppFile] = field(default_factory=dict)
    components: dict[str, Component] = field(default_factory=dict)
    shared: dict[str, SharedItem] = field(default_factory=dict)
    teams: dict[str, TeamConfig] = field(default_factory=dict)
    # Ordered delivery chains from golden-path.yaml (empty when the file is absent).
    golden_paths: list[GoldenPath] = field(default_factory=list)
    # OS of each host from the [windows] / [linux] groups of hosts/<app>.ini files.
    host_os: dict[str, str] = field(default_factory=dict)
    # IP address of each host, from ``ansible_host=`` in the hosts/<app>.ini files (for asset search).
    host_ip: dict[str, str] = field(default_factory=dict)
    # Optional site override per host from ``sentinel_site=`` in hosts/<app>.ini.
    host_site: dict[str, str] = field(default_factory=dict)
    # Set on an environment view (PROD/STG toggle): apps whose own env is that environment.
    # App-wide data (app-level alerts, the app's own ServiceNow CI) shows only for these.
    # None = every app (the whole inventory).
    home_apps: set[str] | None = None
    # Set on an environment view: the whole inventory it was cut from, and whether this view is
    # the install's own (default) environment. Data that matches nothing in the whole inventory
    # (an unknown host, CI or component) shows only in the default environment.
    whole: "Inventory | None" = None
    is_default_env: bool = True
    # Correlation tuning from correlation.yaml (defaults when the file is absent).
    correlation: CorrelationSettings = field(default_factory=CorrelationSettings)
    # Anomaly detection settings from anomaly.yaml (defaults when the file is absent).
    anomaly: AnomalyConfig = field(default_factory=AnomalyConfig)


@dataclass
class LoadResult:
    """Result of an inventory reload attempt."""

    inventory: Inventory
    errors: list[FileError] = field(default_factory=list)


class InventoryStore:
    """Loads, validates, and retains the last good version of each app file."""

    def __init__(self, directory: Path, default_env: str = "prod", extra_dirs: list[Path] | None = None) -> None:
        self.directory = directory
        self.extra_dirs = list(extra_dirs or [])
        # Environment of items whose YAML names none (SENTINEL_ENVIRONMENT of this install).
        self.default_env = default_env
        self._version = 0
        self._by_env: dict[tuple[int, str], Inventory] = {}
        self._files_sig: tuple[tuple[str, int, int], ...] | None = None
        self._current = Inventory()

    @property
    def current(self) -> Inventory:
        """The inventory for the current web request's environment (PROD/STAG toggle).

        Outside a web request (worker, CLI, tests) no environment is set and the whole
        inventory is returned.
        """
        from sentinel.envscope import current_env, filter_inventory

        env = current_env.get()
        if env is None:
            return self._current
        key = (self._version, env)
        cached = self._by_env.get(key)
        if cached is None:
            cached = filter_inventory(self._current, env, self.default_env)
            self._by_env = {k: v for k, v in self._by_env.items() if k[0] == self._version}
            self._by_env[key] = cached
        return cached

    def touch(self) -> None:
        """Bump the inventory version after an in-place edit (tests and admin tools)."""
        self._version += 1

    @property
    def _current(self) -> Inventory:
        return self.__current

    @_current.setter
    def _current(self, value: Inventory) -> None:
        self.__current = value
        self._version += 1

    @property
    def everything(self) -> Inventory:
        """The whole inventory, every environment (for the worker and admin pages)."""
        return self._current

    def files_signature(self) -> tuple[tuple[str, int, int], ...]:
        """Path, size and change time of every file reload() reads (to see whether one changed)."""
        out: list[tuple[str, int, int]] = []
        for d in [self.directory, *self.extra_dirs]:
            for pattern in ("*.yaml", "apps/*.yaml", "hosts/*.ini"):
                for path in sorted(d.glob(pattern)):
                    try:
                        st = path.stat()
                    except OSError:
                        continue
                    out.append((str(path), st.st_size, st.st_mtime_ns))
        return tuple(out)

    def reload_if_changed(self) -> LoadResult | None:
        """Reload when an inventory file was added, removed or changed since the last load."""
        if self.files_signature() == self._files_sig:
            return None
        return self.reload()

    def reload(self) -> LoadResult:
        # Taken before reading, so an edit made while loading is picked up next time.
        self._files_sig = self.files_signature()
        errors: list[FileError] = []
        dirs = [self.directory, *self.extra_dirs]
        shared_items: dict[str, SharedItem] = dict(self._current.shared)
        parsed_shared: dict[str, SharedItem] = {}
        shared_loaded = False
        for d in dirs:
            shared_path = d / "shared.yaml"
            if not shared_path.exists():
                continue
            try:
                raw_shared = yaml.safe_load(shared_path.read_text(encoding="utf-8")) or {}
                sf = SharedFile.model_validate(raw_shared)
                for item in sf.items:
                    if item.id in parsed_shared:
                        raise ValueError(f"duplicate shared item id '{item.id}'")
                    parsed_shared[item.id] = item
                shared_loaded = True
            except (yaml.YAMLError, ValidationError, ValueError, OSError) as exc:
                errors.append(FileError(file=str(shared_path), message=str(exc)))
        if shared_loaded:
            shared_items = parsed_shared

        teams_map: dict[str, TeamConfig] = dict(self._current.teams)
        for d in dirs:
            teams_path = d / "teams.yaml"
            if not teams_path.exists():
                continue
            try:
                raw_teams = yaml.safe_load(teams_path.read_text(encoding="utf-8")) or {}
                tf = TeamsFile.model_validate(raw_teams)
                for tm in tf.teams:
                    teams_map[tm.id] = tm
            except (yaml.YAMLError, ValidationError, ValueError, OSError) as exc:
                errors.append(FileError(file=str(teams_path), message=str(exc)))

        correlation = self._current.correlation
        corr_path = self.directory / "correlation.yaml"
        if corr_path.exists():
            try:
                correlation = load_correlation_file(corr_path)
            except ValueError as exc:
                errors.append(FileError(file=str(corr_path), message=str(exc)))
        else:
            correlation = CorrelationSettings()

        anomaly = self._current.anomaly
        anom_path = self.directory / "anomaly.yaml"
        if anom_path.exists():
            try:
                anomaly = load_anomaly_file(anom_path)
            except ValueError as exc:
                errors.append(FileError(file=str(anom_path), message=str(exc)))
        else:
            anomaly = AnomalyConfig()

        app_entries: list[tuple[Path, Path]] = [
            (d, path)
            for d in dirs
            if (d / "apps").exists()
            for path in sorted((d / "apps").glob("*.yaml"))
        ]
        if not app_entries and not (self.directory / "apps").exists():
            self._current = Inventory(
                apps=self._current.apps, components=self._current.components, shared=shared_items, teams=teams_map,
                host_os=self._current.host_os, host_ip=self._current.host_ip,
                host_site=self._current.host_site, correlation=correlation, anomaly=anomaly,
                golden_paths=_load_golden_paths(dirs, set(self._current.apps), errors, self._current.golden_paths),
            )
            from sentinel.api.cache import invalidate_view_cache

            invalidate_view_cache()
            return LoadResult(inventory=self._current, errors=errors)

        candidates: dict[str, tuple[Path, AppFile]] = {}
        host_os: dict[str, str] = {}
        host_ip: dict[str, str] = {}
        host_site: dict[str, str] = {}

        for base_dir, path in app_entries:
            if path.name.startswith("_"):
                continue
            try:
                raw = yaml.safe_load(path.read_text(encoding="utf-8"))
                app_file = AppFile.model_validate(raw)
            except (yaml.YAMLError, ValidationError, OSError) as exc:
                errors.append(FileError(file=str(path), message=str(exc)))
                continue

            hosts_path = base_dir / "hosts" / f"{path.stem}.ini"
            if hosts_path.exists():
                try:
                    hosts_file = parse_hosts_ini(hosts_path.read_text(encoding="utf-8"))
                    app_file = apply_hosts_file(app_file, hosts_file)
                except (HostsFileError, OSError) as exc:
                    errors.append(FileError(file=str(hosts_path), message=str(exc)))
                    errors.append(FileError(file=str(path), message=f"hosts file {hosts_path.name} has errors"))
                    continue
                for host in {h for hs in hosts_file.groups.values() for h in hs}:
                    os_name = hosts_file.os_of(host)
                    if os_name:
                        host_os[host] = os_name
                    ip = hosts_file.host_vars.get(host, {}).get("ansible_host")
                    if ip and ip != host:
                        host_ip[host] = ip
                    site = hosts_file.host_vars.get(host, {}).get("sentinel_site")
                    if site:
                        host_site[host] = site
            elif uses_hosts_file(app_file):
                errors.append(FileError(
                    file=str(path),
                    message=f"hosts_from is used by {', '.join(uses_hosts_file(app_file))} but hosts/{path.stem}.ini does not exist",
                ))
                continue

            seen_ids: set[str] = set()
            dup_id: str | None = None
            for comp in app_file.components:
                if comp.id in seen_ids:
                    dup_id = comp.id
                    break
                seen_ids.add(comp.id)
            if dup_id is not None:
                errors.append(FileError(file=str(path), message=f"duplicate component id '{dup_id}'"))
                continue

            seen_groups: set[str] = set()
            dup_group: str | None = None
            for grp in app_file.node_groups:
                if grp.id in seen_groups:
                    dup_group = grp.id
                    break
                seen_groups.add(grp.id)
            if dup_group is not None:
                errors.append(FileError(file=str(path), message=f"duplicate group id '{dup_group}'"))
                continue

            item_ids = seen_ids | seen_groups
            bad_mount = [
                f"{comp.id}: {ref}"
                for comp in app_file.components
                for ref in comp.mounted_by
                if comp.kind != "nas_share" or ref not in item_ids
            ]
            if bad_mount:
                errors.append(FileError(
                    file=str(path),
                    message=f"mounted_by must be on a nas_share and name a component or node group of this app: {', '.join(bad_mount)}",
                ))
                continue

            bad_snmp = [c.id for c in app_file.components
                        if c.kind == "nas_share" and c.protocol == "snmp" and not (c.filer_host and c.secret)]
            if bad_snmp:
                errors.append(FileError(file=str(path), message=f"protocol: snmp needs filer_host and secret (the community): {', '.join(bad_snmp)}"))
                continue

            journey_names = [j.name for j in app_file.journeys]
            bad_journeys = sorted({n for n in journey_names if journey_names.count(n) > 1})
            bad_journeys += [f"{j.name}: unknown component '{j.component}'" for j in app_file.journeys
                             if j.component and j.component not in seen_ids]
            if bad_journeys:
                errors.append(FileError(file=str(path), message=f"journeys: duplicate name or unknown component: {', '.join(bad_journeys)}"))
                continue

            unknown_shared = [sid for sid in app_file.shared if sid not in shared_items]
            if unknown_shared:
                errors.append(
                    FileError(file=str(path), message=f"unknown shared item: {', '.join(unknown_shared)}")
                )
                continue

            bad_pattern: str | None = None
            for pid, ov in app_file.log_patterns.items():
                if ov.match is not None:
                    err_msg = validate_re2_pattern(ov.match)
                    if err_msg:
                        bad_pattern = f"log_patterns.{pid}: {err_msg}"
                        break
            if bad_pattern is None:
                from sentinel.packs.base import pack_for

                pack_obj = pack_for(app_file.pack or app_file.app)
                lp_fn = getattr(pack_obj, "log_patterns", None)
                for pat in (lp_fn(app_file) if callable(lp_fn) else ()):
                    err_msg = validate_re2_pattern(pat.match)
                    if err_msg:
                        bad_pattern = f"log_patterns.{pat.id}: {err_msg}"
                        break
            if bad_pattern is not None:
                errors.append(FileError(file=str(path), message=bad_pattern))
                continue

            if app_file.app in candidates:
                errors.append(FileError(file=str(path), message=f"duplicate app id '{app_file.app}'"))
                continue

            candidates[app_file.app] = (path, app_file)

        # Iteratively reject files with unknown depends_on targets
        shared_keys = {f"shared/{sid}" for sid in shared_items}
        changed = True
        while changed:
            changed = False
            all_comp_ids = {
                f"{app_id}/{comp.id}"
                for app_id, (_, app_file) in candidates.items()
                for comp in app_file.components
            } | shared_keys
            for app_id in list(candidates.keys()):
                path, app_file = candidates[app_id]
                missing = [
                    dep
                    for comp in app_file.components
                    for dep in comp.depends_on
                    if dep not in all_comp_ids
                ]
                if missing:
                    errors.append(
                        FileError(
                            file=str(path),
                            message=f"unknown depends_on target: {', '.join(missing)}",
                        )
                    )
                    del candidates[app_id]
                    changed = True

        # Check for dependency cycles across the candidate graph
        cycle_apps = self._find_cycle_apps(candidates)
        for app_id in cycle_apps:
            path, _ = candidates.pop(app_id)
            errors.append(FileError(file=str(path), message="dependency cycle detected"))

        new_apps: dict[str, AppFile] = {}
        new_components: dict[str, Component] = {}

        for app_id, (_, app_file) in candidates.items():
            new_apps[app_id] = app_file
            for comp in app_file.components:
                new_components[f"{app_id}/{comp.id}"] = comp

        for err in errors:
            stem = Path(err.file).stem
            if stem not in new_apps and stem in self._current.apps:
                prev_app = self._current.apps[stem]
                new_apps[stem] = prev_app
                for comp in prev_app.components:
                    new_components[f"{stem}/{comp.id}"] = comp

        for app_id, prev_app in new_apps.items():
            # Apps kept from the last good load keep the OS of their hosts too.
            if app_id not in candidates:
                for comp in prev_app.components:
                    for h in comp.hosts:
                        if h in self._current.host_os:
                            host_os.setdefault(h, self._current.host_os[h])
                        if h in self._current.host_ip:
                            host_ip.setdefault(h, self._current.host_ip[h])
                        if h in self._current.host_site:
                            host_site.setdefault(h, self._current.host_site[h])
        self._current = Inventory(
            apps=new_apps, components=new_components, shared=shared_items, teams=teams_map,
            host_os=host_os, host_ip=host_ip, host_site=host_site,
            correlation=correlation, anomaly=anomaly,
            golden_paths=_load_golden_paths(dirs, set(new_apps), errors, self._current.golden_paths),
        )
        from sentinel.api.cache import invalidate_view_cache

        invalidate_view_cache()
        return LoadResult(inventory=self._current, errors=errors)

    @staticmethod
    def _find_cycle_apps(candidates: dict[str, tuple[Path, AppFile]]) -> list[str]:
        adj: dict[str, list[str]] = {}
        comp_to_app: dict[str, str] = {}
        for app_id, (_, app_file) in candidates.items():
            for comp in app_file.components:
                cid = f"{app_id}/{comp.id}"
                adj[cid] = list(comp.depends_on)
                comp_to_app[cid] = app_id

        state: dict[str, int] = {}
        cycle_apps: set[str] = set()

        def dfs(node: str) -> bool:
            state[node] = 1
            for nxt in adj.get(node, []):
                if state.get(nxt, 0) == 1:
                    if node in comp_to_app:
                        cycle_apps.add(comp_to_app[node])
                    if nxt in comp_to_app:
                        cycle_apps.add(comp_to_app[nxt])
                    return True
                if state.get(nxt, 0) == 0 and dfs(nxt):
                    if node in comp_to_app:
                        cycle_apps.add(comp_to_app[node])
                    return True
            state[node] = 2
            return False

        for node in list(adj.keys()):
            if state.get(node, 0) == 0:
                dfs(node)

        return sorted(cycle_apps)


def _load_golden_paths(dirs: list[Path], app_ids: set[str], errors: list[FileError], last_good: list[GoldenPath]) -> list[GoldenPath]:
    """Paths from every ``golden-path.yaml``. A bad file keeps the last good paths; a step that
    names an unknown app is reported and that path is left out."""
    paths: list[GoldenPath] = []
    seen: set[str] = set()
    for d in dirs:
        gp = d / "golden-path.yaml"
        if not gp.exists():
            continue
        try:
            raw = yaml.safe_load(gp.read_text(encoding="utf-8")) or {}
            parsed = GoldenPathFile.model_validate(raw)
        except (yaml.YAMLError, ValidationError, OSError) as exc:
            errors.append(FileError(file=str(gp), message=str(exc)))
            return list(last_good)
        for path in parsed.paths:
            unknown = [s for s in path.steps if s not in app_ids]
            if unknown:
                errors.append(FileError(file=str(gp), message=f"golden path '{path.id}': unknown app(s) {', '.join(unknown)}"))
                continue
            if path.id in seen:
                errors.append(FileError(file=str(gp), message=f"duplicate golden path id '{path.id}'"))
                continue
            seen.add(path.id)
            paths.append(path)
    return paths


"""Per-app hosts file in Ansible INI inventory format.

Each app can keep its servers in ``<inventory>/hosts/<app>.ini`` instead of
listing them in the app YAML, which gets very long for big estates::

    # hosts/jenkins.ini
    [windows]
    jnk-win-agent[01:40].corp.local

    [linux]
    jnk-ctl-01
    jnk-ctl-02
    jnk-jump-0[1:2].example.internal

    [controller-1]          # same name as a component or node group id
    jnk-ctl-01

    [build-agents:children] # a group made of other groups
    windows

What is supported (the common part of Ansible's format):

- ``[group]`` sections, one host per line; anything after the host name
  (``ansible_host=...``, other ``key=value`` pairs) is read as host variables.
- ``[group:children]`` to build a group from other groups.
- ``[group:vars]`` sections are read and ignored.
- Numeric and letter ranges: ``web[01:20]``, ``db-[a:c]``.
- Hosts listed before any section belong to ``ungrouped``.
- Comments start with ``#`` or ``;``.

The two special groups ``windows`` and ``linux`` give each host its OS.
"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field

OS_GROUPS = ("windows", "linux")
MAX_RANGE = 10_000

_SECTION = re.compile(r"^\[([^\]:\s]+)(?::(children|vars))?\]$")
_RANGE = re.compile(r"\[([0-9]+|[a-zA-Z]):([0-9]+|[a-zA-Z])\]")


class HostsFileError(ValueError):
    """The hosts file has a line SENTINEL cannot read."""


@dataclass
class HostsFile:
    groups: dict[str, list[str]] = field(default_factory=dict)
    host_vars: dict[str, dict[str, str]] = field(default_factory=dict)

    def hosts_of(self, group: str) -> list[str]:
        return list(self.groups.get(group, []))

    def os_of(self, host: str) -> str | None:
        explicit = self.host_vars.get(host, {}).get("os")
        if explicit in OS_GROUPS:
            return explicit
        found = [g for g in OS_GROUPS if host in self.groups.get(g, [])]
        return found[0] if len(found) == 1 else None


def expand_range(pattern: str, line_no: int = 0) -> list[str]:
    """Expand one Ansible range such as ``web[01:03]`` (only the first range; nested ranges recurse)."""
    m = _RANGE.search(pattern)
    if not m:
        return [pattern]
    start, end = m.group(1), m.group(2)
    head, tail = pattern[: m.start()], pattern[m.end():]
    if start.isdigit() and end.isdigit():
        lo, hi = int(start), int(end)
        width = len(start) if start.startswith("0") and len(start) > 1 else 0
        values = [str(i).zfill(width) for i in range(lo, hi + 1)]
    elif start.isalpha() and end.isalpha():
        values = [chr(c) for c in range(ord(start), ord(end) + 1)]
    else:
        raise HostsFileError(f"line {line_no}: range [{start}:{end}] mixes letters and numbers")
    if not values:
        raise HostsFileError(f"line {line_no}: range [{start}:{end}] is empty")
    if len(values) > MAX_RANGE:
        raise HostsFileError(f"line {line_no}: range [{start}:{end}] expands to more than {MAX_RANGE} hosts")
    out: list[str] = []
    for v in values:
        out.extend(expand_range(head + v + tail, line_no))
    return out


def parse_hosts_ini(text: str) -> HostsFile:
    """Parse an Ansible INI inventory. Raises HostsFileError with the line number on bad input."""
    direct: dict[str, list[str]] = {}
    children: dict[str, list[str]] = {}
    host_vars: dict[str, dict[str, str]] = {}
    section, kind = "ungrouped", "hosts"

    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = re.sub(r"\s;.*$", "", raw).strip()  # " ; trailing comment" (shlex handles " # ...")
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("["):
            m = _SECTION.match(line.split("#", 1)[0].strip())
            if not m:
                raise HostsFileError(f"line {line_no}: cannot read section header {line!r}")
            section, kind = m.group(1), m.group(2) or "hosts"
            if kind == "hosts":
                direct.setdefault(section, [])
            elif kind == "children":
                children.setdefault(section, [])
            continue
        if kind == "vars":
            continue
        try:
            parts = shlex.split(line, comments=True)
        except ValueError as exc:
            raise HostsFileError(f"line {line_no}: {exc}") from exc
        if not parts:
            continue
        if kind == "children":
            children[section].append(parts[0])
            continue
        hvars: dict[str, str] = {}
        for p in parts[1:]:
            if "=" not in p:
                raise HostsFileError(f"line {line_no}: expected key=value after the host name, got {p!r}")
            k, v = p.split("=", 1)
            hvars[k] = v
        for host in expand_range(parts[0], line_no):
            bucket = direct.setdefault(section, [])
            if host not in bucket:
                bucket.append(host)
            if hvars:
                host_vars.setdefault(host, {}).update(hvars)

    groups: dict[str, list[str]] = {}

    def resolve(name: str, stack: tuple[str, ...]) -> list[str]:
        if name in groups:
            return groups[name]
        if name in stack:
            raise HostsFileError(f"group {name!r} includes itself through :children")
        if name not in direct and name not in children:
            raise HostsFileError(f"group {name!r} is used in :children but never defined")
        hosts = list(direct.get(name, []))
        for child in children.get(name, []):
            for h in resolve(child, stack + (name,)):
                if h not in hosts:
                    hosts.append(h)
        groups[name] = hosts
        return hosts

    for name in list(direct) + list(children):
        resolve(name, ())
    both = [h for h in groups.get("windows", []) if h in groups.get("linux", [])]
    if both:
        raise HostsFileError(f"{', '.join(both[:5])} listed under both [windows] and [linux]")
    for h, hv in host_vars.items():
        if "os" in hv and hv["os"] not in OS_GROUPS:
            raise HostsFileError(f"{h}: os={hv['os']} must be windows or linux")
    return HostsFile(groups=groups, host_vars=host_vars)


def _merge(existing: list[str], extra: list[str]) -> list[str]:
    out = list(existing)
    for h in extra:
        if h not in out:
            out.append(h)
    return out


def _groups_for(item_id: str, hosts_from: list[str], has_hosts: bool, hf: HostsFile, what: str) -> list[str]:
    if hosts_from:
        missing = [g for g in hosts_from if g not in hf.groups]
        if missing:
            raise HostsFileError(f"{what} '{item_id}': group {', '.join(missing)} is not in the hosts file")
        return hosts_from
    # Convention: a group named like the component or node group fills it when the YAML lists no hosts.
    return [item_id] if (item_id in hf.groups and not has_hosts) else []


def apply_hosts_file(app_file, hf: HostsFile):
    """Return a copy of ``app_file`` with hosts from the hosts file added to its components and node groups."""
    components = []
    for comp in app_file.components:
        groups = _groups_for(comp.id, comp.hosts_from, bool(comp.hosts), hf, "component")
        if groups and comp.kind != "server" and not comp.hosts_from:
            groups = []  # by-name matching is only for servers; other kinds must ask with hosts_from
        extra = [h for g in groups for h in hf.hosts_of(g)]
        components.append(comp.model_copy(update={"hosts": _merge(comp.hosts, extra)}) if extra else comp)

    node_groups = []
    for grp in app_file.node_groups:
        groups = _groups_for(grp.id, grp.hosts_from, bool(grp.hosts), hf, "node group")
        extra = [h for g in groups for h in hf.hosts_of(g)]
        update: dict = {}
        if extra:
            update["hosts"] = _merge(grp.hosts, extra)
        if grp.os is None and (update.get("hosts") or grp.hosts):
            oses = {hf.os_of(h) for h in update.get("hosts", grp.hosts)}
            if len(oses) == 1 and None not in oses:
                update["os"] = oses.pop()
        node_groups.append(grp.model_copy(update=update) if update else grp)

    return app_file.model_copy(update={"components": components, "node_groups": node_groups})


def uses_hosts_file(app_file) -> list[str]:
    """Ids of components and node groups that name groups with ``hosts_from``."""
    return [c.id for c in app_file.components if c.hosts_from] + [g.id for g in app_file.node_groups if g.hosts_from]

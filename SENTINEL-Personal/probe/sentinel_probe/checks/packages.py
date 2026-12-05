"""Installed packages inventory -> CycloneDX 1.5 SBOM."""
from __future__ import annotations

from datetime import datetime, timezone
import os
import subprocess
from typing import Any
import uuid


def collect_packages() -> list[dict[str, str]]:
    pkgs: list[dict[str, str]] = []
    if os.name == "nt":
        try:
            import winreg

            for root in (winreg.HKEY_LOCAL_MACHINE,):
                for sub in (
                    r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                    r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
                ):
                    try:
                        with winreg.OpenKey(root, sub) as k:
                            for i in range(winreg.QueryInfoKey(k)[0]):
                                name = winreg.EnumKey(k, i)
                                with winreg.OpenKey(k, name) as sk:
                                    try:
                                        disp, _ = winreg.QueryValueEx(sk, "DisplayName")
                                        ver, _ = winreg.QueryValueEx(sk, "DisplayVersion")
                                        pkgs.append({"name": str(disp), "version": str(ver)})
                                    except OSError:
                                        continue
                    except OSError:
                        continue
        except Exception:
            pass
        return pkgs

    try:
        proc = subprocess.run(
            ["rpm", "-qa", "--qf", "%{NAME}\t%{VERSION}-%{RELEASE}\n"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        for line in (proc.stdout or "").splitlines():
            if "\t" in line:
                n, v = line.split("\t", 1)
                pkgs.append({"name": n, "version": v})
    except Exception:
        pass
    return pkgs


def os_info() -> dict[str, str]:
    """This host's operating system: name, id, version and build (empty when unknown)."""
    info = {"name": "", "id": "", "version": "", "build": ""}
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as k:
                def val(name: str) -> str:
                    try:
                        return str(winreg.QueryValueEx(k, name)[0])
                    except OSError:
                        return ""

                info["name"] = val("ProductName")
                info["id"] = "windows"
                info["version"] = val("DisplayVersion") or val("ReleaseId")
                build, ubr = val("CurrentBuild") or val("CurrentBuildNumber"), val("UBR")
                info["build"] = f"{build}.{ubr}" if build and ubr else build
        except Exception:
            pass
        return info
    return parse_os_release(_read("/etc/os-release"))


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def parse_os_release(text: str) -> dict[str, str]:
    vals: dict[str, str] = {}
    for line in text.splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip().strip('"').strip("'")
    return {"name": vals.get("NAME", ""), "id": vals.get("ID", ""), "version": vals.get("VERSION_ID", ""), "build": ""}


def build_cyclonedx_sbom(host: str, packages: list[dict[str, str]], os_details: dict[str, str] | None = None) -> dict[str, Any]:
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid.uuid4()}",
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "component": {
                "type": "operating-system",
                "name": host,
                "properties": [
                    {"name": f"sentinel:os_{k}", "value": v} for k, v in (os_details or {}).items() if v
                ],
            },
        },
        "components": [
            {"type": "library", "name": p["name"], "version": p["version"]}
            for p in packages
        ],
    }

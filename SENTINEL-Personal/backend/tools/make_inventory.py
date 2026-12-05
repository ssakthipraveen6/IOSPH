import argparse
from pathlib import Path
import yaml


def generate_inventory(out_dir: Path, hosts_count: int = 2000, apps_count: int = 10) -> Path:
    """Generate a synthetic inventory with `hosts_count` hosts across `apps_count` apps."""
    apps_dir = out_dir / "apps"
    apps_dir.mkdir(parents=True, exist_ok=True)
    per_app = max(1, hosts_count // apps_count)
    idx = 0
    for a in range(apps_count):
        app_id = f"app-{a:02d}"
        comps = []
        for c in range(max(1, per_app // 10)):
            hosts = []
            for _ in range(10):
                if idx < hosts_count:
                    hosts.append(f"host-{idx:04d}.prod.local")
                    idx += 1
            if hosts:
                comps.append(
                    {
                        "id": f"srv-{c:03d}",
                        "kind": "server",
                        "name": f"Server Group {c}",
                        "owner_group": "ops",
                        "hosts": hosts,
                    }
                )
        doc = {
            "app": app_id,
            "name": f"App {a:02d}",
            "owner_group": "ops",
            "snow_ci": f"CI-APP-{a:02d}",
            "components": comps,
        }
        (apps_dir / f"{app_id}.yaml").write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return out_dir


def main() -> None:
    p = argparse.ArgumentParser(prog="make_inventory")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--hosts", type=int, default=2000)
    args = p.parse_args()
    generate_inventory(args.out, hosts_count=args.hosts)


if __name__ == "__main__":
    main()

import argparse
from dataclasses import asdict
import json
import sys
from pathlib import Path

from sentinel.collect.agent_config import render_agent_config
from sentinel.collect.gateway_config import render_gateway_config
from sentinel.config import Settings
from sentinel.doctor import run as run_doctor
from sentinel.flows import all_flows, render_ports_md
from sentinel.inventory.loader import InventoryStore


def _cli_switches(settings, store):
    """Admin switches from the database, or YAML-only switches when it is unreachable."""
    from datetime import datetime, timezone

    from sentinel.switches import Switches, switches_for

    now = datetime.now(timezone.utc)
    try:
        from sqlalchemy.orm import Session

        from sentinel.db import make_engine

        from sentinel.secrets import configure_secrets

        configure_secrets(settings)
        with Session(make_engine(settings.database_url, settings.database_password_secret)) as s:
            return switches_for(s, store.current, now)
    except Exception as exc:
        print(f"warning: admin switches not read ({exc}); using the inventory YAML only", file=sys.stderr)
        return Switches(None, {}, store.current, now)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sentinel")
    sub = parser.add_subparsers(dest="command", required=True)

    render_p = sub.add_parser("render-agent")
    render_p.add_argument("--host", required=True)
    render_p.add_argument("--out", required=True, type=Path)
    render_p.add_argument("--os", default=None, choices=["windows", "linux"], help="default: from hosts/<app>.ini, else windows")

    gw_p = sub.add_parser("render-gateway")
    gw_p.add_argument("--out", required=True, type=Path)

    bk_p = sub.add_parser("backup", help="back up PostgreSQL or this VM's VictoriaMetrics to the NAS")
    bk_p.add_argument("target", choices=["postgres", "victoria"])
    sc_p = sub.add_parser("setup-check", help="list every setting, inventory value and secret still to fill in")
    sc_p.add_argument("--fetch", action="store_true", help="also try to read each secret from the secret store")
    ports_p = sub.add_parser("ports")
    ports_p.add_argument("--format", default="md", choices=["md"])

    rd_p = sub.add_parser("readiness", help="for each data source: flowing, or why not")
    rd_p.add_argument("--markdown", action="store_true", help="print a Markdown table (for docs/rollout/go-live-checklist.md)")
    rd_p.add_argument("--fetch", action="store_true", help="also try to read each secret of a source without data")

    doc_p = sub.add_parser("doctor")
    doc_p.add_argument("--json", action="store_true", dest="as_json")

    cap_p = sub.add_parser("capture-fixtures")
    cap_p.add_argument("--app", required=True)
    cap_p.add_argument("--out", required=True, type=Path)
    cap_p.add_argument("--endpoints", nargs="*", default=[])

    cap_avi = sub.add_parser("capture-avi", help="save the Avi answers SENTINEL reads (to check field names; keys removed)")
    cap_avi.add_argument("--out", required=True, type=Path)
    cap_avi.add_argument("--vs", default=None, help="virtual service name; default: the first one")

    smoke_p = sub.add_parser("smoke")
    smoke_p.add_argument("--url", default=None)

    inv_p = sub.add_parser("inventory")
    inv_sub = inv_p.add_subparsers(dest="inv_command", required=True)
    inv_check = inv_sub.add_parser("check")
    inv_check.add_argument("dir", nargs="?", type=Path, default=None)

    ag_p = sub.add_parser("agents")
    ag_sub = ag_p.add_subparsers(dest="ag_command", required=True)
    ag_waves = ag_sub.add_parser("waves")
    ag_waves.add_argument("--app", required=True)
    ag_waves.add_argument("--size", default="10%")
    ag_waves.add_argument("--inventory", type=Path, default=None)
    ag_render = ag_sub.add_parser("render", help="write collector.yaml and probe.json for each host")
    ag_render.add_argument("--hosts", nargs="+", required=True)
    ag_render.add_argument("--os", default=None, choices=["windows", "linux"], help="default: from hosts/<app>.ini, else linux")
    ag_render.add_argument("--out", required=True, type=Path, help="one sub-folder per host is created here")

    ag_tr = ag_sub.add_parser("render-tracing", help="write the Java agent settings for each server of an app with tracing on")
    ag_tr.add_argument("--app", required=True)
    ag_tr.add_argument("--out", required=True, type=Path, help="one <host>.env file per server is written here")
    ag_tr.add_argument("--all-java", action="store_true", help="set host-wide JAVA_TOOL_OPTIONS (internal apps only)")

    ag_k8s = ag_sub.add_parser("render-k8s", help="write the Helm values of the SENTINEL collectors for each Kubernetes cluster of an app")
    ag_k8s.add_argument("--app", required=True)
    ag_k8s.add_argument("--component", default=None, help="one k8s_cluster component id; default: all of the app's clusters")
    ag_k8s.add_argument("--out", required=True, type=Path, help="<cluster>-daemonset-values.yaml and <cluster>-cluster-values.yaml are written here")

    demo_p = sub.add_parser("demo")
    demo_sub = demo_p.add_subparsers(dest="demo_command", required=True)
    demo_seed_p = demo_sub.add_parser("seed")
    demo_seed_p.add_argument("--env-file", type=Path, default=None)
    demo_seed_p.add_argument("--reset", action="store_true")
    demo_purge_p = demo_sub.add_parser("purge")
    demo_purge_p.add_argument("--env-file", type=Path, default=None)
    demo_purge_p.add_argument("--metrics", action="store_true")

    hash_p = sub.add_parser("hash-password", help="Generate a scrypt password hash for config/local-users.yaml")
    hash_p.add_argument("--password", default=None, help="Plaintext password (prompts if omitted)")

    paths_p = sub.add_parser("paths", help="Export derived network connectivity paths for firewall requests")
    paths_p.add_argument("--export", dest="export_file", type=Path, required=True, help="Output CSV path")

    args = parser.parse_args(argv)
    if args.command == "hash-password":
        import getpass
        from sentinel.auth.ldap import hash_password

        pw = args.password if args.password is not None else getpass.getpass("Password: ")
        print(hash_password(pw))
        return 0

    settings = Settings()
    # Never load demo_inventory_dir for agent/probe CLI commands.
    store = InventoryStore(settings.inventory_dir)
    store.reload()

    if args.command == "render-agent":
        cfg = render_agent_config(args.host, store.current, settings, os_family=args.os or store.current.host_os.get(args.host, "windows"))
        args.out.write_text(cfg, encoding="utf-8")
        return 0

    if args.command == "render-gateway":
        cfg = render_gateway_config(store.current, settings, switches=_cli_switches(settings, store))
        args.out.write_text(cfg, encoding="utf-8")
        return 0

    if args.command == "paths":
        import csv
        from sentinel.inventory.paths import derive_paths

        all_paths = derive_paths(store.current)
        args.export_file.parent.mkdir(parents=True, exist_ok=True)
        with args.export_file.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["id", "from", "to", "host", "port", "protocol", "expect", "source"])
            for p in all_paths:
                writer.writerow([p.id, p.src, p.dst, p.host, p.port or "", p.protocol, p.expect, p.source])
        print(f"Exported {len(all_paths)} path(s) to {args.export_file}")
        return 0

    if args.command == "backup":
        from sentinel import backup
        from sentinel.secrets import configure_secrets, get_secret

        if settings.archive_dir is None:
            print("SENTINEL_ARCHIVE_DIR (NAS share) is not set", file=sys.stderr)
            return 2
        configure_secrets(settings)
        fn = backup.backup_postgres if args.target == "postgres" else backup.backup_victoria
        ok = fn(settings, get_secret)
        print(f"{args.target} backup {'ok' if ok else 'FAILED'}")
        return 0 if ok else 1

    if args.command == "setup-check":
        from sentinel import setup_check

        fetch = None
        if args.fetch:
            from sentinel.secrets import configure_secrets, get_secret

            configure_secrets(settings)
            fetch = get_secret
        gaps = setup_check.run(settings, fetch=fetch)
        print(setup_check.render(gaps, settings=settings))
        return 1 if setup_check.blocking(gaps) else 0

    if args.command == "demo":
        from sentinel.demo.seed import purge_demo, seed_demo

        demo_settings = Settings(_env_file=args.env_file) if args.env_file else settings
        if args.demo_command == "seed":
            counts = seed_demo(demo_settings, reset=args.reset)
            for k, v in counts.items():
                print(f"seeded {k}: {v}")
            return 0
        if args.demo_command == "purge":
            deleted = purge_demo(demo_settings, delete_metrics=args.metrics)
            for k, v in deleted.items():
                print(f"purged {k}: {v}")
            return 0

    if args.command == "ports":
        print(render_ports_md(all_flows(settings, store.current)))
        return 0

    if args.command == "readiness":
        from sentinel.readiness import evaluate, gather_evidence, render_markdown, render_text
        from sentinel.stores.metrics import MetricsClient, victoria_auth

        metrics = MetricsClient(
            settings.victoria_nodes or [settings.victoria_url], auth=victoria_auth(settings),
            connect_timeout=settings.store_connect_timeout_s, read_timeout=settings.store_read_timeout_s,
            retry_s=settings.store_node_retry_s, exclude_env="stg_demo",
        )
        fetch = None
        if args.fetch:
            from sentinel.secrets import configure_secrets, get_secret

            configure_secrets(settings)
            fetch = get_secret
        evidence = gather_evidence(metrics)
        states = evaluate(settings, store.current, evidence, switches=_cli_switches(settings, store), fetch_secret=fetch)
        print(render_markdown(states) if args.markdown else render_text(states))
        return 0 if all(s.state in ("ok", "off") for s in states) else 1

    if args.command == "doctor":
        checks = run_doctor(settings, store.current)
        if args.as_json:
            print(json.dumps([asdict(c) for c in checks], indent=2))
        else:
            for c in checks:
                mark = "PASS" if c.ok else "FAIL"
                print(f"[{mark}] {c.flow} ({c.state}): {c.detail}")
        return 0 if all(c.ok for c in checks) else 1

    if args.command == "capture-fixtures":
        from sentinel.net import make_client
        from sentinel.packs.capture import capture_fixtures
        from sentinel.secrets import configure_secrets, get_secret

        app = store.current.apps.get(args.app)
        if app is None:
            raise SystemExit(f"Unknown app: {args.app}")
        configure_secrets(settings)
        endpoints = args.endpoints or ["/"]
        with make_client(settings) as http:
            out_path = capture_fixtures(app, endpoints, args.out, http, get_secret)
        print(str(out_path))
        return 0

    if args.command == "capture-avi":
        from sentinel.collect.pollers.avi import capture_avi
        from sentinel.net import make_client
        from sentinel.secrets import configure_secrets, get_secret

        if not settings.avi_url:
            raise SystemExit("SENTINEL_AVI_URL is not set")
        configure_secrets(settings)
        with make_client(settings, timeout=30.0) as http:
            files = capture_avi(settings.avi_url, get_secret(settings.avi_user_secret),
                                get_secret(settings.avi_password_secret), http, args.out, args.vs)
        for f in files:
            print(f)
        return 0

    if args.command == "smoke":
        from sentinel.net import make_client
        from sentinel.smoke import run_smoke

        target = args.url or settings.public_url
        with make_client(settings) as http:
            checks = run_smoke(target, http)
        for c in checks:
            mark = "PASS" if c.ok else "FAIL"
            print(f"[{mark}] {c.name}: {c.detail}")
        return 0 if all(c.ok for c in checks) else 1

    if args.command == "agents" and args.ag_command == "render":
        from sentinel.collect.agent_config import render_probe_config

        for host in args.hosts:
            host_dir = args.out / host
            host_dir.mkdir(parents=True, exist_ok=True)
            os_family = args.os or store.current.host_os.get(host, "linux")
            (host_dir / "collector.yaml").write_text(render_agent_config(host, store.current, settings, os_family=os_family), encoding="utf-8")
            probe = render_probe_config(host, store.current, settings, os_family=os_family)
            if probe is not None:
                (host_dir / "probe.json").write_text(probe, encoding="utf-8")
            print(f"{host}: {host_dir}")
        return 0

    if args.command == "agents" and args.ag_command == "render-tracing":
        from sentinel.collect.tracing_agent import render_all_java_on_host, render_tracing_env, tracing_hosts

        app = store.current.apps.get(args.app)
        if app is None:
            print(f"Unknown app {args.app}")
            return 2
        if not app.tracing.enabled:
            print(f"{args.app}: tracing.enabled is false in {args.app}.yaml; nothing written.")
            return 1
        hosts = tracing_hosts(args.app, store.current)
        if not hosts:
            print(f"{args.app}: no server component runs the Java agent (check tracing.components).")
            return 1
        args.out.mkdir(parents=True, exist_ok=True)
        env_name = app.env or getattr(settings, "inventory_default_env", None) or settings.environment
        for host, comp_id in hosts:
            os_family = store.current.host_os.get(host, "linux")
            path = args.out / f"{host}.env"
            content = (
                render_all_java_on_host(args.app, comp_id, host, store.current, env_name, os_family)
                if args.all_java
                else render_tracing_env(args.app, comp_id, host, store.current, env_name, os_family)
            )
            path.write_text(content, encoding="utf-8")
            print(f"{host}: {path}")
        print("Re-render the SENTINEL agent on these servers too ('sentinel agents render') so it forwards traces.")
        return 0

    if args.command == "agents" and args.ag_command == "render-k8s":
        from sentinel.collect.k8s_values import render_k8s_values

        app = store.current.apps.get(args.app)
        if app is None:
            print(f"Unknown app {args.app}")
            return 2
        clusters = [c for c in app.components if c.kind == "k8s_cluster" and (args.component is None or c.id == args.component)]
        if not clusters:
            print(f"{args.app}: no k8s_cluster component{' ' + args.component if args.component else ''} in {args.app}.yaml.")
            return 1
        if not settings.ingest_vip:
            print("SENTINEL_INGEST_VIP is not set; the collectors would have nowhere to send data.")
            return 1
        args.out.mkdir(parents=True, exist_ok=True)
        for comp in clusters:
            ds, cl = render_k8s_values(comp, store.current, settings)
            for kind, text in (("daemonset", ds), ("cluster", cl)):
                path = args.out / f"{comp.id}-{kind}-values.yaml"
                path.write_text(text, encoding="utf-8")
                print(f"{args.app}/{comp.id}: {path}")
        print(f"Create the Secret '{settings.k8s_ingest_token_secret_name}' (key 'token') in the collector namespace, then run helm (pre-req/02-agent-and-probe/README.md, section 5).")
        return 0

    if args.command == "inventory" and args.inv_command == "check":
        target_dir = args.dir or settings.inventory_dir
        check_store = InventoryStore(target_dir)
        res = check_store.reload()
        for app_id, app in sorted(res.inventory.apps.items()):
            expected = sum(g.expected_count for g in app.node_groups)
            off_items: list[str] = []
            if not app.enabled:
                off_items.append(f"app:{app_id}")
            off_items.extend(f"comp:{c.id}" for c in app.components if not c.enabled)
            off_items.extend(f"group:{g.id}" for g in app.node_groups if not g.enabled)
            off_items.extend(f"sig:{k}" for k, v in app.signals.items() if v.enabled is False)
            off_items.extend(f"pat:{k}" for k, v in app.log_patterns.items() if v.enabled is False)
            print(
                f"{app_id}: components={len(app.components)} groups={len(app.node_groups)} "
                f"expected={expected} shared={','.join(app.shared) or '-'} off={','.join(off_items) or '-'}"
            )
        for err in res.errors:
            print(f"ERROR {err.file}: {err.message}")
        return 1 if res.errors else 0

    if args.command == "agents" and args.ag_command == "waves":
        from sentinel.deploy_waves import split_waves

        inv_dir = args.inventory or settings.inventory_dir
        wave_store = InventoryStore(inv_dir)
        wave_store.reload()
        pct = int(str(args.size).rstrip("%"))
        waves = split_waves(wave_store.current, args.app, size_pct=pct)
        for i, hosts in enumerate(waves, start=1):
            print(f"Wave {i}: {', '.join(hosts)}")
        return 0

    if args.command == "demo":
        from sentinel.demo.seed import purge_demo, seed_demo

        demo_settings = Settings(_env_file=args.env_file) if args.env_file else settings
        if args.demo_command == "seed":
            counts = seed_demo(demo_settings, reset=args.reset)
            for k, v in counts.items():
                print(f"seeded {k}: {v}")
            return 0
        if args.demo_command == "purge":
            deleted = purge_demo(demo_settings, delete_metrics=args.metrics)
            for k, v in deleted.items():
                print(f"purged {k}: {v}")
            return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())

import argparse
import atexit
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


def load_env_file(path: Path) -> dict[str, str]:
    """Parse KEY=VALUE lines from an env file into os.environ (process-local only)."""
    loaded: dict[str, str] = {}
    if not path.is_file():
        raise SystemExit(f"Env file not found: {path}")
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        os.environ[key] = val
        loaded[key] = val
    return loaded


def _child_secrets(settings, wanted: dict[str, str]) -> dict[str, str]:
    """Fetch the secrets a child process needs. Missing ones stop the start in prod."""
    from sentinel.collect.gateway_env import resolve_env
    from sentinel.secrets import configure_secrets, get_secret

    configure_secrets(settings)
    env, missing = resolve_env(wanted, get_secret)
    if missing:
        msg = "Secrets not available: " + ", ".join(missing)
        if settings.environment == "prod":
            raise SystemExit(msg)
        print("warning: " + msg, file=sys.stderr)
    return env


# Set by main(): only the real launcher replaces the process signal handlers.
_SERVICE_MODE = False


def _run_child(args: list[str], env: dict[str, str], popen=subprocess.Popen) -> int:
    """Run a child process and stop it when this launcher stops.

    Without this, stopping the Windows service could end the Python launcher
    and leave otelcol or VictoriaMetrics running on its own, still holding its
    port, so the next start fails.
    """
    proc = popen(args, env=env)

    def _stop(*_args) -> None:
        poll = getattr(proc, "poll", None)
        if poll is not None and poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()

    atexit.register(_stop)
    for name in (("SIGTERM", "SIGINT", "SIGBREAK") if _SERVICE_MODE else ()):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                signal.signal(sig, lambda *_a: (_stop(), sys.exit(0)))
            except (ValueError, OSError):  # not the main thread (tests)
                pass
    try:
        return proc.wait()
    finally:
        _stop()


def run_gateway(settings, popen=subprocess.Popen) -> int:
    """Start otelcol-contrib with gateway.yaml; secrets go into its environment only."""
    from sentinel.collect.gateway_config import render_gateway_config
    from sentinel.collect.gateway_env import gateway_secret_map
    from sentinel.inventory.loader import InventoryStore

    # Never load demo_inventory_dir for launcher preflight checks.
    store = InventoryStore(settings.inventory_dir)
    store.reload()
    cfg = Path(settings.gateway_config_path)
    if not cfg.exists():
        # First start: the worker keeps it up to date afterwards (gateway_config job).
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(render_gateway_config(store.current, settings), encoding="utf-8")
    env = dict(os.environ)
    env.update(_child_secrets(settings, gateway_secret_map(settings, store.current)))
    return _run_child([settings.otelcol_bin, f"--config={cfg}"], env, popen)


def run_victoriametrics(settings, popen=subprocess.Popen) -> int:
    """Start VictoriaMetrics; the auth password is passed by env flag, not on the command line."""
    args = [
        settings.victoria_bin,
        "-envflag.enable",
        f"-storageDataPath={settings.victoria_data_dir}",
        f"-httpListenAddr={settings.victoria_listen}",
        f"-retentionPeriod={settings.victoria_retention}",
        "-dedup.minScrapeInterval=15s",
    ]
    if settings.tls_certfile and settings.tls_keyfile:
        args += ["-tls", f"-tlsCertFile={settings.tls_certfile}", f"-tlsKeyFile={settings.tls_keyfile}"]
    env = dict(os.environ)
    if settings.victoria_password_secret:
        secrets = _child_secrets(settings, {"httpAuth_password": settings.victoria_password_secret})
        if "httpAuth_password" in secrets:
            args.append(f"-httpAuth.username={settings.victoria_user}")
            env.update(secrets)
    return _run_child(args, env, popen)


# Start order for "all": the stores first, so the gateway and the API find them listening.
ALL_TARGETS = ("victoriametrics", "gateway", "api", "worker")


def pick_targets(settings, only: str | None) -> tuple[list[str], list[str]]:
    """Which parts "all" starts, and notes on the ones it skips.

    With --only, exactly those. Otherwise all four, except VictoriaMetrics or the gateway when
    their program is not installed (a developer machine), so one command works everywhere.
    """
    if only:
        wanted = [t.strip() for t in only.split(",") if t.strip()]
        bad = [t for t in wanted if t not in ALL_TARGETS]
        if bad:
            raise SystemExit(f"--only: unknown part {', '.join(bad)} (choose from {', '.join(ALL_TARGETS)})")
        return [t for t in ALL_TARGETS if t in wanted], []
    targets, skipped = [], []
    for t in ALL_TARGETS:
        binary = {"victoriametrics": settings.victoria_bin, "gateway": settings.otelcol_bin}.get(t)
        if binary and not Path(binary).is_file():
            skipped.append(f"{t} (program not found: {binary})")
            continue
        targets.append(t)
    return targets, skipped


def run_all(env_file: Path, targets: list[str], api_args: list[str], popen=subprocess.Popen,
            sleep=time.sleep) -> int:
    """Start each part as its own child process and keep them together.

    Ctrl+C (or stopping the service) stops all of them. If one part stops on its own, the
    others are stopped too and the exit code is non-zero, so a service manager restarts the set.
    """
    procs: list[tuple[str, subprocess.Popen]] = []

    def _stop_all() -> None:
        for _name, proc in reversed(procs):
            if proc.poll() is None:
                proc.terminate()
        for _name, proc in reversed(procs):
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()

    atexit.register(_stop_all)
    for name in ("SIGTERM", "SIGINT", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                signal.signal(sig, lambda *_a: (_stop_all(), sys.exit(0)))
            except (ValueError, OSError):  # not the main thread (tests)
                pass
    try:
        for t in targets:
            cmd = [sys.executable, "-m", "sentinel.launch", "--env", str(env_file), t] + (api_args if t == "api" else [])
            proc = popen(cmd)
            procs.append((t, proc))
            print(f"started {t} (pid {proc.pid})", flush=True)
            if t in ("victoriametrics", "gateway"):
                sleep(3)  # give it time to open its port before the next part connects
        while True:
            for t, proc in procs:
                code = proc.poll()
                if code is not None:
                    print(f"{t} stopped with exit code {code}; stopping the rest", file=sys.stderr, flush=True)
                    return code or 1
            sleep(1)
    finally:
        _stop_all()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="sentinel-launch",
        description="Start SENTINEL. 'all' starts VictoriaMetrics, the gateway, the API and the worker together.",
    )
    parser.add_argument("--env", required=True, type=Path, help="Path to sentinel.env")
    parser.add_argument("--only", default=None, help="with 'all': comma-separated parts, e.g. api,worker")
    parser.add_argument("target", choices=["all", "api", "worker", "gateway", "victoriametrics"])
    parser.add_argument("extra", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)

    load_env_file(args.env)
    os.environ["SENTINEL_CONFIG_FILE"] = str(args.env)

    if args.target == "all":
        from sentinel.config import Settings

        targets, skipped = pick_targets(Settings(), args.only)
        for note in skipped:
            print(f"skipped {note}", flush=True)
        if not targets:
            raise SystemExit("Nothing to start.")
        raise SystemExit(run_all(args.env, targets, args.extra))
    if args.target == "api":
        from sentinel.serve import main as serve_main

        serve_main(args.extra)
    elif args.target == "worker":
        from sentinel.worker import main as worker_main

        worker_main()
    else:
        from sentinel.config import Settings

        global _SERVICE_MODE
        _SERVICE_MODE = True
        settings = Settings()
        runner = run_gateway if args.target == "gateway" else run_victoriametrics
        raise SystemExit(runner(settings))


if __name__ == "__main__":
    main()

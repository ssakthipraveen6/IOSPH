import argparse
import uvicorn

from sentinel.config import Settings
from sentinel.logging_setup import configure_logging


def build_uvicorn_kwargs(settings: Settings, host: str = "0.0.0.0", port: int = 8443) -> dict:
    """Build uvicorn.run keyword arguments, enforcing TLS in prod."""
    if settings.environment == "prod" and (not settings.tls_certfile or not settings.tls_keyfile):
        raise SystemExit("TLS certfile and keyfile are required when SENTINEL_ENVIRONMENT=prod")

    kw: dict = {
        "app": "sentinel.main:create_app",
        "factory": True,
        "host": host,
        "port": port,
        "proxy_headers": True,
        "forwarded_allow_ips": ",".join(settings.forwarded_allow_ips),
    }
    if settings.tls_certfile and settings.tls_keyfile:
        kw["ssl_certfile"] = str(settings.tls_certfile)
        kw["ssl_keyfile"] = str(settings.tls_keyfile)
    if settings.api_workers and settings.api_workers > 1:
        kw["workers"] = int(settings.api_workers)
    return kw


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="sentinel-serve")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8443)
    args = parser.parse_args(argv)
    settings = Settings()
    configure_logging("api", log_dir=settings.log_dir)
    uvicorn.run(**build_uvicorn_kwargs(settings, host=args.host, port=args.port))


if __name__ == "__main__":
    main()

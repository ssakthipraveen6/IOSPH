# 01 — SENTINEL Windows services (WinSW)

Run as Administrator from the bundle root: `.\pre-req\01-windows-services\install.ps1` (or `.\pre-req\install_service.ps1`).
The first run creates `C:\sentinel\config\sentinel.env` from `config\sentinel.env.example` and stops; fill every `FILL`, then run again.
Service XML: `victoriametrics.xml`, `otelcol-gateway.xml`, `sentinel-api.xml`, `sentinel-worker.xml`. Control: `sentinel.ps1 start|stop|restart|status|logs`.
Full procedure: `deploy/README.md`.

from collections.abc import Callable
from pathlib import Path
import time
import httpx

from sentinel.errors import NotConfigured
from sentinel.inventory.models import FixAction
from sentinel.net import make_client


class ActionNotAllowed(PermissionError):
    """Raised when a fix action is not in YAML, not approved, or script path is invalid."""


def jenkins_job_path(target: str) -> str:
    """Turn a Jenkins folder/job target like ``ops/clear-workspace`` into ``job/ops/job/clear-workspace``."""
    parts = [seg for seg in target.strip("/").split("/") if seg and seg != "job"]
    return "/".join(f"job/{seg}" for seg in parts)


def resolve_script(inventory_dir: Path, target: str) -> Path:
    """Resolve an allow-listed script strictly inside inventory_dir/actions/."""
    actions_root = (inventory_dir / "actions").resolve()
    candidate = (actions_root / target).resolve()
    if not candidate.is_relative_to(actions_root) or not candidate.is_file():
        raise ActionNotAllowed(f"Invalid or missing action script: {target}")
    return candidate


class JenkinsExecutor:
    """Trigger and poll a parameterized Jenkins job."""

    def __init__(
        self,
        base_url: str,
        user: str,
        token: str,
        http: httpx.Client | None = None,
        timeout_s: float = 1800.0,
        sleep_fn: Callable[[float], None] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._http = http or make_client(auth=(user, token), timeout=15.0)
        self.timeout_s = timeout_s
        self._sleep = sleep_fn or time.sleep
        self._clock = clock or time.monotonic

    def execute(self, action: FixAction, host: str, req_id: str) -> tuple[str, str]:
        start = self._clock()
        job_path = jenkins_job_path(action.target)
        resp = self._http.post(
            f"{self.base_url}/{job_path}/buildWithParameters",
            params={"SENTINEL_HOST": host, "SENTINEL_REQUEST": req_id},
        )
        resp.raise_for_status()
        queue_url = resp.headers.get("Location", "").rstrip("/")

        build_num = None
        while build_num is None:
            if (self._clock() - start) > self.timeout_s:
                return "timed_out", ""
            q = self._http.get(f"{queue_url}/api/json").json()
            exe = q.get("executable") or {}
            build_num = exe.get("number")
            if build_num is None:
                self._sleep(2.0)

        while True:
            if (self._clock() - start) > self.timeout_s:
                return "timed_out", ""
            b = self._http.get(f"{self.base_url}/{job_path}/{build_num}/api/json").json()
            if not b.get("building", False):
                console = self._http.get(f"{self.base_url}/{job_path}/{build_num}/consoleText").text
                tail = "\n".join(console.splitlines()[-200:])
                state = "done" if b.get("result") == "SUCCESS" else "failed"
                return state, tail
            self._sleep(5.0)


class WinRmExecutor:
    """Run an allow-listed script from inventory actions/ over WinRM."""

    def __init__(
        self,
        user: str = "",
        password: str = "",
        inventory_dir: Path | None = None,
        transport: str = "ntlm",
        https: bool = True,
        ca_bundle: str = "",
        runner: Callable[[FixAction, str, str], tuple[str, str]] | None = None,
    ) -> None:
        self.user = user
        self.password = password
        self.inventory_dir = inventory_dir
        self.transport = transport
        self.https = https
        self.ca_bundle = ca_bundle
        self._runner = runner

    def execute(self, action: FixAction, host: str, req_id: str) -> tuple[str, str]:
        script_path = resolve_script(self.inventory_dir, action.target) if self.inventory_dir else None
        if self._runner:
            return self._runner(action, host, req_id)
        if not self.user or not self.password:
            raise NotConfigured("WinRM credentials not configured")
        if script_path is None:
            raise ActionNotAllowed("inventory_dir is required for WinRM script execution")
        import winrm  # type: ignore[import-untyped]

        script = script_path.read_text(encoding="utf-8")
        endpoint = f"https://{host}:5986/wsman" if self.https else f"http://{host}:5985/wsman"
        sess = winrm.Session(
            endpoint,
            auth=(self.user, self.password),
            transport=self.transport,
            server_cert_validation="validate",
            ca_trust_path=self.ca_bundle or None,
        )
        res = sess.run_ps(script)
        out = (res.std_out or b"").decode("utf-8", errors="replace") + (res.std_err or b"").decode("utf-8", errors="replace")
        tail = "\n".join(out.splitlines()[-200:])
        return ("done" if res.status_code == 0 else "failed"), tail


class SshExecutor:
    """Run an allow-listed script from inventory actions/ over SSH."""

    def __init__(
        self,
        user: str = "",
        password: str = "",
        key_path: str = "",
        known_hosts: str = "",
        inventory_dir: Path | None = None,
        runner: Callable[[FixAction, str, str], tuple[str, str]] | None = None,
    ) -> None:
        self.user = user
        self.password = password
        self.key_path = key_path
        self.known_hosts = known_hosts
        self.inventory_dir = inventory_dir
        self._runner = runner

    def execute(self, action: FixAction, host: str, req_id: str) -> tuple[str, str]:
        script_path = resolve_script(self.inventory_dir, action.target) if self.inventory_dir else None
        if self._runner:
            return self._runner(action, host, req_id)
        if not self.user or (not self.password and not self.key_path):
            raise NotConfigured("SSH credentials not configured")
        if script_path is None:
            raise ActionNotAllowed("inventory_dir is required for SSH script execution")
        import paramiko

        script = script_path.read_text(encoding="utf-8")
        client = paramiko.SSHClient()
        if self.known_hosts:
            client.load_host_keys(self.known_hosts)
        else:
            client.load_system_host_keys()
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
        try:
            connect_kw: dict = {"hostname": host, "username": self.user, "timeout": 15.0}
            if self.key_path:
                connect_kw["key_filename"] = self.key_path
            elif self.password:
                connect_kw["password"] = self.password
            client.connect(**connect_kw)
            _, stdout, stderr = client.exec_command(script, timeout=300.0)
            code = stdout.channel.recv_exit_status()
            out = stdout.read().decode("utf-8", errors="replace") + stderr.read().decode("utf-8", errors="replace")
            tail = "\n".join(out.splitlines()[-200:])
            return ("done" if code == 0 else "failed"), tail
        finally:
            client.close()

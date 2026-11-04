from __future__ import annotations

import ipaddress
import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import psutil

from app.config import MAX_REQUEST_BODY_BYTES, MAX_RESPONSE_BODY_BYTES

logger = logging.getLogger("mapi.proxy.manager")


def private_ipv4_addresses() -> list[str]:
    addresses: set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET, socket.SOCK_STREAM):
            address = info[4][0]
            if ipaddress.ip_address(address).is_private and not address.startswith("127."):
                addresses.add(address)
    except OSError:
        logger.exception("Could not enumerate local network addresses")
    return sorted(addresses)


def validate_listener_address(host: str) -> str:
    try:
        address = ipaddress.ip_address(host)
    except ValueError as exc:
        raise ValueError("Choose a listed private IPv4 address; hostnames and wildcard addresses are not allowed.") from exc
    if address.version != 4 or not address.is_private or address.is_loopback or address.is_unspecified:
        raise ValueError("Proxy must bind to a private, non-loopback IPv4 address.")
    if host not in private_ipv4_addresses():
        raise ValueError("The selected private IPv4 address is not assigned to this PC.")
    return host


def _rotate_log(path: Path, max_bytes: int = 5 * 1024 * 1024, keep: int = 3) -> None:
    """Keeps mitmdump.log bounded: rotated to .1..keep before each start once it exceeds max_bytes."""
    try:
        if not path.exists() or path.stat().st_size < max_bytes:
            return
        for index in range(keep - 1, 0, -1):
            older = path.with_name(f"{path.name}.{index}")
            if older.exists():
                older.replace(path.with_name(f"{path.name}.{index + 1}"))
        path.replace(path.with_name(f"{path.name}.1"))
    except OSError:
        logger.exception("Could not rotate %s", path)


class ProxyManager:
    def __init__(self, repo_root: Path) -> None:
        self.repo_root = repo_root
        self.process: subprocess.Popen[str] | None = None
        self.host: str | None = None
        self.port: int | None = None
        self.session_id: int | None = None
        self.error: str | None = None
        self.log_path: Path | None = None
        self.state_path = repo_root / "data" / "proxy-process.json"
        self._saved_state = self._read_saved_state()
        self._lock = threading.RLock()

    def start(
        self, host: str, port: int, session_id: int, extra_redact_keys: list[str] | tuple[str, ...] = ()
    ) -> dict[str, Any]:
        with self._lock:
            if self.process and self.process.poll() is None:
                if (self.host, self.port, self.session_id) == (host, port, session_id):
                    return self.status()
                raise RuntimeError("Proxy is already running. Stop it before changing its address or capture session.")
            managed = self._saved_process()
            if managed is not None:
                if (self.host, self.port, self.session_id) == (host, port, session_id):
                    return self.status()
                raise RuntimeError("A managed proxy is already running. Stop it before changing its address or session.")
            if self._saved_state is not None or self.state_path.exists():
                raise RuntimeError(
                    self.error or f"Could not safely verify saved proxy state at {self.state_path}; no new proxy was started."
                )
            self.process = None
            self._saved_state = None
            self.error = None
            host = validate_listener_address(host)
            if not 1 <= port <= 65535:
                raise ValueError("Port must be between 1 and 65535.")
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                        probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                    probe.bind((host, port))
            except OSError as exc:
                if getattr(exc, "winerror", None) == 10048 or exc.errno in {48, 98, 10048}:
                    self.error = f"Port {port} is already in use on {host}. Choose another proxy port or close the conflicting service."
                    raise RuntimeError(self.error) from exc
                raise RuntimeError(f"Cannot bind proxy to {host}:{port}: {exc}") from exc

            capture_path = self.repo_root / "data" / "proxy-flow-capture.jsonl"
            log_dir = self.repo_root / "data" / "logs"
            mitm_dir = self.repo_root / "data" / "mitmproxy"
            capture_path.parent.mkdir(parents=True, exist_ok=True)
            log_dir.mkdir(parents=True, exist_ok=True)
            mitm_dir.mkdir(parents=True, exist_ok=True)

            mitmdump = Path(sys.prefix) / "Scripts" / "mitmdump.exe"
            if not mitmdump.exists():
                installed = shutil.which("mitmdump")
                if not installed:
                    raise RuntimeError("mitmdump.exe was not found. Run scripts\\setup.ps1 to install backend requirements.")
                mitmdump = Path(installed)

            self.log_path = log_dir / "mitmdump.log"
            _rotate_log(self.log_path)
            command = [
                str(mitmdump),
                "--listen-host", host,
                "--listen-port", str(port),
                "--mode", "regular",
                "--set", f"confdir={mitm_dir}",
                "--set", "ssl_insecure=false",
                "--set", "connection_strategy=lazy",
                "-s", str(Path(__file__).resolve().parent / "addon.py"),
                "-q",
            ]
            environment = os.environ.copy()
            environment.update({
                "MAPI_CAPTURE_PATH": str(capture_path),
                "MAPI_SESSION_ID": str(session_id),
                "MAPI_MAX_BODY_BYTES": str(max(MAX_REQUEST_BODY_BYTES, MAX_RESPONSE_BODY_BYTES)),
                "MAPI_EXTRA_REDACT_KEYS": ",".join(key.replace(",", "") for key in extra_redact_keys),
            })
            try:
                with self.log_path.open("a", encoding="utf-8") as log_file:
                    self.process = subprocess.Popen(
                        command,
                        cwd=str(self.repo_root),
                        stdin=subprocess.DEVNULL,
                        stdout=log_file,
                        stderr=subprocess.STDOUT,
                        text=True,
                        env=environment,
                        shell=False,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
            except OSError as exc:
                self.error = f"Unable to start mitmdump: {exc}"
                logger.exception("Failed to start mitmdump")
                raise RuntimeError(self.error) from exc

            self.host = host
            self.port = port
            self.session_id = session_id
            self._saved_state = {
                "pid": self.process.pid,
                "host": host,
                "port": port,
                "session_id": session_id,
                "executable": str(mitmdump.resolve()),
            }
            try:
                self._write_saved_state()
            except OSError as exc:
                self.process.terminate()
                self.process.wait(timeout=5)
                self.process = None
                self.error = f"Could not persist managed proxy state: {exc}"
                raise RuntimeError(self.error) from exc
            if not self._wait_until_ready():
                return_code = self.process.poll() if self.process else None
                log_text = self.read_logs().lower()
                if (
                    "address already in use" in log_text
                    or "only one usage of each socket address" in log_text
                    or "winerror 10048" in log_text
                ):
                    self.error = (
                        f"Port {port} is already in use on {host}. Choose another proxy port or close the conflicting service."
                    )
                else:
                    self.error = (
                        f"mitmdump exited during startup (exit code {return_code}). "
                        f"Inspect {self.log_path} for details and check Windows Firewall."
                    )
                if self.process and self.process.poll() is None:
                    self.process.terminate()
                    try:
                        self.process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        self.process.kill()
                        self.process.wait(timeout=5)
                self.process = None
                self._clear_saved_state()
                logger.error(self.error)
                raise RuntimeError(self.error)
            return self.status()

    def _wait_until_ready(self) -> bool:
        assert self.process is not None
        for _ in range(30):
            if self.process.poll() is not None:
                return False
            try:
                with socket.create_connection((self.host, self.port), timeout=0.15):
                    return True
            except OSError:
                threading.Event().wait(0.1)
        return False

    def stop(self) -> dict[str, Any]:
        with self._lock:
            if self.process is not None:
                process = self.process
                stopped = process.poll() is None
                if stopped:
                    try:
                        process.terminate()
                        process.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
                    except OSError as exc:
                        self.error = f"Unable to stop mitmdump cleanly: {exc}"
                        logger.exception("Failed to stop mitmdump")
                        raise RuntimeError(self.error) from exc
                self.process = None
                self._clear_saved_state()
                return {"status": "stopped", "running": False, "stopped": stopped}

            process = self._saved_process()
            if process is None:
                if self._saved_state is not None or self.state_path.exists():
                    raise RuntimeError(
                        self.error or f"Could not safely verify saved proxy state at {self.state_path}; process was not stopped."
                    )
                self._clear_saved_state()
                return self.status()
            try:
                process.terminate()
                process.wait(timeout=8)
            except psutil.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            except (psutil.AccessDenied, psutil.Error) as exc:
                self.error = f"Unable to stop the managed mitmdump process safely: {exc}"
                logger.exception("Failed to stop recovered mitmdump process")
                raise RuntimeError(self.error) from exc
            self._clear_saved_state()
            return {"status": "stopped", "running": False, "stopped": True}

    def status(self) -> dict[str, Any]:
        with self._lock:
            process = self.process
            if process is not None:
                running = process.poll() is None
                if not running and self.error is None:
                    self.error = (
                        f"mitmdump exited unexpectedly (code {process.returncode}). "
                        f"Inspect {self.log_path} for details."
                    )
                    self._clear_saved_state()
                pid = process.pid if running else None
            else:
                managed = self._saved_process()
                running = managed is not None
                pid = managed.pid if managed is not None else None
            return {
                "status": "running" if running else ("error" if self.error else "stopped"),
                "running": running,
                "host": self.host,
                "port": self.port,
                "session_id": self.session_id,
                "pid": pid,
                "error": self.error,
                "log_path": str(self.log_path) if self.log_path else None,
                "active_connections": self._active_connections(pid) if running else None,
                "ca_certificate_present": (self.repo_root / "data" / "mitmproxy" / "mitmproxy-ca-cert.pem").exists(),
            }

    def _active_connections(self, pid: int | None) -> int | None:
        """Established client connections to the listener; None when Windows denies the lookup."""
        if pid is None or self.port is None:
            return None
        try:
            connections = psutil.Process(pid).net_connections(kind="tcp")
        except (psutil.Error, OSError):
            return None
        return sum(
            1
            for item in connections
            if item.status == psutil.CONN_ESTABLISHED and item.laddr and item.laddr.port == self.port
        )

    def _read_saved_state(self) -> dict[str, Any] | None:
        if not self.state_path.exists():
            return None
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
            self.host = str(state["host"])
            self.port = int(state["port"])
            self.session_id = int(state["session_id"])
            self.log_path = self.repo_root / "data" / "logs" / "mitmdump.log"
            return state
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
            logger.exception("Managed proxy state file is invalid; manual verification may be required")
            self.error = f"Managed proxy state is invalid. Inspect {self.state_path} before starting another proxy."
            return None

    def _saved_process(self) -> psutil.Process | None:
        state = self._saved_state
        if state is None:
            return None
        try:
            process = psutil.Process(int(state["pid"]))
            executable = str(Path(process.exe()).resolve()).casefold()
            expected_executable = str(Path(state["executable"]).resolve()).casefold()
            arguments = [argument.casefold() for argument in process.cmdline()]
        except psutil.NoSuchProcess:
            self._clear_saved_state()
            return None
        except (psutil.AccessDenied, psutil.Error, OSError, KeyError, TypeError, ValueError) as exc:
            self.error = f"Could not verify the managed proxy process safely: {exc}"
            logger.exception("Unable to verify persisted proxy PID")
            return None

        addon_path = str(Path(__file__).resolve().parent / "addon.py").casefold()
        host = str(state.get("host", "")).casefold()
        port = str(state.get("port", ""))
        argument_pairs = {
            (arguments[index], arguments[index + 1])
            for index in range(len(arguments) - 1)
        }
        if (
            executable != expected_executable
            or ("-s", addon_path) not in argument_pairs
            or ("--listen-host", host) not in argument_pairs
            or ("--listen-port", port) not in argument_pairs
        ):
            self.error = (
                f"PID {state.get('pid')} no longer matches the saved mitmdump command; it was not attached to or stopped."
            )
            logger.error(self.error)
            return None
        return process

    def _write_saved_state(self) -> None:
        if self._saved_state is None:
            return
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.state_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self._saved_state), encoding="utf-8")
        temporary.replace(self.state_path)

    def _clear_saved_state(self) -> None:
        self._saved_state = None
        try:
            self.state_path.unlink(missing_ok=True)
        except OSError:
            logger.exception("Could not remove managed proxy state file")

    def clear_logs(self) -> int:
        """Empties mitmdump.log and deletes its rotations. Refuses while the proxy is writing to it."""
        with self._lock:
            if self.status()["running"]:
                raise RuntimeError("Stop the proxy before clearing its logs.")
            cleared = 0
            for path in (self.repo_root / "data" / "logs").glob("mitmdump.log*"):
                try:
                    if path.name == "mitmdump.log":
                        path.write_bytes(b"")
                    else:
                        path.unlink()
                    cleared += 1
                except OSError:
                    logger.exception("Could not clear %s", path)
            return cleared

    def read_logs(self, max_bytes: int = 16000) -> str:
        if not self.log_path or not self.log_path.exists():
            return ""
        with self.log_path.open("rb") as handle:
            handle.seek(max(0, self.log_path.stat().st_size - max_bytes))
            return handle.read(max_bytes).decode("utf-8", errors="replace")

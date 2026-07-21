#!/usr/bin/env python3
"""
client.py — Client for LimeSurvey 6's RemoteControl 2 (LSRC2) JSON-RPC API.
No external dependencies (uses the standard library's urllib).

Responsibilities:
  - ALWAYS talk over the API's JSON interface (Content-Type: application/json,
    JSON-RPC 2.0 protocol with POSITIONAL parameters).
  - Transparently manage the session key: authenticates with the environment's
    credentials, caches the key and reuses it; if the session expires (the API
    responds "Invalid session key"), it reauthenticates and retries once.
  - Normalize errors: on failure, LSRC2 functions return a dict with 'status'
    (and sometimes 'error_code'). The client detects that shape and raises
    LimeSurveyError with an actionable message.

The MCP server (server.py) uses this client; it can also be used standalone
from other Python code.
"""

from __future__ import annotations

import base64
import json
import os
import ssl
import urllib.request
import urllib.error
from typing import Any, List, Optional


class LimeSurveyError(Exception):
    """Actionable error returned by the API or by the transport layer."""

    def __init__(self, message: str, *, error_code: Optional[str] = None, method: Optional[str] = None):
        self.error_code = error_code
        self.method = method
        super().__init__(message)


# Statuses the API returns in 'status' that are NOT an error (success).
_OK_STATUSES = {"OK"}


def _looks_like_error(result: Any) -> bool:
    """Detects whether a `result` has the shape of an LSRC2 error.

    Conservative rule to avoid confusing legitimate results:
      - dict with 'error_code'  -> error (LS6 adds it on failures), or
      - dict whose ONLY key is 'status' and it isn't 'OK'
        (e.g. {'status': 'Invalid session key'} / {'status': 'No permission'}).
    A {'status': 'OK'} is success; a multi-key dict without error_code (e.g. the
    get_summary payload) is NOT treated as an error.
    """
    if not isinstance(result, dict):
        return False
    if "error_code" in result:
        return True
    keys = set(result.keys())
    if keys == {"status"} and result.get("status") not in _OK_STATUSES:
        return True
    return False


def _is_invalid_session(result: Any) -> bool:
    return (
        isinstance(result, dict)
        and isinstance(result.get("status"), str)
        and "invalid session key" in result["status"].lower()
    )


class LimeSurveyClient:
    def __init__(
        self,
        url: str,
        username: str,
        password: str,
        auth_plugin: str = "Authdb",
        timeout: float = 30.0,
        verify_ssl: bool = True,
    ):
        if not url:
            raise LimeSurveyError(
                "Missing RemoteControl endpoint URL. Set LIMESURVEY_URL in the .env "
                "(e.g. https://your-server/index.php/admin/remotecontrol)."
            )
        if not username or not password:
            raise LimeSurveyError(
                "Missing credentials. Set LIMESURVEY_USERNAME and LIMESURVEY_PASSWORD in the .env."
            )
        self.url = url
        self.username = username
        self.password = password
        self.auth_plugin = auth_plugin or "Authdb"
        self.timeout = timeout
        self.verify_ssl = verify_ssl
        self._session_key: Optional[str] = None
        self._req_id = 0

    # --- Factory from environment variables (loaded by server.py via dotenv) ---
    @classmethod
    def from_env(cls) -> "LimeSurveyClient":
        def _bool(name: str, default: bool) -> bool:
            v = os.environ.get(name)
            if v is None:
                return default
            return v.strip().lower() not in ("0", "false", "no", "off", "")

        return cls(
            url=os.environ.get("LIMESURVEY_URL", "").strip(),
            username=os.environ.get("LIMESURVEY_USERNAME", "").strip(),
            password=os.environ.get("LIMESURVEY_PASSWORD", ""),
            auth_plugin=os.environ.get("LIMESURVEY_AUTH_PLUGIN", "Authdb").strip() or "Authdb",
            timeout=float(os.environ.get("LIMESURVEY_TIMEOUT", "30") or "30"),
            verify_ssl=_bool("LIMESURVEY_VERIFY_SSL", True),
        )

    # --- Low-level JSON-RPC transport -----------------------------------------
    def _raw_rpc(self, method: str, params: List[Any]) -> Any:
        self._req_id += 1
        payload = json.dumps({"method": method, "params": params, "id": self._req_id}).encode("utf-8")
        req = urllib.request.Request(
            self.url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Connection": "close",
                "User-Agent": "limesurvey-ai-boost-mcp/1.0",
            },
            method="POST",
        )
        ctx = None
        if self.url.lower().startswith("https") and not self.verify_ssl:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=ctx) as resp:
                body = resp.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "replace")[:500]
            except Exception:
                pass
            raise LimeSurveyError(
                f"HTTP {e.code} calling '{method}'. Check LIMESURVEY_URL (does it point to "
                f".../admin/remotecontrol?). Detail: {detail}",
                method=method,
            ) from e
        except urllib.error.URLError as e:
            raise LimeSurveyError(
                f"Could not connect to LimeSurvey at {self.url}: {e.reason}. "
                f"Check the URL, the network, and that RemoteControl is enabled (JSON-RPC).",
                method=method,
            ) from e

        try:
            data = json.loads(body)
        except json.JSONDecodeError as e:
            raise LimeSurveyError(
                f"Non-JSON response from '{method}'. Does the URL point to the RemoteControl "
                f"endpoint and is the JSON-RPC interface enabled? First bytes: {body[:200]!r}",
                method=method,
            ) from e

        # Error at the JSON-RPC protocol level.
        if data.get("error") is not None:
            err = data["error"]
            msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
            raise LimeSurveyError(f"JSON-RPC error in '{method}': {msg}", method=method)
        return data.get("result")

    # --- Session ---------------------------------------------------------------
    def authenticate(self, force: bool = False) -> str:
        """Obtains (or refreshes) the session key and caches it."""
        if self._session_key and not force:
            return self._session_key
        result = self._raw_rpc("get_session_key", [self.username, self.password, self.auth_plugin])
        # Success: string. Failure: dict with 'status' (invalid credentials).
        if isinstance(result, str) and result:
            self._session_key = result
            return result
        status = result.get("status") if isinstance(result, dict) else str(result)
        raise LimeSurveyError(
            f"Could not authenticate with LimeSurvey: {status}. Check LIMESURVEY_USERNAME, "
            f"LIMESURVEY_PASSWORD, and LIMESURVEY_AUTH_PLUGIN.",
            error_code="ERR_INVALID_CREDENTIALS",
            method="get_session_key",
        )

    def release(self) -> None:
        """Releases the active session (best-effort)."""
        if self._session_key:
            try:
                self._raw_rpc("release_session_key", [self._session_key])
            except Exception:
                pass
            self._session_key = None

    # --- High-level invocation ---------------------------------------------
    def invoke(self, method: str, params: List[Any], needs_session: bool = True) -> Any:
        """Calls an RPC method.

        If needs_session=True, injects the session key as the first positional
        parameter. If the API responds "Invalid session key", it reauthenticates
        and retries once. Raises LimeSurveyError if the result has the shape of
        an LSRC2 error.
        """
        if not needs_session:
            result = self._raw_rpc(method, params)
            return self._check_result(result, method)

        key = self.authenticate()
        result = self._raw_rpc(method, [key] + params)
        if _is_invalid_session(result):
            key = self.authenticate(force=True)
            result = self._raw_rpc(method, [key] + params)
        return self._check_result(result, method)

    def _check_result(self, result: Any, method: str) -> Any:
        if _looks_like_error(result):
            status = result.get("status", "error") if isinstance(result, dict) else str(result)
            code = result.get("error_code") if isinstance(result, dict) else None
            raise LimeSurveyError(
                f"LimeSurvey rejected '{method}': {status}"
                + (f" (error_code={code})" if code else ""),
                error_code=code,
                method=method,
            )
        return result

    # --- base64 utilities ---------------------------------------------------
    @staticmethod
    def encode_file(path: str) -> str:
        with open(path, "rb") as f:
            return base64.b64encode(f.read()).decode("ascii")

    @staticmethod
    def decode_to_file(b64: str, path: str) -> int:
        raw = base64.b64decode(b64)
        with open(path, "wb") as f:
            f.write(raw)
        return len(raw)

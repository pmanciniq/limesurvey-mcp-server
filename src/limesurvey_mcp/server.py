#!/usr/bin/env python3
"""
server.py — MCP (Model Context Protocol) server for LimeSurvey 6's
RemoteControl 2 (LSRC2) API, ALWAYS using the JSON-RPC interface.

Exposes one MCP tool per API method (defined in remote_methods.py), plus a
diagnostic tool, `limesurvey_connection_test`. Features:

  - Automatic session handling: credentials come from the .env; the session
    key is obtained, cached, and renewed automatically. The agent does NOT
    handle session keys.
  - File handling:
      * Import/upload methods (import_survey, import_group, import_question,
        upload_file) accept `file_path` (local path); the server reads the
        file, base64-encodes it, and infers the type from the extension when
        applicable.
      * Export methods (export_responses, export_responses_by_token,
        export_statistics) accept `output_path`; the server decodes the
        base64 and saves the file, returning the path (avoids dumping base64
        into the context).
  - Actionable errors: API failures are returned with a clear message.

Transport: stdio (local server). After installing the package
(`pipx install limesurvey-mcp` or `pip install limesurvey-mcp`), run it with
the `limesurvey-mcp-server` entry point, or equivalently with
`python3 -m limesurvey_mcp.server`.
Requires: mcp>=1.2, python-dotenv (declared in pyproject.toml) and a
configuration source (.env or environment variables) with the LimeSurvey
credentials.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

# Load .env. The package is installed via pip/pipx into an isolated
# environment, so there's no longer a "neighboring" project folder next to
# the code to look for the .env in (unlike when it lived embedded in the
# skill). Search order:
#   1. LIMESURVEY_MCP_ENV_FILE  — explicit path to a specific .env file.
#   2. LIMESURVEY_MCP_HOME/.env — the server's working folder (recommended;
#      it's the same variable the skill's installer uses to know where it
#      left the config when running `pipx install`).
#   3. ~/.config/limesurvey-mcp/.env — default if none of the above is set.
#   4. ./.env (cwd)             — convenience for local development.
# If no file exists, it doesn't fail: the variables may already be exported
# in the environment (e.g. from the "env" block of the MCP client config),
# which is the recommended alternative if you don't want a .env on disk.
try:
    from dotenv import load_dotenv

    _candidates = []
    _explicit = os.environ.get("LIMESURVEY_MCP_ENV_FILE")
    if _explicit:
        _candidates.append(Path(_explicit).expanduser())
    _home = os.environ.get("LIMESURVEY_MCP_HOME")
    if _home:
        _candidates.append(Path(_home).expanduser() / ".env")
    _candidates.append(Path.home() / ".config" / "limesurvey-mcp" / ".env")
    _candidates.append(Path.cwd() / ".env")

    for _candidate in _candidates:
        if _candidate.exists():
            load_dotenv(_candidate)
            break
except Exception:
    pass  # dotenv is optional; variables may come directly from the environment

import mcp.types as types
from mcp.server import Server
from mcp.server.stdio import stdio_server

# Support running as a module (`python -m limesurvey_mcp.server`) and as a standalone script.
try:
    from .client import LimeSurveyClient, LimeSurveyError
    from .remote_methods import METHODS, METHODS_BY_NAME, json_schema_type
except ImportError:  # run as a standalone script
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from client import LimeSurveyClient, LimeSurveyError  # type: ignore
    from remote_methods import METHODS, METHODS_BY_NAME, json_schema_type  # type: ignore


SERVER_NAME = "limesurvey-remotecontrol"
CONNECTION_TEST_TOOL = "limesurvey_connection_test"

_EXT_TO_TYPE = {
    ".lss": "lss", ".csv": "csv", ".txt": "txt", ".lsa": "lsa",
    ".lsg": "lsg", ".lsq": "lsq", ".xls": "xls",
}

# Lazy client: the server starts even if the .env is missing; the error is
# reported in an actionable way when the first tool is used.
_client: Optional[LimeSurveyClient] = None


def get_client() -> LimeSurveyClient:
    global _client
    if _client is None:
        _client = LimeSurveyClient.from_env()
    return _client


# --------------------------------------------------------------------------- #
#  Building input schemas from the registry
# --------------------------------------------------------------------------- #
def build_input_schema(m) -> dict:
    props: Dict[str, Any] = {}
    required: List[str] = []
    for p in m.params:
        schema = json_schema_type(p.jtype)
        schema = {**schema, "description": p.desc} if p.desc else schema
        props[p.name] = schema
        # The file-content parameter and its inferable type parameter are not
        # mandatory at the schema level (they're validated at runtime, since
        # `file_path` is an alternative).
        soft = p.name in (m.file_input_param, m.infer_type_param)
        if p.required and not soft:
            required.append(p.name)

    if m.file_input_param:
        props["file_path"] = {
            "type": "string",
            "description": "Local path to a file. If given, the server reads it and "
                           "base64-encodes it automatically (alternative to passing the content directly).",
        }
    if m.file_output:
        props["output_path"] = {
            "type": "string",
            "description": "Local path where the exported file should be saved. If given, the "
                           "server decodes the base64 and returns the path instead of the raw content.",
        }

    schema: Dict[str, Any] = {"type": "object", "properties": props}
    if required:
        schema["required"] = required
    return schema


def build_tool(m) -> types.Tool:
    ann = types.ToolAnnotations(
        readOnlyHint=bool(m.read_only),
        destructiveHint=bool(m.destructive),
        idempotentHint=False,
        openWorldHint=True,
    )
    return types.Tool(
        name=m.name,
        description=m.summary,
        inputSchema=build_input_schema(m),
        annotations=ann,
    )


def connection_test_tool() -> types.Tool:
    return types.Tool(
        name=CONNECTION_TEST_TOOL,
        description="Verify configuration and connectivity with LimeSurvey: authenticates with the "
                    ".env credentials and returns the site name and the number of visible surveys. "
                    "Use it before operating if you're not sure the connection works.",
        inputSchema={"type": "object", "properties": {}},
        annotations=types.ToolAnnotations(readOnlyHint=True, openWorldHint=True),
    )


# --------------------------------------------------------------------------- #
#  Call dispatch
# --------------------------------------------------------------------------- #
def _infer_type_from_path(path: str) -> Optional[str]:
    return _EXT_TO_TYPE.get(Path(path).suffix.lower())


def build_positional(m, args: Dict[str, Any]) -> List[Any]:
    """Builds the list of POSITIONAL parameters for the JSON-RPC call.

    Fills gaps with the API's defaults when the user sets a later optional
    parameter while omitting an earlier one (the API is positional).
    """
    provided = {p.name: args[p.name] for p in m.params if p.name in args and args[p.name] is not None}

    # Validate required parameters (after resolving file_path -> content).
    for p in m.params:
        if p.required and p.name not in provided:
            raise LimeSurveyError(f"Missing required parameter '{p.name}' for '{m.name}'.", method=m.name)

    last = -1
    for i, p in enumerate(m.params):
        if p.required or p.name in provided:
            last = i
    out: List[Any] = []
    for i in range(last + 1):
        p = m.params[i]
        out.append(provided[p.name] if p.name in provided else p.default)
    return out


def run_method(m, args: Dict[str, Any]) -> Any:
    args = dict(args)

    # --- File input (import_*/upload_file) ---
    if m.file_input_param and args.get("file_path"):
        fp = args.pop("file_path")
        if not os.path.isfile(fp):
            raise LimeSurveyError(f"The file given in file_path does not exist: {fp}", method=m.name)
        args[m.file_input_param] = LimeSurveyClient.encode_file(fp)
        if m.infer_type_param and not args.get(m.infer_type_param):
            inferred = _infer_type_from_path(fp)
            if inferred:
                args[m.infer_type_param] = inferred
        # upload_file: fill in the file name from the path if missing.
        if m.name == "upload_file" and not args.get("sFileName"):
            args["sFileName"] = Path(fp).name
    elif "file_path" in args:
        args.pop("file_path")  # ignore if the method doesn't use it

    output_path = args.pop("output_path", None) if m.file_output else None

    positional = build_positional(m, args)
    result = get_client().invoke(m.name, positional, needs_session=m.needs_session)

    # --- File output (export_*) ---
    if m.file_output and output_path and isinstance(result, str):
        n = LimeSurveyClient.decode_to_file(result, output_path)
        return {"saved_to": os.path.abspath(output_path), "bytes": n}
    return result


def run_connection_test() -> Any:
    client = get_client()
    client.authenticate()
    out: Dict[str, Any] = {"authenticated": True, "url": client.url}
    try:
        out["site_name"] = client.invoke("get_site_settings", ["sitename"])
    except LimeSurveyError:
        pass  # get_site_settings requires super-admin; not critical
    try:
        surveys = client.invoke("list_surveys", [])
        out["survey_count"] = len(surveys) if isinstance(surveys, list) else surveys
    except LimeSurveyError as e:
        out["survey_count_error"] = str(e)
    return out


# --------------------------------------------------------------------------- #
#  MCP server
# --------------------------------------------------------------------------- #
server = Server(SERVER_NAME)


@server.list_tools()
async def list_tools() -> List[types.Tool]:
    tools = [connection_test_tool()]
    tools.extend(build_tool(m) for m in METHODS)
    return tools


@server.call_tool()
async def call_tool(name: str, arguments: Optional[Dict[str, Any]]) -> List[types.TextContent]:
    args = arguments or {}
    try:
        if name == CONNECTION_TEST_TOOL:
            result = await asyncio.to_thread(run_connection_test)
        else:
            m = METHODS_BY_NAME.get(name)
            if m is None:
                raise LimeSurveyError(f"Unknown method: '{name}'.")
            result = await asyncio.to_thread(run_method, m, args)
        text = json.dumps(result, ensure_ascii=False, indent=2, default=str)
        return [types.TextContent(type="text", text=text)]
    except LimeSurveyError as e:
        return [types.TextContent(type="text", text=f"ERROR: {e}")]
    except Exception as e:  # noqa: BLE001 - clear error surface for the agent
        return [types.TextContent(type="text", text=f"Unexpected ERROR in '{name}': {e}")]


async def _amain() -> None:
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main() -> None:
    asyncio.run(_amain())


if __name__ == "__main__":
    main()

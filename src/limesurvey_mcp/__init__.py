"""MCP server for LimeSurvey 6's RemoteControl 2 (JSON-RPC) API."""
from .client import LimeSurveyClient, LimeSurveyError

__version__ = "1.0.5"

__all__ = ["LimeSurveyClient", "LimeSurveyError", "__version__"]

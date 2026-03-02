"""Shared OAuth module - reuses tokens from the Gmail MCP server."""

import os
import json
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.labels",
]

MCP_CREDENTIALS_PATH = os.path.expanduser("~/.gmail-mcp/credentials.json")
MCP_OAUTH_KEYS_PATH = os.path.expanduser("~/.gmail-mcp/gcp-oauth.keys.json")


def get_credentials() -> Credentials:
    """Load and refresh OAuth credentials from the MCP server's token file."""
    if not os.path.exists(MCP_CREDENTIALS_PATH):
        raise FileNotFoundError(
            f"No credentials found at {MCP_CREDENTIALS_PATH}. "
            "Run 'npx @shinzolabs/gmail-mcp auth' first."
        )

    with open(MCP_CREDENTIALS_PATH) as f:
        token_data = f.read()

    # The MCP server stores tokens in various formats; handle both
    data = json.loads(token_data)

    # If the file has a "tokens" wrapper (shinzolabs format)
    if "tokens" in data:
        token_info = data["tokens"]
        if isinstance(token_info, list) and len(token_info) > 0:
            token_info = token_info[0]
    else:
        token_info = data

    # Load client_id/client_secret from the OAuth keys file for refresh
    client_id = token_info.get("client_id")
    client_secret = token_info.get("client_secret")

    if not client_id and os.path.exists(MCP_OAUTH_KEYS_PATH):
        with open(MCP_OAUTH_KEYS_PATH) as f:
            keys = json.loads(f.read())
            installed = keys.get("installed", keys.get("web", {}))
            client_id = installed.get("client_id")
            client_secret = installed.get("client_secret")

    creds = Credentials(
        token=token_info.get("access_token", token_info.get("token")),
        refresh_token=token_info.get("refresh_token"),
        token_uri=token_info.get("token_uri", "https://oauth2.googleapis.com/token"),
        client_id=client_id,
        client_secret=client_secret,
        scopes=SCOPES,
    )

    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        _save_refreshed_token(creds, data)

    return creds


def _save_refreshed_token(creds: Credentials, original_data: dict):
    """Persist the refreshed access token back to the MCP credentials file."""
    if "tokens" in original_data:
        tokens = original_data["tokens"]
        target = tokens[0] if isinstance(tokens, list) else tokens
    else:
        target = original_data

    if "access_token" in target:
        target["access_token"] = creds.token
    elif "token" in target:
        target["token"] = creds.token

    with open(MCP_CREDENTIALS_PATH, "w") as f:
        json.dump(original_data, f, indent=2)


def get_gmail_service():
    """Build and return an authenticated Gmail API service."""
    creds = get_credentials()
    return build("gmail", "v1", credentials=creds)

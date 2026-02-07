"""Snowflake client helper.

Goal: allow USERNAME_PASSWORD_MFA to be used once per session.
We create a live connection and reuse it until logout.
"""

from __future__ import annotations

from typing import Any

from cryptography.hazmat.primitives import serialization


def connect_snowflake(creds: dict[str, Any]):
    """Create a snowflake.connector connection from stored credentials."""
    import snowflake.connector

    connect_kwargs: dict[str, Any] = {
        "account": creds.get("account", ""),
        "user": creds.get("username", ""),
        # Keep session alive so we don't re-auth repeatedly
        "client_session_keep_alive": True,
        # Avoid keyring/token caching issues on Windows; we reuse the live
        # connection in-memory for the session instead.
        "client_store_temporary_credential": False,
        "client_request_mfa_token": False,
        "login_timeout": 30,
    }

    # Optional context
    if creds.get("database"):
        connect_kwargs["database"] = creds.get("database")
    if creds.get("warehouse"):
        connect_kwargs["warehouse"] = creds.get("warehouse")
    if creds.get("role"):
        connect_kwargs["role"] = creds.get("role")
    if creds.get("schema_name"):
        connect_kwargs["schema"] = creds.get("schema_name")

    if creds.get("private_key_pem"):
        pkey = serialization.load_pem_private_key(
            creds.get("private_key_pem", "").encode("utf-8"),
            password=(
                creds.get("private_key_passphrase", "").encode("utf-8")
                if creds.get("private_key_passphrase")
                else None
            ),
        )
        connect_kwargs["private_key"] = pkey.private_bytes(
            encoding=serialization.Encoding.DER,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    else:
        connect_kwargs["password"] = creds.get("password", "")
        if creds.get("passcode"):
            connect_kwargs["authenticator"] = "USERNAME_PASSWORD_MFA"
            connect_kwargs["passcode"] = creds.get("passcode")

    return snowflake.connector.connect(**connect_kwargs)

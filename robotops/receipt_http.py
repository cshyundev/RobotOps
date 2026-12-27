"""Optional, explicit metadata publication to a configured v1 HTTP registry."""

import json
import os
from urllib.parse import urlsplit

import httpx

from .receipts import identifier

MAX_REPLY = 1024 * 1024


def endpoint(value):
    if not isinstance(value, str) or any(
        c.isspace() or ord(c) < 32 or c in "\\?#@" for c in value
    ):
        raise ValueError("Use a registry URL without credentials, query or fragment")
    try:
        url = urlsplit(value)
        if not url.hostname or url.port == 0 or url.scheme not in {"https", "http"}:
            raise ValueError
        if url.scheme == "http" and url.hostname not in {
            "localhost",
            "127.0.0.1",
            "::1",
        }:
            raise ValueError
        parsed = httpx.URL(value)
        if parsed.host != url.hostname or parsed.userinfo:
            raise ValueError
    except (ValueError, httpx.InvalidURL) as e:
        raise ValueError("Use HTTPS for a registry or HTTP on loopback only") from e
    return value.rstrip("/")


def _post(client, route, key, record):
    body = {"id": identifier(record), key: record}
    try:
        with client.stream("POST", route, json=body) as response:
            if not 200 <= response.status_code < 300:
                raise ValueError(f"Registry returned HTTP {response.status_code}")
            raw = bytearray()
            for chunk in response.iter_bytes():
                if len(raw) + len(chunk) > MAX_REPLY:
                    raise ValueError("Registry response too large")
                raw.extend(chunk)
        result = json.loads(raw)
    except (httpx.HTTPError, UnicodeError, json.JSONDecodeError) as e:
        raise ValueError("Registry request failed or returned invalid JSON") from e
    if not isinstance(result, dict):
        raise ValueError("Invalid registry response")
    return result


def publish(registry, receipt):
    url = endpoint(registry)
    token = os.environ.get("ROBOTOPS_REGISTRY_TOKEN", "")
    if (
        not token
        or not token.isascii()
        or not token.isprintable()
        or " " in token
        or not os.environ.get("ROBOTOPS_REGISTRY_URL")
        or url != endpoint(os.environ["ROBOTOPS_REGISTRY_URL"])
    ):
        raise ValueError(
            "Configure matching ROBOTOPS_REGISTRY_URL and ROBOTOPS_REGISTRY_TOKEN"
        )
    with httpx.Client(
        base_url=url + "/v1/",
        headers={"Authorization": "Bearer " + token},
        follow_redirects=False,
        trust_env=False,
        timeout=30,
    ) as client:
        for ref in receipt.refs:
            result = _post(client, "artifacts", "artifact", ref)
            if result.get("artifact_id") != identifier(ref):
                raise ValueError("Registry artifact ID mismatch")
        result = _post(client, "jobs", "receipt", receipt.job)
        expected = dict(
            job_id=receipt.job["job_id"],
            run_id=receipt.job["run_id"],
            job_release_id=receipt.id,
            outputs={
                "results": dict(
                    type="output", output_key="results", job_release_id=receipt.id
                )
            },
        )
        if type(result.get("replayed")) is not bool or result != dict(
            **expected, replayed=result["replayed"]
        ):
            raise ValueError("Registry receipt mismatch")
        return result

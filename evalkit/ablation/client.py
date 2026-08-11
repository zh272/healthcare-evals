"""Minimal Anthropic Messages client over stdlib HTTP.

`evalkit.models.claude.ClaudeModel` is the framework's normal path and depends on
the `anthropic` SDK. This ablation deliberately does not, so that reproducing the
headline numbers needs nothing but Python 3.10+, the repo, and an API key -- no
install step, no virtualenv, no version skew on the SDK. The request shape is the
public Messages API and is stable.

Retries cover the documented transient cases (429, 5xx, overloaded) with
exponential backoff and jitter; everything else raises immediately so a bad model
name or a bad key fails in the first second rather than after 30 items.
"""

from __future__ import annotations

import json
import os
import random
import ssl
import time
import urllib.error
import urllib.request

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"
RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504, 529}

# CA bundles to fall back on, in order, when the default SSL context ships no roots.
_CA_CANDIDATES = (
    "/etc/ssl/cert.pem",                    # macOS system bundle
    "/usr/local/etc/openssl/cert.pem",      # Homebrew openssl (Intel)
    "/opt/homebrew/etc/openssl@3/cert.pem",  # Homebrew openssl (Apple silicon)
    "/etc/ssl/certs/ca-certificates.crt",   # Debian/Ubuntu
    "/etc/pki/tls/certs/ca-bundle.crt",     # RHEL/Fedora
)


class AnthropicError(RuntimeError):
    pass


def build_ssl_context() -> ssl.SSLContext:
    """An SSL context with working roots, including on stock macOS Python.

    python.org macOS builds ship no CA bundle until the user runs
    `Install Certificates.command`, so `urllib` fails every HTTPS request with
    CERTIFICATE_VERIFY_FAILED. `requests` masks this by vendoring certifi; a
    stdlib-only client has to resolve the roots itself.
    """
    ctx = ssl.create_default_context()
    if ctx.get_ca_certs():
        return ctx

    candidates = []
    try:
        import certifi  # not a dependency; used only if the user happens to have it

        candidates.append(certifi.where())
    except ImportError:
        pass
    candidates.append(os.environ.get("SSL_CERT_FILE"))
    candidates.extend(_CA_CANDIDATES)

    for cafile in candidates:
        if not cafile or not os.path.exists(cafile):
            continue
        try:
            probe = ssl.create_default_context(cafile=cafile)
        except Exception:  # noqa: BLE001 - malformed bundle, try the next one
            continue
        if probe.get_ca_certs():
            return probe

    raise AnthropicError(
        "No usable CA certificates found, so HTTPS requests cannot be verified.\n"
        "On macOS this normally means the Python installer's certificate step was "
        "never run. Fix it with one of:\n"
        '  /Applications/Python\\ 3.x/Install\\ Certificates.command\n'
        "  pip install certifi\n"
        "  export SSL_CERT_FILE=/etc/ssl/cert.pem"
    )


class MiniAnthropic:
    def __init__(self, api_key: str, max_retries: int = 6, timeout: int = 120):
        if not api_key:
            raise AnthropicError(
                "No API key. Set ANTHROPIC_API_KEY in the environment before running."
            )
        self.api_key = api_key
        self.max_retries = max_retries
        self.timeout = timeout
        self.ssl_context = build_ssl_context()

    def complete(
        self,
        model: str,
        system: str | None,
        messages: list[dict],
        max_tokens: int = 2048,
        temperature: float = 0.0,
    ) -> dict:
        body = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": messages,
        }
        if system:
            body["system"] = system

        payload = json.dumps(body).encode()
        last_err: Exception | None = None

        for attempt in range(self.max_retries):
            req = urllib.request.Request(
                API_URL,
                data=payload,
                headers={
                    "content-type": "application/json",
                    "x-api-key": self.api_key,
                    "anthropic-version": API_VERSION,
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(
                    req, timeout=self.timeout, context=self.ssl_context
                ) as resp:
                    data = json.loads(resp.read())
                text = "".join(
                    b.get("text", "") for b in data.get("content", []) if b.get("type") == "text"
                )
                return {
                    "text": text,
                    "usage": data.get("usage", {}),
                    "stop_reason": data.get("stop_reason"),
                }
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="replace")[:400]
                if e.code not in RETRY_STATUS:
                    raise AnthropicError(f"HTTP {e.code}: {detail}") from e
                last_err = AnthropicError(f"HTTP {e.code}: {detail}")
            except urllib.error.URLError as e:
                # TLS/DNS failures are configuration, not congestion. Retrying them
                # burns minutes and buries the actual cause under a timeout.
                if isinstance(e.reason, ssl.SSLError):
                    raise AnthropicError(f"TLS failure, not retrying: {e.reason}") from e
                last_err = e
            except Exception as e:  # noqa: BLE001 - network layer, retry then surface
                last_err = e

            time.sleep(min(2 ** attempt, 30) * (0.5 + random.random()))

        raise AnthropicError(f"giving up after {self.max_retries} attempts: {last_err}")

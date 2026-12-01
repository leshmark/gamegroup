"""Shared request-parsing helpers used by multiple routers."""

from fastapi import Request


def extract_base_url(request: Request) -> str:
    """Reconstruct the public base URL the magic link should point at.

    Honours the X-Forwarded-* headers nginx sets on the /api proxy; a
    forwarded host of localhost/127.0.0.1 (a direct dev call) falls back to
    the request's own host with the forwarded port.
    """
    forwarded_proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    forwarded_host = request.headers.get("x-forwarded-host", request.url.hostname)
    forwarded_port = request.headers.get("x-forwarded-port")
    if forwarded_host and forwarded_host in ("localhost", "127.0.0.1"):
        forwarded_host = request.url.hostname
        return f"{forwarded_proto}://{forwarded_host}:{forwarded_port}"
    return f"{forwarded_proto}://{forwarded_host}"

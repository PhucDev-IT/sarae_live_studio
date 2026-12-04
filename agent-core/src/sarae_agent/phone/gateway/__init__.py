"""Studio Link v1 server inside Agent Core: pairing, the WSS link, TLS with a pinned self-signed certificate and file
downloads for Android Live Studio phones. ``StudioLinkServer`` implements ``sarae_agent.phone.api.PhoneLink``.

Ported from the sarae-ai-live-studio gateway (protocol, devices, link hub, controller, status tracker, TLS, assets);
its SRT streams, room connector, admin listener and environment settings are left out.
"""
from .server import StudioLinkServer

__all__ = ["StudioLinkServer"]

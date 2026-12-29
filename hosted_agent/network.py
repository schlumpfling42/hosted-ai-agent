"""An HTTP transport for addresses that users or models choose. It reaches only the public internet."""

import asyncio
import ipaddress
import socket

import httpx2

NAT64 = ipaddress.ip_network("64:ff9b::/96")


class PrivateAddressError(httpx2.ConnectError):
    pass


class PublicOnlyTransport(httpx2.AsyncHTTPTransport):
    """Checks the address and then connects to that same address, so a second DNS answer can't redirect it."""

    def __init__(self) -> None:
        # No idle connections: they are looked up by address, and one address can serve several host names.
        super().__init__(limits=httpx2.Limits(max_keepalive_connections=0))

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        host = request.url.host
        if request.url.scheme != "https":
            raise PrivateAddressError("The address must start with https://", request=request)
        address = await public_address(host, request.url.port or 443, request)
        extensions = {**request.extensions, "sni_hostname": host}
        pinned = httpx2.Request(
            request.method,
            request.url.copy_with(host=address),
            headers=request.headers,  # Still has the original Host.
            stream=request.stream,
            extensions=extensions,
        )
        response = await super().handle_async_request(pinned)
        response.request = request
        return response


async def public_address(host: str, port: int, request: httpx2.Request | None = None) -> str:
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        raise PrivateAddressError(f"Could not find {host}", request=request) from None
    addresses = [entry[4][0] for entry in found]
    if not addresses or not all(is_public(a) for a in addresses):
        raise PrivateAddressError(f"{host} is not on the public internet", request=request)
    return addresses[0]


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.partition("%")[0])
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast and not (ip.version == 6 and ip in NAT64)

import ipaddress

from django.conf import settings


def _parse_ip(value):
    try:
        return ipaddress.ip_address(value)
    except (TypeError, ValueError):
        return None


def is_trusted_proxy(address):
    parsed_address = _parse_ip(address)
    if parsed_address is None:
        return False
    return any(
        parsed_address in network
        for network in settings.TRUSTED_PROXY_NETWORKS
    )


def get_client_ip(request):
    remote_address = _parse_ip(request.META.get("REMOTE_ADDR"))
    if remote_address is None:
        return "unknown"
    remote_ip = str(remote_address)
    if not is_trusted_proxy(remote_ip):
        return remote_ip

    forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if not forwarded_for:
        return remote_ip
    try:
        forwarded_addresses = [
            ipaddress.ip_address(part.strip())
            for part in forwarded_for.split(",")
        ]
    except ValueError:
        return remote_ip
    for address in reversed(forwarded_addresses):
        if not is_trusted_proxy(address):
            return str(address)
    return remote_ip

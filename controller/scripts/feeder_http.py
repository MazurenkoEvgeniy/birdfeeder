"""HTTPS failover: alternate TCP addresses keep the original TLS identity."""
import http.client
import ipaddress
import json
import socket
import ssl
from urllib.error import HTTPError
from urllib.parse import urlsplit


class AddressHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, port, address, timeout):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self.address = address

    def connect(self):
        raw = socket.create_connection((self.address, self.port), timeout=6)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
            self.sock.settimeout(self.timeout)
        except BaseException:
            raw.close()
            raise


def request_json(cfg, path, payload=None, timeout=35):
    url = cfg['url'].rstrip('/') + path
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('HTTPS URL without embedded credentials required')
    addresses = [parsed.hostname]
    for address in cfg.get('fallback_ips', []):
        address = str(ipaddress.ip_address(address))
        if address not in addresses:
            addresses.append(address)
    body = None if payload is None else json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
    headers = {'Authorization': 'Bearer ' + cfg['token'], 'Content-Type': 'application/json'}
    target = parsed.path or '/'
    if parsed.query:
        target += '?' + parsed.query
    for index, address in enumerate(addresses):
        connection = AddressHTTPSConnection(parsed.hostname, parsed.port or 443, address, timeout)
        try:
            connection.request('GET' if body is None else 'POST', target, body, headers)
            response = connection.getresponse()
            if not 200 <= response.status < 300:
                raise HTTPError(url, response.status, response.reason, response.headers, None)
            result = json.loads(response.read())
            if index:
                print('HTTPS_FALLBACK_OK', flush=True)
            return result
        except HTTPError:
            raise
        except (OSError, http.client.HTTPException):
            if index == len(addresses) - 1:
                raise
        finally:
            connection.close()

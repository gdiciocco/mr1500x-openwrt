"""Request ACK(0) only. Never opens an image or sends any DATA packet."""
import argparse
import http.client
from html.parser import HTMLParser
import ipaddress
import json
import socket
import time

WRQ = b'\x00\x02connection-check.bin\x00octet\x00'


class RecoveryPage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.body = self.form = self.brand = False
        self.in_title = False
        self.title = ''

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'body' and attrs.get('id') == 'boot-body':
            self.body = True
        if tag == 'title':
            self.in_title = True
        if tag == 'form':
            self.form = self.form or (
                attrs.get('action', '').lstrip('/') == 'f2.htm'
                and attrs.get('method', '').lower() == 'post'
                and attrs.get('enctype', '').lower() == 'multipart/form-data')

    def handle_endtag(self, tag):
        if tag == 'title':
            self.in_title = False

    def handle_data(self, data):
        self.brand = self.brand or data.strip().upper() == 'MERCUSYS'
        if self.in_title:
            self.title += data


def verify_http(target, source, port=80):
    # Direct connection, no environment proxy; same source address as UDP.
    connection = http.client.HTTPConnection(target, port, timeout=5, source_address=(source, 0))
    try:
        connection.request('GET', '/', headers={'Connection': 'close', 'Cache-Control': 'no-cache'})
        response = connection.getresponse()
        page = RecoveryPage()
        page.feed(response.read(65536).decode('utf-8', 'replace'))
        return response.status == 200 and page.body and page.form and page.brand, page.title.strip()
    finally:
        connection.close()


def probe(target, source=None, timeout=5.0, destination_port=69, accepted_ports=(2098, 2129)):
    result = {'target': target, 'firmware_bytes_sent': 0}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((source or '0.0.0.0', 0))
        sock.sendto(WRQ, (target, destination_port))
        result['local'] = sock.getsockname()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            sock.settimeout(max(0.001, deadline-time.monotonic()))
            try:
                reply, peer = sock.recvfrom(600)
            except socket.timeout:
                break
            if peer[0] != target:
                continue
            if reply == b'\x00\x04\x00\x00' and accepted_ports[0] <= peer[1] <= accepted_ports[1]:
                result.update(peer=peer, reply_hex=reply.hex(), status='ACK0', expected_bootcode_port=True)
                return result
            result.setdefault('first_unexpected_reply', {'peer': peer, 'reply_hex': reply.hex()})
    result['status'] = 'TIMEOUT'
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', type=ipaddress.IPv4Address)
    parser.add_argument('--source', type=ipaddress.IPv4Address, required=True)
    args = parser.parse_args()
    try:
        verified, title = verify_http(str(args.target), str(args.source))
        if not verified:
            print(json.dumps({'status': 'HTTP_NOT_RECOVERY', 'page_title': title, 'firmware_bytes_sent': 0, 'udp_requests_sent': 0}, indent=2))
            return 2
    except (OSError, http.client.HTTPException) as error:
        print(json.dumps({'status': 'HTTP_CHECK_FAILED', 'error': str(error), 'firmware_bytes_sent': 0, 'udp_requests_sent': 0}, indent=2))
        return 2
    try:
        result = probe(str(args.target), str(args.source))
    except OSError as error:
        result = {'status': 'SOCKET_ERROR', 'error': str(error), 'firmware_bytes_sent': 0}
    print(json.dumps(result, indent=2))
    return 0 if result.get('status') == 'ACK0' and result.get('expected_bootcode_port') else 1


if __name__ == '__main__':
    raise SystemExit(main())

"""Per-preview HTTPS egress. Resolve once, then connect to the checked IPv4 address."""
from contextlib import contextmanager
import ipaddress
import re
import select
import socket
import socketserver
import threading
from urllib.parse import urlsplit

LABEL = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?')
PRIVATE_SUFFIXES = ('.internal','.localhost','.local','.home.arpa','.intranet','.arpa','.lan')


def valid_host(host):
    if not host or len(host)>253 or host.endswith(PRIVATE_SUFFIXES):
        return False
    labels=host.split('.')
    return (len(labels)>1 and all(LABEL.fullmatch(label) for label in labels)
            and labels[-1].isalpha() and len(labels[-1])>1)


def public_url(value):
    if not isinstance(value,str) or len(value)>4096 or any(ord(ch)<32 or ch=='\\' for ch in value):
        return False
    try:
        url=urlsplit(value)
        return (url.scheme=='https' and url.username is None and url.port in (None,443)
                and valid_host(url.hostname))
    except ValueError:
        return False


def destination(host):
    if not valid_host(host):
        raise PermissionError
    # Absolute DNS names avoid resolving through local search suffixes.
    results=socket.getaddrinfo(host+'.',443,socket.AF_INET,socket.SOCK_STREAM)
    if not results:
        raise socket.gaierror
    addresses=[ipaddress.IPv4Address(item[4][0]) for item in results]
    if any(not a.is_global or a.is_multicast or a.is_reserved for a in addresses):
        raise PermissionError
    return str(addresses[0])


class Tunnel(socketserver.StreamRequestHandler):
    timeout=12

    def handle(self):
        try:
            self.connect()
        except OSError:
            pass

    def connect(self):
        match=re.fullmatch(rb'CONNECT ([A-Za-z0-9.-]+):443 HTTP/1\.[01]\r\n',self.rfile.readline(512))
        if not match:
            self.wfile.write(b'HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n')
            return
        for _ in range(48):
            if self.rfile.readline(2048)==b'\r\n':
                break
        else:
            return
        host=match[1].decode('ascii').lower()
        try:
            ip=destination(host)
        except (PermissionError,socket.gaierror) as exc:
            self.server.record(host,'Blocked' if isinstance(exc,PermissionError) else 'DNS failed')
            self.wfile.write(b'HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n')
            return
        self.server.record(host,'Resolved')
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as upstream:
            upstream.settimeout(12)
            upstream.connect((ip,443))
            self.wfile.write(b'HTTP/1.1 200 Connection established\r\n\r\n')
            peers=(self.connection,upstream)
            while True:
                ready=select.select(peers,[],[],45)[0]
                if not ready:
                    break
                for source in ready:
                    buf=source.recv(65536)
                    if not buf:
                        return
                    (upstream if source is self.connection else self.connection).sendall(buf)


class Gateway(socketserver.ThreadingTCPServer):
    request_queue_size=48
    daemon_threads=True

    def __init__(self):
        super().__init__(('127.0.0.1',0),Tunnel)
        self.results={}
        self.lock=threading.Lock()

    def record(self,host,result):
        with self.lock:
            if len(self.results)>2048:
                self.results.clear()
            self.results[host]=result


@contextmanager
def gateway():
    with Gateway() as server:
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()

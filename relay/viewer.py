"""Same-origin, workspace-authenticated, single-use browser viewer."""
import json
import os
import secrets
import select
import socket
import threading
import time
from urllib.parse import urlsplit

from flask import abort, request, session
from flask_sock import Sock
from simple_websocket import ConnectionClosed

from .display_broker import SOCKET


def register(app, api):
    tickets = {}
    lock = threading.Lock()
    occupied = threading.Lock()
    endpoint = api + '/desktop'
    app.config['SOCK_SERVER_OPTIONS'] = {'max_message_size': 65536, 'ping_interval': 20}

    @app.before_request
    def protect_desktop():
        if request.path not in (endpoint, endpoint+'/stream'):
            return
        if os.getenv('RELAY_EMBEDDED_DISPLAY') != '1' or not session.get('auth'):
            abort(403)
        origin = urlsplit(os.getenv('META_REDIRECT_URI', ''))
        if (not origin.netloc or origin.scheme != 'https' or request.host != origin.netloc
                or request.headers.get('Origin') != 'https://' + origin.netloc):
            abort(403)

    @app.post(endpoint)
    def reserve():
        mode = (request.get_json(silent=True) or {}).get('mode')
        if mode not in ('preview', 'signin'):
            abort(400)
        if occupied.locked():
            return {'error':'A browser is already open. Close it before starting another.'}, 409
        owner = session.setdefault('viewer_id', secrets.token_urlsafe())
        token = secrets.token_urlsafe()
        with lock:
            now = time.monotonic()
            for key in list(tickets):
                if tickets[key][2] < now or tickets[key][0] == owner:
                    del tickets[key]
            tickets[token] = (owner, mode, now+30)
        return {'ticket':token}

    @Sock(app).route(endpoint+'/stream')
    def stream(ws):
        token = ws.receive(timeout=5)
        if not isinstance(token, str):
            return
        with lock:
            item = tickets.get(token)
            if not item or item[0] != session.get('viewer_id') or item[2] < time.monotonic():
                return
            del tickets[token]
        if not occupied.acquire(blocking=False):
            ws.send(json.dumps({'error':'The private browser is already in use.'}))
            return
        try:
            with socket.socket(socket.AF_UNIX) as control:
                control.settimeout(20)
                control.connect(SOCKET)
                control.sendall(item[1].encode())
                with control.makefile('rb',buffering=0) as status:
                    ready = status.readline(128)
                    if not ready.startswith(b'RELAY_DISPLAY '):
                        ws.send(json.dumps({'error':'Could not open the display. Check for an active SSH session.'}))
                        return
                    ws.send(json.dumps({'password':ready.split()[1].decode()}))
                    if ws.receive(timeout=10) != 'ready':
                        return
                    with socket.create_connection(('127.0.0.1',5901),timeout=10) as vnc:
                        bridge(ws,vnc,control if item[1]=='preview' else None)
                    control.settimeout(10)
                    line = status.readline(128)
                    if line.startswith(b'Relay connected @'):
                        ws.close(reason=1000, message=line.decode().strip())
                    elif item[1]=='preview':
                        ws.close(reason=1000, message='Preview ended')
        except (OSError,ConnectionClosed):
            return
        finally:
            occupied.release()


def bridge(ws, vnc, control=None):
    """Pump RFB bytes and preview-only navigation messages. No keystrokes, screen data or session keys in logs."""
    stopped = threading.Event()

    def display():
        try:
            pending=b''
            while not stopped.is_set():
                if control is not None:
                    ready=select.select([vnc,control],[],[],1)[0]
                    if control in ready:
                        chunk=control.recv(8192)
                        if not chunk:
                            break
                        pending+=chunk
                        if len(pending)>16384:
                            break
                        while b'\n' in pending:
                            line,pending=pending.split(b'\n',1)
                            if line.startswith(b'NET '):
                                ws.send(line[4:].decode('ascii'))
                    if vnc not in ready:
                        continue
                try:
                    buf = vnc.recv(65536)
                except socket.timeout:
                    continue
                if not buf:
                    break
                ws.send(buf)
        except (OSError,ConnectionClosed):
            pass
        finally:
            stopped.set()

    sender = threading.Thread(target=display, daemon=True)
    sender.start()
    try:
        while not stopped.is_set():
            packet=ws.receive(timeout=.25)
            if packet is None:
                continue
            if isinstance(packet,str) and control is not None:
                if len(packet)>4096:
                    break
                try:
                    cmd=json.loads(packet)
                except ValueError:
                    break
                if not isinstance(cmd,dict) or cmd.get('action') not in ('go','reload','back','forward'):
                    break
                data=json.dumps({'action':cmd['action'],'url':cmd.get('url','')}).encode()
                if len(data)>4096:
                    break
                control.sendall(data+b'\n')
                continue
            if not isinstance(packet,bytes):
                break
            vnc.sendall(packet)
    finally:
        stopped.set()
        try:
            vnc.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        sender.join(timeout=1)

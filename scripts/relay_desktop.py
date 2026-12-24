"""Open a single remote browser over SSH. Never expose the desktop on a public interface."""
import argparse
import http.server
import re
import secrets
import socket
import subprocess
import sys
import webbrowser
from urllib.parse import urlencode

# Railway SSH service instance for relay-insta / production / relay.
TARGET = '68df090d-df14-4d03-81fc-c61235f76ead@ssh.railway.com'


def command(port, check, preview=False):
    return ['ssh','-T','-o','BatchMode=yes','-o','ExitOnForwardFailure=yes',
            '-o','ServerAliveInterval=15','-o','ServerAliveCountMax=3',
            '-o','ConnectTimeout=12','-L',f'127.0.0.1:{port}:127.0.0.1:6080',TARGET,
            'cd /app && exec python -m relay.desktop' + (' --check' if check else ' --preview' if preview else '')]


def test(url):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser=pw.chromium.launch()
        page=browser.new_page()
        page.on('pageerror',lambda exc:print(type(exc).__name__,file=sys.stderr))
        try:
            page.goto(url,timeout=20000)
            page.wait_for_function("""() => {
              const c=document.querySelector('canvas');
              return c && c.width>1000 && c.height>600
            }""",timeout=20000)
            for _ in range(20):
                page.wait_for_timeout(500)
                if page.evaluate("""() => {
                    const c=document.querySelector('canvas');
                    const pixel=c.getContext('2d').getImageData(400,450,1,1).data;
                    return pixel[1]>70 && pixel[1]>pixel[0]*2
                }"""):
                    break
            else:
                raise RuntimeError("Test page not visible")
            print('Remote test page visible. Testing keyboard input…',flush=True)
            page.mouse.click(455,102)
            page.wait_for_timeout(500)
            page.keyboard.type('relaytest',delay=90)
            page.wait_for_timeout(7000)
        except Exception:
            print('Viewer:',page.title(),page.locator('body').inner_text()[:250],file=sys.stderr)
            raise SystemExit('Remote display check failed.') from None
        finally:
            browser.close()


def open_tab(url):
    # Keep the short-lived VNC credential out of the terminal and browser command line.
    path='/'+secrets.token_urlsafe(24)
    class Redirect(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def do_GET(self):
            if self.path!=path:
                self.send_error(404)
                return
            self.send_response(302)
            self.send_header('Location',url)
            self.send_header('Cache-Control','no-store')
            self.send_header('Referrer-Policy','no-referrer')
            self.end_headers()
            self.server.sent=True
    with http.server.HTTPServer(('127.0.0.1',0),Redirect) as server:
        server.sent=False
        server.timeout=45
        link=f'http://127.0.0.1:{server.server_port}{path}'
        if not webbrowser.open(link,new=2):
            raise SystemExit('Could not open a browser on this computer.')
        server.handle_request()
        if not server.sent:
            raise SystemExit('Viewer did not connect.')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true',help='Run a blank-page display and input check')
    parser.add_argument('--preview',action='store_true',help='Open a temporary desktop without Instagram')
    args=parser.parse_args()
    check=args.check
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    print('Connecting to Relay production over SSH…',flush=True)
    proc=subprocess.Popen(command(port,check,args.preview),stdout=subprocess.PIPE,text=True)
    complete=False
    try:
        for line in proc.stdout:
            match=re.fullmatch(r'RELAY_DISPLAY ([a-zA-Z0-9]{8})',line.strip())
            if match:
                fragment=urlencode(dict(autoconnect='true',resize='scale',password=match[1]))
                url=f'http://127.0.0.1:{port}/vnc.html#{fragment}'
                if check:
                    test(url)
                else:
                    open_tab(url)
                    print('Preview opened. Close the tab when finished.' if args.preview else 'Viewer opened. Complete sign-in yourself. Keep this terminal open.',flush=True)
            elif not line.startswith('RELAY_DISPLAY'):
                print(line.strip(),flush=True)
                if line.startswith('RELAY_CHECK_OK' if check else 'Preview closed.' if args.preview else 'Relay connected @'):
                    complete=True
        if proc.wait() or not complete:
            raise SystemExit('Session ended without confirmation.')
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)


if __name__=='__main__':
    main()

"""Short-lived browser and document-level diagnostics for Test controls."""
import json
import os
import select
import sys
import time
from urllib.parse import urlsplit

from playwright.sync_api import Error
from .browser_runtime import persistent_context, show_desktop_page
from .public_web import gateway, public_url

START="""<!doctype html><title>Relay browser</title>
<body style="margin:12vh auto;width:700px;background:#112321;color:#f2f7f3;font:22px/1.6 sans-serif">
<small style="color:#a5efb0">RELAY / NETWORK TEST</small>
<h1>Connected to Railway</h1>
<p>Enter a public HTTPS address above to check a website, or click below to test your keyboard.</p>
<input style="padding:15px;font-size:20px;width:90%" placeholder="Test typing here. No passwords.">
<p>This temporary session ends when you close the viewer.</p></body>"""


def run(home):
    with gateway() as server:
        with persistent_context(str(home/'profile'),headless=False,
            proxy={'server':f'http://127.0.0.1:{server.server_address[1]}','bypass':'<-loopback>'},
            args=['--kiosk','--window-size=1366,960','--disable-sync','--disable-quic',
                  '--force-webrtc-ip-handling-policy=disable_non_proxied_udp'],
            viewport={'width':1280,'height':800},accept_downloads=False,service_workers='block') as ctx:
            investigate(ctx,server)


def investigate(ctx,server):
    page=ctx.pages[0] if ctx.pages else ctx.new_page()
    ctx.on('page',lambda popup:popup.close())
    show_desktop_page(page, START)
    start_url = page.url
    state={}
    blocked=set()
    dirty=False
    current=None
    limited={}

    def update(**values):
        nonlocal dirty
        state.update(values)
        dirty=True

    def rule(route):
        nonlocal current
        req=route.request
        top=req.is_navigation_request() and req.frame==page.main_frame
        valid=public_url(req.url)
        host=urlsplit(req.url).hostname if valid else ''
        denied=limited.get(host,0)>time.monotonic()
        if top:
            current=req
            if not req.redirected_from:
                blocked.clear()
                state.clear()
                state['chain']=[]
            update(url=req.url.split('?')[0].split('#')[0][:1024] if valid else '',
                   dns='Checking',tls='Pending',status=None,retry='',error='')
        if not valid or denied:
            if top:
                update(error='Rate limit cooldown' if denied else 'Relay blocked this destination',
                       dns='Not checked',tls='Not started')
            else:
                blocked.add(host or 'restricted')
                update()
            route.abort()
        else:
            route.continue_()

    def response(res):
        if res.request!=current:
            return
        retry=res.header_value('retry-after') or ''
        if res.status==429:
            from email.utils import parsedate_to_datetime
            try:
                wait=int(retry) if retry.isascii() and retry.isdigit() else parsedate_to_datetime(retry).timestamp()-time.time()
            except (TypeError,ValueError,OverflowError):
                wait=60
            limited[urlsplit(res.url).hostname]=time.monotonic()+max(1,min(wait,900))
        state['chain']=(state.get('chain',[])+[res.status])[-10:]
        update(status=res.status,dns='Resolved',tls=(res.security_details() or {}).get('protocol','Connected'),
               retry=retry[:80],error='')

    def failed(req):
        if req!=current or state.get('status') or state.get('error'):
            return
        host=urlsplit(req.url).hostname
        outcome=server.results.get(host,'Unconfirmed')
        update(dns=outcome,tls='Not established',error='Relay blocked this destination' if outcome=='Blocked'
               else (req.failure or 'Navigation failed')[:100])

    def reject_ws(route):
        blocked.add('websocket')
        update()
        route.close()

    ctx.route('**/*',rule)
    ctx.route_web_socket('**/*',reject_ws)
    page.on('response',response)
    page.on('requestfailed',failed)
    page.set_default_navigation_timeout(20000)
    pending=b''
    while not page.is_closed():
        page.wait_for_timeout(100)
        if dirty:
            print('NET '+json.dumps(dict(state,restricted=len(blocked))),flush=True)
            dirty=False
        if not select.select([sys.stdin],[],[],0)[0]:
            continue
        chunk=os.read(0,8192)
        if not chunk:
            break
        pending+=chunk
        if len(pending)>16384:
            break
        while b'\n' in pending:
            line,pending=pending.split(b'\n',1)
            try:
                cmd=json.loads(line)
                if cmd['action']=='go':
                    url=cmd.get('url')
                    if not public_url(url):
                        state.clear()
                        update(error='Relay blocked this destination',dns='Not checked',tls='Not started')
                        continue
                    page.goto(url,wait_until='commit')
                elif cmd['action'] in ('back','forward','reload'):
                    fn={'back':page.go_back,'forward':page.go_forward,'reload':page.reload}[cmd['action']]
                    fn(wait_until='commit')
                    # The local welcome page never triggers the HTTPS route.
                    if page.url == start_url:
                        current = None
                        state.clear()
                        blocked.clear()
                        update(url='')
            except Error:
                if not state.get('status') and not state.get('error'):
                    update(error='Navigation did not complete')
            except (KeyError,TypeError,ValueError):
                update(error='Invalid address')

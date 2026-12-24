"""Read-only HTTPS diagnostics with fresh Playwright profiles, no logins or retries.

Run from the project root with PYTHONPATH=. and a display (or xvfb-run -a).
The agent's Instagram-only action guard stays in place. Public-site controls
use the same Chromium launcher outside the action agent.
"""
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, Error
from relay.igbrowser import profile
from relay.igbrowser.agent import _host_ok

CONTROLS = ('example.com','www.wikipedia.org','www.tagheuer.com','www.vacheron-constantin.com')
DOMAINS = ('instagram.com','cdninstagram.com','fbcdn.net','facebook.com','fbsbx.com',
           'hcaptcha.com','google.com','gstatic.com','recaptcha.net')


def permitted(url):
    u = urlsplit(url)
    return u.scheme == 'https' and any(u.hostname == d or (u.hostname or '').endswith('.'+d) for d in DOMAINS)


def probe(pw, root, target, viewer):
    host = urlsplit(target).hostname
    result = dict(host=host, viewer_allows=permitted(target), agent_allows=_host_ok(target),
                  mode='viewer' if viewer else 'headless control', responses=[], failed=Counter(),
                  blocked=Counter(), subresource_status=Counter())
    context = profile.launch(pw, root / host, show=viewer)
    try:
        page = context.pages[0] if context.pages else context.new_page()
        result['browser'] = context.browser.version if context.browser else 'chromium'
        def route_request(route):
            req = route.request
            if viewer and not permitted(req.url):
                result['blocked'][urlsplit(req.url).hostname or 'other'] += 1
                route.abort()
            else:
                route.continue_()
        if viewer:
            context.route('**/*',route_request)
            context.route_web_socket('**/*',lambda ws: ws.close())

        def main(req):
            return req.is_navigation_request() and req.frame == page.main_frame

        def response(r):
            if not main(r.request):
                result['subresource_status'][r.status] += 1
                return
            result['responses'].append(dict(host=urlsplit(r.url).hostname, status=r.status,
                retry_after=r.header_value('retry-after'), type=r.header_value('content-type'),
                tls=(r.security_details() or {}).get('protocol')))
        page.on('response',response)
        page.on('requestfailed',lambda r:result['failed'].update([r.failure or 'unknown']))
        try:
            page.goto(target, wait_until='domcontentloaded',timeout=25000)
            page.wait_for_timeout(1600)
            result['title']=page.title()[:90]
            if viewer and host=='www.instagram.com':
                result['login_input_visible']=page.locator('input[type=password]').first.is_visible()
            if result['responses'] and result['responses'][-1]['status'] in (403,429):
                result['denial']=' '.join(page.locator('body').inner_text(timeout=1500).split())[:170]
        except Error as exc:
            match=re.search(r'net::ERR_[A-Z_]+',str(exc))
            result['navigation_error']=match.group() if match else type(exc).__name__
    finally:
        context.close()
    return result


def main():
    os.environ.pop('RELAY_BROWSER_RECORD_DIR',None)
    with TemporaryDirectory(prefix='relay-display-') as folder, sync_playwright() as pw:
        root=Path(folder)
        os.environ['RELAY_DATA']=folder
        os.environ['RELAY_EMBEDDED_DISPLAY']='1'
        for url,viewer in ([(f'https://{h}/',False) for h in CONTROLS] +
                           [('https://www.google.com/',True),(profile.LOGIN_URL,True)]):
            print(json.dumps({'utc':datetime.now(timezone.utc).isoformat(),**probe(pw,root,url,viewer)}),flush=True)


if __name__=='__main__':
    main()

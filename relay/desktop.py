"""One manual Instagram sign-in over a private, SSH-forwarded display."""
import argparse
import ctypes
import fcntl
import json
import os
from pathlib import Path
import pwd
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

DISPLAY_PORT = 6080
RFB_PORT = 5901
MAX_SECONDS = 900
IDLE_SECONDS = 300


def browser(home, check, preview):
    from .browser_runtime import show_desktop_page
    from .igbrowser.profile import LOGIN_URL, launch
    from .igbrowser import signin
    signin.log = lambda *_: None
    if preview and os.getenv('RELAY_EMBEDDED_DISPLAY') and not check:
        from .web_preview import run
        return run(home)
    with launch(home / 'profile', show=True) as ctx:
        if os.getenv("RELAY_EMBEDDED_DISPLAY"):
            from urllib.parse import urlsplit
            def restrict(route):
                url=urlsplit(route.request.url)
                domains=('instagram.com','cdninstagram.com','fbcdn.net','facebook.com','fbsbx.com','hcaptcha.com','google.com','gstatic.com','recaptcha.net')
                if not preview and url.scheme=='https' and any(url.hostname==d or (url.hostname or '').endswith('.'+d) for d in domains):
                    route.continue_()
                else:
                    route.abort()
            ctx.route('**/*',restrict)
            ctx.route_web_socket('**/*',lambda route: route.close())
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        if check:
            show_desktop_page(page, '<body style="background:#116547;color:white;font:40px sans-serif">Relay desktop test<input autofocus>')
            page.wait_for_function("document.querySelector('input').value === 'relaytest'", timeout=90000)
            return
        def notice(title, message):
            show_desktop_page(page, f"""<!doctype html><title>Relay desktop</title>
            <body style="margin:12vh auto;width:700px;background:#112321;color:#f2f7f3;font:22px/1.6 sans-serif">
            <small style="color:#a5efb0">RELAY / PRIVATE DESKTOP</small>
            <h1>{title}</h1><p>{message}</p>
            <input style="padding:15px;font-size:20px;width:90%" placeholder="Test keyboard input here. No passwords.">
            <p>Close the viewer when finished.</p></body>""")
            page.wait_for_timeout(240000)
        if preview:
            notice('Connected to Railway','Click the field below and type to test the remote keyboard. This preview does not sign in or save a browser profile.')
            return
        status=[]
        page.on("response",lambda r: status.append(r.status) if r.request.is_navigation_request() and r.frame==page.main_frame else None)
        try:
            response=page.goto(LOGIN_URL,wait_until='domcontentloaded',timeout=60000)
            if response and response.status>=400:
                raise RuntimeError("HTTP error")
        except Exception:
            code=status[-1] if status else None
            summary='Instagram rate limited this server (429).' if code==429 else 'Instagram sign-in page unavailable.'
            print(summary,file=sys.stderr,flush=True)
            # Chromium may still be committing chrome-error:// on the failed tab.
            failed_page = page
            page = ctx.new_page()
            if not failed_page.is_closed():
                failed_page.close()
            notice(summary,'No login was submitted. Try later or use Connect with Meta under Integrations.')
            raise SystemExit(1)
        uid, identity, _ = signin._watch(ctx, page, secrets.token_urlsafe(16))
        if not identity or str(identity['user_id']) != str(uid):
            raise SystemExit('Sign-in not confirmed')
        (home/'identity.json').write_text(json.dumps(identity))


def wait_port(proc, port):
    for _ in range(100):
        if proc.poll() is not None:
            raise RuntimeError(f'Display service exited on port {port}')
        with socket.socket() as sock:
            try:
                sock.bind(('127.0.0.1',port))
            except OSError:
                time.sleep(.3)
                if proc.poll() is None:
                    return
        time.sleep(.1)
    raise TimeoutError('Display startup timed out')


def display(home, check, preview):
    import string
    password=''.join(secrets.choice(string.ascii_letters+string.digits) for _ in range(8))
    auth=home/'vnc-key'
    auth.write_text(password+'\n')
    children=[]
    def start(*args):
        interactive=preview and os.getenv('RELAY_EMBEDDED_DISPLAY') and args[0]==sys.executable
        pipe=None if interactive else subprocess.DEVNULL
        child=subprocess.Popen(args,stdin=pipe,stdout=pipe,
                               stderr=subprocess.DEVNULL if args[0] in ('x11vnc','websockify') else None)
        children.append(child)
        return child
    try:
        # noVNC sends already case-shifted keysyms ('A' with Caps Lock on). If x11vnc
        # also forwards Caps_Lock, the Xvfb Lock state toggles and x11vnc's Shift for
        # 'A' cancels it out, so letters arrive lowercase. Keep Xvfb's Lock off.
        vnc=start('x11vnc','-display',os.environ['DISPLAY'],'-localhost','-no6','-rfbport',str(RFB_PORT),
                  '-passwdfile',str(auth),'-once','-timeout','100','-nosel','-quiet','-noxdamage',
                  '-skip_lockkeys')
        wait_port(vnc,RFB_PORT)
        proxy=None
        if not os.getenv('RELAY_EMBEDDED_DISPLAY'):
            proxy=start('websockify','--web=/usr/share/novnc',f'127.0.0.1:{DISPLAY_PORT}',f'127.0.0.1:{RFB_PORT}')
            wait_port(proxy,DISPLAY_PORT)
        print('RELAY_DISPLAY '+password,flush=True)
        chrome=start(sys.executable,'-m','relay.desktop','--browser',*(['--check'] if check else ['--preview'] if preview else []))
        end=time.monotonic()+MAX_SECONDS
        while time.monotonic()<end:
            if chrome.poll() is not None:
                return chrome.returncode
            if vnc.poll() is not None or (proxy and proxy.poll() is not None):
                break
            if int(subprocess.check_output(['xprintidle'],timeout=4))>IDLE_SECONDS*1000:
                break
            time.sleep(.5)
        return 1
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()


def save(home):
    from .igbrowser.profile import locked, profile_dir
    from .studio.tokens import connect_browser
    import re
    if (home/"identity.json").is_symlink() or (home/"profile").is_symlink():
        raise ValueError("Invalid sign-in directory")
    identity=json.loads((home/'identity.json').read_text())
    uid=str(identity['user_id'])
    if not uid.isdigit() or not re.fullmatch(r'[a-zA-Z0-9_.]{1,30}',identity['username']):
        raise ValueError('Invalid account')
    target=profile_dir(uid)
    from .db import db, one
    with db() as c:
        if one(c,"SELECT a.id FROM accounts a JOIN connections k ON k.account_id=a.id WHERE a.environment='live' AND k.login_method!='browser' AND (a.external_id=? OR a.handle=? COLLATE NOCASE)",(uid,identity["username"])):
            raise SystemExit("Account already linked through another provider. Existing connection preserved.")
    with locked(uid,timeout=10), tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        new=Path(tmp)/'new'
        old=Path(tmp)/'old'
        shutil.copytree(home/'profile', new, symlinks=True, ignore=shutil.ignore_patterns('Singleton*','Cache','Code Cache'))
        for f in new.rglob('*'):
            if f.is_symlink():
                f.unlink()
        if target.exists():
            target.rename(old)
        try:
            new.rename(target)
            connect_browser(identity)
        except BaseException:
            if target.exists():
                target.rename(new)
            if old.exists():
                old.rename(target)
            raise
    print('Relay connected @'+identity['username'],flush=True)


def reap_helpers():
    # Chromium and its driver can start their own process groups. Only signal
    # processes adopted by this dedicated per-session Linux subreaper.
    deadline=time.monotonic()+5
    while True:
        try:
            child,_=os.waitpid(-1,os.WNOHANG)
        except ChildProcessError:
            return
        if child:
            continue
        if time.monotonic()>=deadline:
            raise RuntimeError('Display cleanup timed out')
        children=Path(f'/proc/self/task/{os.getpid()}/children').read_text().split()
        for pid in children:
            try:
                os.kill(int(pid),signal.SIGKILL)
            except ProcessLookupError:
                pass
        time.sleep(.05)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--embedded',action='store_true')
    parser.add_argument('--check',action='store_true')
    parser.add_argument('--preview',action='store_true')
    parser.add_argument('--display',action='store_true')
    parser.add_argument('--browser',action='store_true')
    args=parser.parse_args()
    os.umask(0o077)
    if args.browser:
        return browser(Path.home(),args.check,args.preview)
    if args.display:
        return display(Path.home(),args.check,args.preview)
    if os.getuid()!=0 or not os.getenv('RAILWAY_PROJECT_ID'):
        raise SystemExit('Run from the Railway SSH launcher.')
    with open('/run/relay-desktop.lock','w') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit('Another Relay sign-in is in progress.')
        # PR_SET_CHILD_SUBREAPER keeps orphaned helpers away from the API process.
        if ctypes.CDLL(None).prctl(36,1,0,0,0)!=0:
            raise RuntimeError('Could not enable display cleanup')
        user=pwd.getpwnam('desktop')
        with tempfile.TemporaryDirectory(prefix='relay-display-') as path:
            os.chown(path,user.pw_uid,user.pw_gid)
            env={'PATH':'/usr/local/bin:/usr/bin:/bin','HOME':path,'LANG':'C.UTF-8',
                 'PLAYWRIGHT_BROWSERS_PATH':'/opt/relay-browsers','RELAY_DATA':path}
            env['CLOAKBROWSER_CACHE_DIR']='/opt/relay-desktop-browser'
            for name in ('RELAY_BROWSER_BACKEND','CLOAKBROWSER_LICENSE_KEY'):
                if name in os.environ:
                    env[name]=os.environ[name]
            command=['xvfb-run','-a','-s','-screen 0 1366x960x24 -nolisten tcp',sys.executable,
                     '-m','relay.desktop','--display']
            if args.embedded:
                env['RELAY_EMBEDDED_DISPLAY']='1'
            if args.check:
                command.append('--check')
            elif args.preview:
                command.append('--preview')
            proc=subprocess.Popen(command,env=env,user=user.pw_uid,group=user.pw_gid,
                                  extra_groups=[],start_new_session=True)
            def stop(*_):
                raise SystemExit(1)
            for sig in (signal.SIGHUP,signal.SIGTERM):
                signal.signal(sig,stop)
            try:
                result=proc.wait(timeout=MAX_SECONDS+30)
            finally:
                try:
                    os.killpg(proc.pid,signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait(timeout=5)
                reap_helpers()
            if args.preview:
                print('Preview closed.',flush=True)
                return
            if result:
                raise SystemExit('Desktop closed without a completed sign-in or check.')
            if args.check:
                print('RELAY_CHECK_OK',flush=True)
            else:
                # Persist as the application user, never as root.
                relay=pwd.getpwnam('relay')
                os.chown(path,relay.pw_uid,relay.pw_gid)
                for root,dirs,files in os.walk(path):
                    for name in dirs+files:
                        os.chown(os.path.join(root,name),relay.pw_uid,relay.pw_gid,follow_symlinks=False)
                os.setgroups([])
                os.setgid(relay.pw_gid)
                os.setuid(relay.pw_uid)
                save(Path(path))


if __name__=='__main__':
    sys.exit(main())

"""Run Relay on one volume. Only the fixed-command desktop launcher needs root."""
import os
import pwd
import signal
import subprocess
import sys
import time


def main():
    os.environ['RELAY_REQUIRE_AUTH']='1'
    port=int(os.getenv('PORT','8765'))
    user=pwd.getpwnam('relay')
    isolated={}
    commands=[]
    if os.getuid()==0:
        os.chown('/data',user.pw_uid,user.pw_gid)
        os.chmod('/data',0o700)
        isolated=dict(user=user.pw_uid,group=user.pw_gid,extra_groups=[])
        if os.getenv('RELAY_BROWSER_BACKEND', '').strip().lower() == 'chromium':
            commands.append(([sys.executable,'-m','relay.display_broker'],{}))
            os.environ['RELAY_EMBEDDED_DISPLAY']='1'
    else:
        os.environ.pop('RELAY_EMBEDDED_DISPLAY',None)
    os.environ['HOME']=user.pw_dir
    subprocess.run([sys.executable,'-c','from relay.app import create_app; create_app()'],
                   check=True,**isolated)
    # One process owns the single-use viewer tickets. Threads keep HTTP responsive.
    commands.extend([
        ([sys.executable,'-m','gunicorn','--bind',f'0.0.0.0:{port}','--workers','1',
          '--threads','12','--worker-class','gthread','relay.app:create_app()'],isolated),
        ([sys.executable,'-m','relay.worker'],isolated)])
    children=[]
    def stop(*_):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM,stop)
    try:
        for command,permissions in commands:
            children.append(subprocess.Popen(command,**permissions))
        while all(child.poll() is None for child in children):
            time.sleep(1)
        raise SystemExit(1)
    finally:
        for child in children:
            child.terminate()
        for child in children:
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__=='__main__':
    main()

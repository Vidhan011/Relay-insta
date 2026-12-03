"""Supervise a development-only Cloudflare Quick Tunnel for the signed media gateway."""
import argparse
import fcntl
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from threading import Event, Thread

import httpx

from .media_gateway import HEALTH_BODY, HEALTH_PATH

QUICK_URL=re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com\b")

def healthy(origin):
    try:
        response=httpx.get(origin+HEALTH_PATH,timeout=4,follow_redirects=False)
        return response.status_code==200 and response.content==HEALTH_BODY
    except httpx.HTTPError:
        return False

def write_origin(path,origin):
    fd,temporary=tempfile.mkstemp(dir=path.parent,prefix=".relay-media-origin-")
    with os.fdopen(fd,"w") as stream:
        stream.write(origin+"\n")
    os.replace(temporary,path)

def stop(child):
    if child and child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=8)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()

def watch_tunnel_output(stream,ready,connected,retired,addresses):
    with stream:
        for line in stream:
            match=QUICK_URL.search(line)
            if match and not addresses:
                addresses.append(match.group())
                ready.set()
            if "Registered tunnel connection" in line:
                connected.set()
            if "Unauthorized: Tunnel not found" in line:
                retired.set()

def supervise(executable,port,pointer):
    local=f"http://127.0.0.1:{port}"
    gateway=tunnel=None
    pause=5
    try:
        while True:
            pointer.unlink(missing_ok=True)
            if gateway is None or gateway.poll() is not None:
                gateway=subprocess.Popen([sys.executable,"-m","relay.media_gateway"],
                    env={**os.environ,"RELAY_MEDIA_GATEWAY_PORT":str(port),"META_LIVE_ENABLED":"0"})
            for _ in range(15):
                if gateway.poll() is not None or healthy(local):
                    break
                time.sleep(.4)
            if gateway.poll() is not None or not healthy(local):
                print("Media gateway unavailable. Restarting the local service.",flush=True)
                stop(gateway)
                gateway=None
            else:
                tunnel=subprocess.Popen([executable,"tunnel","--no-autoupdate","--protocol","http2","--url",local],
                    stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
                ready,connected,retired=Event(),Event(),Event()
                addresses=[]
                Thread(target=watch_tunnel_output,args=(tunnel.stdout,ready,connected,retired,addresses),daemon=True).start()
                deadline=time.monotonic()+115
                origin=None
                hostname_seen=False
                connected_at=None
                while time.monotonic()<deadline and tunnel.poll() is None and not retired.is_set():
                    if ready.is_set() and not hostname_seen:
                        print(f"Cloudflare allocated {addresses[0]}. Checking gateway readiness.",flush=True)
                        hostname_seen=True
                    if connected.is_set() and connected_at is None:
                        connected_at=time.monotonic()
                    if hostname_seen and connected_at is not None and time.monotonic()-connected_at>=7:
                        if healthy(addresses[0]):
                            origin=addresses[0]
                            break
                    time.sleep(1)
                if origin:
                    write_origin(pointer,origin)
                    print(f"Signed media gateway ready at {origin}",flush=True)
                    pause=5
                    failed=0
                    while tunnel.poll() is None and gateway.poll() is None and not retired.wait(timeout=12):
                        failed=0 if healthy(origin) else failed+1
                        if failed>=2:
                            break
                    print("Media tunnel unavailable. Replacing its public hostname.",flush=True)
                else:
                    print("Media tunnel is still unavailable. Backing off.",flush=True)
                pointer.unlink(missing_ok=True)
                stop(tunnel)
                tunnel=None
            time.sleep(pause)
            pause=min(60,pause*2)
    finally:
        pointer.unlink(missing_ok=True)
        stop(tunnel)
        stop(gateway)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cloudflared",default="cloudflared")
    parser.add_argument("--port",type=int,default=8770)
    parser.add_argument("--url-file",type=Path,required=True)
    args=parser.parse_args()
    pointer=args.url_file.resolve()
    pointer.parent.mkdir(parents=True,exist_ok=True)
    signal.signal(signal.SIGTERM,lambda *_: signal.raise_signal(signal.SIGINT))
    with pointer.with_suffix(".lock").open("a") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error("A media supervisor already owns this URL file.")
        try:
            supervise(args.cloudflared,args.port,pointer)
        except KeyboardInterrupt:
            pass

if __name__=="__main__":
    main()

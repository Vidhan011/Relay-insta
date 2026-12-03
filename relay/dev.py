"""Start the local WSGI server and persistent worker as separate processes."""
import os
import signal
import subprocess
import sys

from waitress import serve

from .app import create_app

def shutdown(signum, _frame):
    raise SystemExit(128+signum)

def main():
    signal.signal(signal.SIGTERM,shutdown)
    application=create_app()
    process=subprocess.Popen([sys.executable,"-m","relay.worker"])
    try:
        host=os.getenv("RELAY_HOST","127.0.0.1")
        port=int(os.getenv("RELAY_PORT","8765"))
        print(f"RELAY is starting at http://{host}:{port}",flush=True)
        serve(application,host=host,port=port)
    finally:
        process.terminate()
        process.wait(timeout=10)

if __name__=="__main__":
    main()

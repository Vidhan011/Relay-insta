"""Expose only the signed media route through a separate public media origin."""
import os

from waitress import serve
from werkzeug.wrappers import Response

from .app import app
from .db import migrate

HEALTH_PATH="/_relay-media-health"
HEALTH_BODY=b"relay-media-ready"

def application(environ, start_response):
    path=environ["PATH_INFO"]
    if environ["REQUEST_METHOD"] in ("GET","HEAD"):
        if path==HEALTH_PATH:
            return Response(HEALTH_BODY,mimetype="text/plain",headers={"Cache-Control":"no-store"})(environ,start_response)
        if path.startswith("/meta-media/"):
            return app(environ,start_response)
    return Response(status=404)(environ,start_response)

if __name__=="__main__":
    migrate()
    serve(application,host="127.0.0.1",port=int(os.getenv("RELAY_MEDIA_GATEWAY_PORT","8769")))

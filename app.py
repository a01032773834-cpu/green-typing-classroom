"""Flask entry point. Optional standard-library local fallback for offline PCs."""
import os, socket
from core import application, DATA
try:
    from flask import Flask, Response, request
    app=Flask(__name__,static_folder=None)
    @app.route('/',defaults={'path':''},methods=['GET','POST'])
    @app.route('/<path:path>',methods=['GET','POST'])
    def dispatch(path):
        return Response.from_app(application,request.environ)
except ImportError:
    app=application

if __name__=='__main__':
    port=int(os.getenv('PORT','8000')); host=os.getenv('HOST','0.0.0.0')
    print(f'Local: http://localhost:{port}',flush=True)
    try: print(f'LAN: http://{socket.gethostbyname(socket.gethostname())}:{port} (check ipconfig if needed)',flush=True)
    except OSError: pass
    print(f'Data folder: {DATA}',flush=True)
    print('Teacher password: ADMIN_PASSWORD environment variable or data/admin_password.txt',flush=True)
    try:
        from waitress import serve
    except ImportError:
        from wsgiref.simple_server import make_server, WSGIServer
        from socketserver import ThreadingMixIn
        class ThreadedServer(ThreadingMixIn,WSGIServer): daemon_threads=True
        print('Offline fallback server (local classroom only).',flush=True)
        with make_server(host,port,app,server_class=ThreadedServer) as server: server.serve_forever()
    else:
        serve(app,host=host,port=port,threads=12)

#!/usr/bin/env python3
"""A loopback-only window to Grafana for a screenshot (spec 007): it forwards 127.0.0.1:PORT to the Grafana service of ONE cluster and adds the HTTP basic
authentication itself, with the password read from the Secret `grafana-admin` inside this process. The password is never an argument, never printed and never
written; whoever drives the browser does not see it either. It stops after --seconds (default 900) or at SIGINT/SIGTERM and takes the port-forward with it.

usage: grafana_window.py --kubeconfig FILE [--port 13000] [--seconds 900]
Refuses (exit 2) a kubeconfig whose API server is not loopback and any port below 1024.
"""
import argparse
import base64
import http.client
import http.server
import json
import signal
import subprocess
import sys
import threading
import time
import urllib.parse


def kubectl(kubeconfig, *args):
    return subprocess.run(["kubectl", "--kubeconfig", kubeconfig, *args], capture_output=True, text=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kubeconfig", required=True)
    ap.add_argument("--port", type=int, default=13000)
    ap.add_argument("--seconds", type=int, default=900)
    a = ap.parse_args()
    if a.port < 1024 or a.port > 65000:
        print("REFUSING: the port must be between 1024 and 65000", file=sys.stderr)
        return 2
    server = kubectl(a.kubeconfig, "config", "view", "--minify", "-o", "jsonpath={.clusters[0].cluster.server}").stdout
    host = urllib.parse.urlparse(server).hostname or ""
    if host not in ("127.0.0.1", "localhost", "::1"):
        print(f"REFUSING: the API server '{server}' of this kubeconfig is not loopback", file=sys.stderr)
        return 2
    secret = kubectl(a.kubeconfig, "-n", "monitoring", "get", "secret", "grafana-admin", "-o", "json")
    if secret.returncode != 0:
        print("ERROR: the Secret grafana-admin cannot be read (is the monitoring installed?)", file=sys.stderr)
        return 1
    password = base64.b64decode(json.loads(secret.stdout)["data"]["admin-password"]).decode()
    auth = "Basic " + base64.b64encode(f"admin:{password}".encode()).decode()
    del secret, password
    upstream_port = a.port + 1
    pf = subprocess.Popen(["kubectl", "--kubeconfig", a.kubeconfig, "-n", "monitoring", "port-forward", "--address", "127.0.0.1", "svc/kube-prometheus-stack-grafana", f"{upstream_port}:80"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    class Handler(http.server.BaseHTTPRequestHandler):
        def _forward(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) if self.command in ("POST", "PUT", "PATCH") else None
            headers = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "authorization", "accept-encoding", "connection")}
            headers["Authorization"] = auth
            conn = http.client.HTTPConnection("127.0.0.1", upstream_port, timeout=30)
            try:
                conn.request(self.command, self.path, body=body, headers=headers)
                r = conn.getresponse()
                data = r.read()
                self.send_response(r.status)
                for k, v in r.getheaders():
                    if k.lower() not in ("transfer-encoding", "connection", "content-length"):
                        self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except OSError:
                self.send_error(502)
            finally:
                conn.close()

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = _forward

        def log_message(self, *args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    srv.daemon_threads = True  # a browser keeps connections open: they must not keep the process alive after the stop

    def stop(*_):
        threading.Thread(target=srv.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    limit = threading.Timer(a.seconds, stop)
    limit.daemon = True  # a timer thread that is not a daemon keeps the process alive until it fires, whatever stopped the server
    limit.start()
    time.sleep(2)
    print(f"Grafana of {host}: http://127.0.0.1:{a.port}/ for at most {a.seconds} s", flush=True)
    try:
        srv.serve_forever()
    finally:
        srv.server_close()
        pf.terminate()
        try:
            pf.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pf.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""
serve_client.py
===============
Lightweight HTTP server for the browser 3-D client.
Serves the client/ folder on http://localhost:3000

Run from the project root:
    python serve_client.py

This version ALSO sends no-cache headers, so the browser always loads the
latest index.html. (A cached old client is the usual reason a change "does
nothing" after you replace the file.)
"""

import http.server
import socketserver
import os
import sys

PORT       = 8080          # change if blocked (e.g. 8080)
_HERE      = os.path.dirname(os.path.abspath(__file__))
CLIENT_DIR = os.path.join(_HERE, "client")


class CORSHandler(http.server.SimpleHTTPRequestHandler):

    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".js":   "application/javascript",
        ".mjs":  "application/javascript",
        ".wasm": "application/wasm",
        ".json": "application/json",
        ".ico":  "image/x-icon",
        ".css":  "text/css",
        ".html": "text/html; charset=utf-8",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=CLIENT_DIR, **kwargs)

    def end_headers(self):
        # CORS for the WebSocket handshake / CDN scripts
        self.send_header("Access-Control-Allow-Origin",  "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        # NO CACHE — always serve the freshest client
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        super().end_headers()

    def do_GET(self):
        if self.path == "/favicon.ico":
            self.send_response(204)      # silence the harmless favicon 404
            self.end_headers()
            return
        super().do_GET()

    def do_OPTIONS(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, fmt, *args):
        if args and len(args) >= 2 and args[1] == "304":
            return
        super().log_message(fmt, *args)


class ReusableTCPServer(socketserver.TCPServer):
    allow_reuse_address = True


def main():
    if not os.path.isdir(CLIENT_DIR):
        print(f"[ERR] client/ folder not found at: {CLIENT_DIR}")
        sys.exit(1)

    print(f"\n{'='*50}")
    print(f"  🌐  Client HTTP Server  (no-cache)")
    print(f"  Open: http://localhost:{PORT}")
    print(f"  Serving: {CLIENT_DIR}")
    print(f"{'='*50}\n")

    with ReusableTCPServer(("", PORT), CORSHandler) as httpd:
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n[HTTP] Server stopped by user.")


if __name__ == "__main__":
    main()
"""
serve_client.py
===============
Lightweight HTTP server for the WebXR client.
Serves the client/ folder on http://localhost:3000

Run from the project root:
    python serve_client.py

FIXES:
  - REMOVED Cross-Origin-Embedder-Policy: require-corp
    That header was blocking CDN scripts (three.min.js) and WebSocket
    connections, causing the page to hang on "Connecting to spatial server"
  - REMOVED Cross-Origin-Opener-Policy: same-origin  (same reason)
  - Kept only the plain CORS header needed for WebSocket handshake
"""

import http.server
import socketserver
import os
import sys

PORT       = 3000
_HERE      = os.path.dirname(os.path.abspath(__file__))
CLIENT_DIR = os.path.join(_HERE, "client")


class CORSHandler(http.server.SimpleHTTPRequestHandler):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=CLIENT_DIR, **kwargs)

    def end_headers(self):
        # Only basic CORS — do NOT add COEP/COOP here.
        # require-corp blocks cross-origin CDN scripts and WebSockets.
        self.send_header("Access-Control-Allow-Origin",  "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        super().end_headers()

    def log_message(self, fmt, *args):
        if args and args[1] == "304":
            return
        super().log_message(fmt, *args)


def main():
    if not os.path.isdir(CLIENT_DIR):
        print(f"[ERR] client/ folder not found at: {CLIENT_DIR}")
        print("      Create the folder and place index.html inside it.")
        sys.exit(1)

    with socketserver.TCPServer(("", PORT), CORSHandler) as httpd:
        httpd.allow_reuse_address = True
        print(f"\n{'='*50}")
        print(f"  🌐  Client HTTP Server")
        print(f"  Open: http://localhost:{PORT}")
        print(f"  Serving: {CLIENT_DIR}")
        print(f"{'='*50}\n")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n[HTTP] Server stopped.")


if __name__ == "__main__":
    main()
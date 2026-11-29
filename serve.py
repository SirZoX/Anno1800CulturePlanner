"""Live mode: serves the page on http://127.0.0.1:8765 and regenerates it whenever the game writes a new save.

Usage: python serve.py [--port 8765] [--interval 10] [--no-open]
The page polls version.json and reloads itself when a new save has been processed.
"""
import argparse
import functools
import http.server
import json
import os
import sys
import threading
import time
import traceback
import webbrowser

import annoCulture


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        super().end_headers()


class ExclusiveServer(http.server.ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets a second instance bind the same busy port silently.
    allow_reuse_address = False
    allow_reuse_port = False

    def handle_error(self, request, clientAddress):
        # The browser aborting a download (reload, tab closed) is not an error worth printing.
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, clientAddress)


def startServer(port):
    handler = functools.partial(QuietHandler, directory=annoCulture.HERE)
    server = ExclusiveServer(('127.0.0.1', port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def writeStatus(version, interval, state):
    """version.json tells the page which save it shows and when the next check happens."""
    path = os.path.join(annoCulture.HERE, 'version.json')
    with open(path + '.tmp', 'w', encoding='utf-8') as f:
        json.dump({'version': version, 'checkedAt': time.time(), 'interval': interval, 'state': state}, f)
    os.replace(path + '.tmp', path)


def watch(interval):
    catalog = annoCulture.loadCatalog()
    lastKey, pending, version = None, None, None
    while True:
        try:
            path = annoCulture.newestSave()
            if path:
                key = (path, os.path.getmtime(path), os.path.getsize(path))
                if key != lastKey:
                    # Wait until the file stops changing (the game may still be writing it).
                    settled = time.time() - key[1] > 2 * interval
                    if pending == key or settled:
                        print(time.strftime('%H:%M:%S'), 'processing', os.path.basename(path), flush=True)
                        writeStatus(version, interval, 'processing')
                        version = annoCulture.generate(catalog, path)
                        print(time.strftime('%H:%M:%S'), 'page updated:', version, flush=True)
                        lastKey, pending = key, None
                    else:
                        pending = key
        except Exception:
            traceback.print_exc()
            pending = None
        writeStatus(version, interval, 'waiting' if pending else 'idle')
        time.sleep(interval)


LOADING_PAGE = '<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="3"><title>Anno 1800 Culture Planner</title><p style="font-family:sans-serif">Reading game data and savegame, please wait…</p>'


def writeLoadingPage():
    """Placeholder shown until the first report is generated (the catalog extraction can take a while)."""
    path = annoCulture.DEFAULT_OUT
    if not os.path.exists(path):
        with open(path, 'w', encoding='utf-8') as f:
            f.write(LOADING_PAGE)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--interval', type=float, default=10)
    parser.add_argument('--no-open', action='store_true')
    args = parser.parse_args()
    url = 'http://127.0.0.1:%d/informe.html' % args.port
    try:
        startServer(args.port)
    except OSError:
        print('Port', args.port, 'is busy: the planner is probably already running. Opening', url, flush=True)
        if not args.no_open:
            webbrowser.open(url)
        return
    writeLoadingPage()
    print('Serving', url, '- watching saves every', args.interval, 's (Ctrl+C to stop)', flush=True)
    if not args.no_open:
        webbrowser.open(url)
    try:
        watch(args.interval)
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    try:
        main()
    except Exception:
        traceback.print_exc()
        if annoCulture.frozen:
            input('Press Enter to close...')

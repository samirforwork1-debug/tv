#!/usr/bin/env python3
"""IPTV player: static files + stream proxy (CORS / http streams).
Run: python3 server.py   then open http://localhost:8787
"""
import os, re, sys, json, urllib.request, urllib.parse, ssl
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler

PORT = int(os.environ.get("PORT", 8787))
ROOT = os.path.dirname(os.path.abspath(__file__))
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE


def proxied(u):
    return "/proxy?u=" + urllib.parse.quote(u, safe="")


def rewrite_m3u8(text, base):
    out = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            out.append(line)
        elif s.startswith("#"):
            out.append(re.sub(r'URI="([^"]+)"',
                              lambda m: 'URI="%s"' % proxied(urllib.parse.urljoin(base, m.group(1))), line))
        else:
            out.append(proxied(urllib.parse.urljoin(base, s)))
    return "\n".join(out) + "\n"


class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=ROOT, **k)

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        if self.path.startswith("/proxy?"):
            return self.proxy()
        return super().do_GET()

    def do_POST(self):
        if self.path != "/check":
            return self.send_error(404)
        urls = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"[]")[:3000]

        def alive(u):
            try:
                r = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=5, context=CTX)
                r.read(512); r.close()
                return True
            except Exception:
                return False

        with ThreadPoolExecutor(64) as ex:
            res = list(ex.map(alive, urls))
        data = json.dumps(res).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def proxy(self):
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        url = (q.get("u") or [""])[0]
        if not url.startswith(("http://", "https://")):
            return self.send_error(400, "bad url")
        headers = {"User-Agent": UA, "Accept": "*/*"}
        if self.headers.get("Range"):
            headers["Range"] = self.headers["Range"]
        try:
            r = urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=15, context=CTX)
        except urllib.error.HTTPError as e:
            return self.send_error(e.code, "upstream")
        except Exception as e:
            return self.send_error(502, "upstream: %s" % type(e).__name__)
        final = r.geturl()
        ctype = r.headers.get("Content-Type", "")
        is_list = "mpegurl" in ctype.lower() or urllib.parse.urlsplit(final).path.lower().endswith((".m3u8", ".m3u"))
        try:
            if is_list:
                body = r.read(5_000_000)
                text = body.decode("utf-8", "replace")
                if text.lstrip().startswith("#EXTM3U") and "#EXTINF" in text and "#EXT-X-" not in text:
                    data = body  # channel list playlist, return as is
                else:
                    data = rewrite_m3u8(text, final).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.apple.mpegurl")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_response(r.status)
                for h in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"):
                    if r.headers.get(h):
                        self.send_header(h, r.headers[h])
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                while True:
                    chunk = r.read(64 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            r.close()


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), H)
    print("IPTV: http://localhost:%d" % PORT)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)

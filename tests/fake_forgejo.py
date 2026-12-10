"""A stand-in for the Forgejo REST routes tf uses, for tests only.

It models endpoints from reading the Forgejo v15.0.11 source and the swagger of a
v15.0.12 server (field names read, never exercised with a token), not from a live server:
what it answers is tf's assumption about Forgejo, not evidence of it (as tests/fake_gh.py is for gh).

`FakeForgejo(state_path, bare)` serves 127.0.0.1 on a free port from a daemon thread, `.url` is its
base URL and `.stop()` ends it. State lives in the JSON file `state_path`, loaded and saved per request,
so a test reads and edits it between tf calls. PR heads are read from the bare repository `bare`,
which plays the server's copy of the branches. Only the routes tf calls exist, for the repository
`me/repo`; any other answers 500 naming the route. A request without `Authorization: token <TOKEN>` is a 401.
Every request is appended to the state's "requests" (method, path with query, JSON body).

"max_items" (default 50) is the server's page size cap: a longer list is cut into pages and a `Link` header
with rel="next" points at the next. "labels" are the repository's label names: adding an unknown one
is a 422 (unverified: whether a real server answers that or ignores the name). "redirect" makes every call a 302.
"""

import json
import re
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = "secret-token"
REPO = "me/repo"
API = "/api/v1/repos/" + REPO


def fresh():
    return {"next": 1, "issues": {}, "labels": [], "requests": [], "max_items": 50}


class Reply(Exception):
    def __init__(self, code, data=None, headers=None):
        self.code, self.data, self.headers = code, data, headers or {}


def paged(state, query, items, url):
    """One page of `items`, and the Link header a real server sends while more follow."""
    limit = min(int(query.get("limit", ["30"])[0]), state["max_items"])
    page = int(query.get("page", ["1"])[0])
    link = {"Link": f'<{url}?page={page + 1}&limit={limit}>; rel="next"'} if page * limit < len(items) else {}
    return items[(page - 1) * limit:page * limit], link


def issue_json(state, n):
    i = state["issues"][n]
    return {"number": int(n), "title": i["title"], "body": i["body"], "state": i["state"],
            "labels": [{"name": l} for l in i["labels"]], "html_url": f"https://forge.test/{REPO}/issues/{n}"}


def routes(state, method, path, query, body, base_url):
    """Answer one request: raises Reply for a status other than 200."""
    def match(verb, pattern):
        found = re.fullmatch(API + pattern, path)
        return found.groups() if method == verb and found else None

    if state.get("redirect"):  # "redirect": every call answers 302 to the same route, as a moved server might
        raise Reply(302, None, {"Location": base_url + path + "?again=1"})
    if (m := match("GET", "/issues")) is not None:
        want = [i for i in query.get("labels", [""])[0].split(",") if i]  # AND, as Forgejo's labels= is
        items = [issue_json(state, n) for n, i in state["issues"].items()
                 if i["state"] == query.get("state", ["open"])[0] and set(want) <= set(i["labels"])]
        items, link = paged(state, query, items, base_url + path)
        raise Reply(200, items, link)
    if (m := match("POST", "/issues")) is not None:
        n = str(state["next"])
        state["next"] += 1
        state["issues"][n] = {"title": body["title"], "body": body["body"], "state": "open", "labels": [], "comments": []}
        raise Reply(201, issue_json(state, n))
    if (m := match("GET", r"/issues/(\d+)")) is not None:
        if m[0] not in state["issues"]:
            raise Reply(404, {"message": "issue does not exist"})
        raise Reply(200, issue_json(state, m[0]))
    if (m := match("PATCH", r"/issues/(\d+)")) is not None:
        state["issues"][m[0]]["state"] = body["state"]
        raise Reply(201, issue_json(state, m[0]))
    if (m := match("GET", r"/issues/(\d+)/comments")) is not None:
        items, link = paged(state, query, state["issues"][m[0]]["comments"], base_url + path)
        raise Reply(200, items, link)
    if (m := match("POST", r"/issues/(\d+)/comments")) is not None:
        state["issues"][m[0]]["comments"].append({"created_at": "2026-01-01T00:00:00Z", "body": body["body"],
                                                  "user": {"login": "fake"}})
        raise Reply(201, state["issues"][m[0]]["comments"][-1])
    if (m := match("POST", r"/issues/(\d+)/labels")) is not None:
        unknown = [l for l in body["labels"] if l not in state["labels"]]
        if unknown:
            raise Reply(422, {"message": f"labels do not exist: {unknown}"})
        have = state["issues"][m[0]]["labels"]
        have += [l for l in dict.fromkeys(body["labels"]) if l not in have]
        raise Reply(200, [{"name": l} for l in have])
    if (m := match("DELETE", r"/issues/(\d+)/labels/(.+)")) is not None:
        have = state["issues"][m[0]]["labels"]
        name = urllib.parse.unquote(m[1])
        if name not in have:
            raise Reply(404, {"message": "label is not on the issue"})
        have.remove(name)
        raise Reply(204)
    raise Reply(500, {"message": f"fake_forgejo: unsupported route {method} {path}"})


def handler(fake):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def handle_one(self, method):
            parsed = urllib.parse.urlparse(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length)) if length else None
            with fake.lock:
                try:
                    with open(fake.state_path, encoding="utf-8") as f:
                        state = json.load(f)
                except FileNotFoundError:
                    state = fresh()
                state["requests"].append({"method": method, "path": self.path, "body": body})
                if self.headers.get("Authorization") != f"token {TOKEN}":
                    reply = Reply(401, {"message": "token is required"})
                else:
                    try:
                        routes(state, method, parsed.path, urllib.parse.parse_qs(parsed.query), body, fake.url)
                    except Reply as r:
                        reply = r
                with open(fake.state_path, "w", encoding="utf-8") as f:
                    json.dump(state, f, indent=2)
            raw = b"" if reply.data is None else json.dumps(reply.data).encode()
            self.send_response(reply.code)
            for key, value in reply.headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_GET = lambda self: self.handle_one("GET")
        do_POST = lambda self: self.handle_one("POST")
        do_PATCH = lambda self: self.handle_one("PATCH")
        do_DELETE = lambda self: self.handle_one("DELETE")
    return Handler


class FakeForgejo:
    def __init__(self, state_path, bare=""):
        self.state_path, self.bare, self.lock = str(state_path), str(bare), threading.Lock()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler(self))
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

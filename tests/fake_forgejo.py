"""A stand-in for the Forgejo REST routes tf uses, for tests only.

It models endpoints from reading the Forgejo v15.0.11 source and the swagger of a
v15.0.12 server and, where its comments say "observed", from calls made with a token against one scratch
repository on 2026-12-09 (issue verbs, labels, PR create to merge). Everything else is read, not run (for
example branch protections, merge refusals, retargeting). What it answers is tf's assumption about Forgejo,
not evidence of it (as tests/fake_gh.py is for gh).

`FakeForgejo(state_path, bare)` serves 127.0.0.1 on a free port from a daemon thread, `.url` is its
base URL and `.stop()` ends it. State lives in the JSON file `state_path`, loaded and saved per request,
so a test reads and edits it between tf calls. PR heads are read from the bare repository `bare`,
which plays the server's copy of the branches. Only the routes tf calls exist, for the repository
`me/repo`; any other answers 500 naming the route. A request without `Authorization: token <TOKEN>` is a 401.
Every request is appended to the state's "requests" (method, path with query, JSON body, User-Agent). A request
whose User-Agent is urllib's default is a 403 with the text "error code: 1010", as the live instance's Cloudflare
answered it (observed with curl -A Python-urllib/3.15, 2026-12-09, not modelled further).

"max_items" (default 50) is the server's page size cap: a longer list is cut into pages and a `Link` header
with rel="next" points at the next. "labels" are the repository's label names: adding an unknown one
is answered 200 and ignored, as observed live (no 422). "redirect" makes every call a 302.

An Issue in "issues" is {title, body, state "open" or "closed", labels, comments, created_at}, the last under the name and in
the form the API has (`Created time.Time`, json "created_at": read in modules/structs/issue.go at v15.0.11 and v15.0.12).
A PR in "prs" is {title, body, head (a branch of the bare repository), base, state "open" or "closed", merged,
and optionally mergeable, oid (a head SHA instead of the branch's)}; Issues and PRs share one number sequence.
"statuses" maps a SHA to its statuses, as POST /statuses/<sha> stores them with a per-SHA "index", and the combined
status answers the latest of each context under the key `status` (the key the Forgejo struct has; the create call takes
`state`). With no status it answers `"statuses": null`, as the server does (read in routers/api/v1/repo/status.go and
modules/structs/status.go at v15.0.11 and v15.0.12, not observed). "protection_contexts" is the base branch's required contexts (null: no status check rule). "gate_seq" maps a
SHA to the states the `gate / gate (pull_request)` status takes on successive reads of its combined status, then keeps
the last ("empty": no such status, "unreadable": the read fails with a 502). "revoke_on_pending" and "change_on_pending"
({"pr": n, "set": {...}} fields of the PR) act when a combined status read holds a pending status, as a rejection
or a push, retarget or close would meanwhile. "merge_reply" ({"code", "message"}) answers every merge with it;
"block_outdated" makes a merge of a head behind its base a 405. "retarget_children" (default true) is the server
setting RETARGET_CHILDREN_ON_MERGE, which acts only when the merge sends delete_branch_after_merge. "read_fault" maps
"pr", "status" or "compare" to {"after": n, "mode": "error" | "garbage" | "reply"}: that read succeeds n times, then fails
with a 502, answers text that is not JSON, or answers the JSON under "reply". "remote_files" lists the paths the contents API finds on the default branch. "protections" are the branch protection rules
(POST stores the body as sent); "protections_forbidden" answers every protection call with a 403, as a token without
admin rights would get (read in the source, not run). POST /labels without a `color` is a 422, as the swagger's `required` says.
"""

import json
import re
import subprocess
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = "secret-token"
REPO = "me/repo"
API = "/api/v1/repos/" + REPO
GATE_CONTEXT = "gate / gate (pull_request)"


def fresh():
    return {"next": 1, "issues": {}, "prs": {}, "statuses": {}, "labels": [], "requests": [], "max_items": 50}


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
    return {"number": int(n), "title": i["title"], "body": i["body"], "state": i["state"], "created_at": i["created_at"],
            "labels": [{"name": l} for l in i["labels"]], "html_url": f"https://forge.test/{REPO}/issues/{n}"}


def git(bare, *args):
    return subprocess.run(["git", "--git-dir", bare, *args], text=True, capture_output=True).stdout.strip()


def pr_json(state, bare, n):
    p = state["prs"][n]
    sha = p.get("oid") or git(bare, "rev-parse", f"refs/heads/{p['head']}")
    return {"number": int(n), "title": p["title"], "body": p["body"], "state": p["state"], "merged": p.get("merged", False),
            "mergeable": p.get("mergeable", True), "html_url": f"https://forge.test/{REPO}/pulls/{n}",
            "head": {"label": p["head"], "ref": f"refs/pull/{n}/head", "sha": sha}, "base": {"ref": p["base"]}}


def fault(state, key):
    """Fail this read as the state's "read_fault" says (counts kept in "read_calls")."""
    spec = state.get("read_fault", {}).get(key)
    if spec:
        calls = state.setdefault("read_calls", {})
        calls[key] = calls.get(key, 0) + 1
        if calls[key] > spec.get("after", 0):
            if spec["mode"] == "reply":
                raise Reply(200, spec["reply"])
            raise Reply(200, "<html>boom</html>") if spec["mode"] == "garbage" else Reply(502, {"message": "bad gateway"})


def combined_status(state, query, url, sha):
    """The latest status of each context (the highest index), as GET /commits/<sha>/status answers."""
    seq = state.get("gate_seq", {}).get(sha)
    if seq:
        if len(seq) > 1:
            state["gate_seq"][sha] = seq[1:]
        if seq[0] == "unreadable":
            raise Reply(502, {"message": "bad gateway"})
        if seq[0] == "empty":
            state["statuses"][sha] = [s for s in state["statuses"].get(sha, []) if s["context"] != GATE_CONTEXT]
        else:
            state["statuses"].setdefault(sha, []).append({"context": GATE_CONTEXT, "status": seq[0], "description": "", "target_url": "",
                                                          "index": len(state["statuses"].get(sha, [])) + 1})
    latest = {}
    for s in sorted(state["statuses"].get(sha, []), key=lambda s: s["index"]):
        latest[s["context"]] = s
    if any(s["status"] == "pending" for s in latest.values()):
        if state.get("revoke_on_pending"):
            state["statuses"][sha].append({"context": "teamflow/code-review", "status": "failure", "description": "REQUEST_CHANGES",
                                           "target_url": "", "index": len(state["statuses"][sha]) + 1})
        if state.get("change_on_pending"):
            change = state.pop("change_on_pending")
            state["prs"][change["pr"]].update(change["set"])
    items, link = paged(state, query, list(latest.values()), url)
    if not items:  # the server's empty CombinedStatus: its nil slice is null, not []
        return {"sha": "", "statuses": None, "total_count": 0}, link
    return {"sha": sha, "statuses": items, "total_count": len(latest)}, link


def routes(state, method, path, query, body, fake):
    """Answer one request: raises Reply for a status other than 200."""
    base_url, bare = fake.url, fake.bare
    def match(verb, pattern):
        found = re.fullmatch(API + pattern, path)
        return found.groups() if method == verb and found else None

    if state.get("redirect"):  # "redirect": every call answers 302 to the same route, as a moved server might
        raise Reply(302, None, {"Location": base_url + path + "?again=1"})
    if method == "GET" and path == API:
        raise Reply(200, {"full_name": REPO, "default_branch": "main"})
    if (m := match("GET", "/labels")) is not None:
        items, link = paged(state, query, [{"name": l} for l in state["labels"]], base_url + path)
        raise Reply(200, items, link)
    if (m := match("POST", "/labels")) is not None:
        if not body.get("color"):
            raise Reply(422, {"message": "Color: Required"})
        state["labels"].append(body["name"])
        raise Reply(201, {"name": body["name"]})
    if (m := match("GET", "/contents/(.+)")) is not None:
        if m[0] not in state.get("remote_files", []):
            raise Reply(404, {"message": "not found"})
        raise Reply(200, {"path": m[0]})
    if (m := match("GET", "/branch_protections")) is not None or (m := match("POST", "/branch_protections")) is not None:
        if state.get("protections_forbidden"):
            raise Reply(403, {"message": "user should be an owner or a collaborator with admin write of a repository"})
        if method == "POST":
            state.setdefault("protections", []).append(body)
            raise Reply(201, body)
        raise Reply(200, state.get("protections", []))
    if (m := match("GET", "/issues")) is not None:
        want = [i for i in query.get("labels", [""])[0].split(",") if i]  # AND, as Forgejo's labels= is
        items = [issue_json(state, n) for n, i in state["issues"].items()
                 if query.get("state", ["open"])[0] in (i["state"], "all") and set(want) <= set(i["labels"])]
        items, link = paged(state, query, items, base_url + path)
        raise Reply(200, items, link)
    if (m := match("POST", "/issues")) is not None:
        n = str(state["next"])
        state["next"] += 1
        state["issues"][n] = {"title": body["title"], "body": body["body"], "state": "open", "labels": [], "comments": [],
                              "created_at": f"2025-12-{int(n):02}T09:00:00+01:00"}
        raise Reply(201, issue_json(state, n))
    if (m := match("GET", r"/issues/(\d+)")) is not None:
        if m[0] in state["prs"]:  # the issues route answers for PRs too, marked by a pull_request object
            raise Reply(200, {"number": int(m[0]), "pull_request": {}, "labels": []})
        if m[0] not in state["issues"]:
            raise Reply(404, {"message": "issue does not exist"})
        raise Reply(200, issue_json(state, m[0]))
    if (m := match("PATCH", r"/issues/(\d+)")) is not None:
        state["issues"][m[0]]["state"] = body["state"]
        raise Reply(201, issue_json(state, m[0]))
    if (m := match("GET", r"/issues/(\d+)/comments")) is not None:  # a PR's conversation comments are its Issue's
        thread = state["prs"][m[0]].setdefault("comments", []) if m[0] in state["prs"] else state["issues"][m[0]]["comments"]
        items, link = paged(state, query, thread, base_url + path)
        raise Reply(200, items, link)
    if (m := match("POST", r"/issues/(\d+)/comments")) is not None:
        state["issues"][m[0]]["comments"].append({"created_at": "2026-01-01T00:00:00Z", "body": body["body"],
                                                  "user": {"login": "fake"}})
        raise Reply(201, state["issues"][m[0]]["comments"][-1])
    if (m := match("POST", r"/issues/(\d+)/labels")) is not None:
        # a name that is not a label of the repository is dropped without an error (observed live: 200 and [])
        have = state["issues"][m[0]]["labels"]
        have += [l for l in dict.fromkeys(body["labels"]) if l in state["labels"] and l not in have]
        raise Reply(200, [{"name": l} for l in have])
    if (m := match("DELETE", r"/issues/(\d+)/labels/(.+)")) is not None:
        have = state["issues"][m[0]]["labels"]
        name = urllib.parse.unquote(m[1])
        if name not in have:
            raise Reply(404, {"message": "label is not on the issue"})
        have.remove(name)
        raise Reply(204)
    if (m := match("POST", "/pulls")) is not None:
        n = str(state["next"])
        state["next"] += 1
        state["prs"][n] = {"title": body["title"], "body": body["body"], "head": body["head"], "base": body["base"], "state": "open"}
        raise Reply(201, pr_json(state, bare, n))
    if (m := match("GET", "/pulls")) is not None:
        shown = {"open": ["open"], "closed": ["closed"], "all": ["open", "closed"]}[query.get("state", ["open"])[0]]
        items = [pr_json(state, bare, n) for n, p in state["prs"].items() if p["state"] in shown]
        items, link = paged(state, query, items, base_url + path)
        raise Reply(200, items, link)
    if (m := match("GET", r"/pulls/(\d+)")) is not None:
        fault(state, "pr")
        raise Reply(200, pr_json(state, bare, m[0]))
    if (m := match("PATCH", r"/pulls/(\d+)")) is not None:
        state["prs"][m[0]].update({k: v for k, v in body.items() if k in ("title", "body", "base")})
        raise Reply(201, pr_json(state, bare, m[0]))
    if (m := match("GET", r"/pulls/(\d+)/files")) is not None:
        pr = pr_json(state, bare, m[0])
        names = git(bare, "diff", "--name-only", f"{pr['base']['ref']}...{pr['head']['sha']}").split()
        items, link = paged(state, query, [{"filename": f} for f in names], base_url + path)
        raise Reply(200, items, link)
    if (m := match("GET", r"/pulls/(\d+)/reviews")) is not None:
        items, link = paged(state, query, [r for r in state.get("reviews", []) if r["pr"] == m[0]], base_url + path)
        raise Reply(200, items, link)
    if (m := match("POST", r"/pulls/(\d+)/reviews")) is not None:
        state.setdefault("reviews", []).append({"pr": m[0], "user": {"login": "fake"}, "submitted_at": "2026-01-02T00:00:00Z",
                                                "state": body["event"], "body": body["body"], "commit_id": body["commit_id"]})
        raise Reply(200, state["reviews"][-1])
    if (m := match("POST", r"/pulls/(\d+)/merge")) is not None:
        pr = pr_json(state, bare, m[0])
        if state.get("merge_reply"):
            raise Reply(state["merge_reply"]["code"], {"message": state["merge_reply"]["message"]})
        if body.get("head_commit_id") != pr["head"]["sha"]:
            raise Reply(409, {"message": "head commit changed"})
        if state.get("block_outdated") and git(bare, "rev-list", "--count", f"{pr['head']['sha']}..{pr['base']['ref']}") != "0":
            raise Reply(405, {"message": "the head branch is behind the base branch"})
        state["prs"][m[0]].update(state="closed", merged=True)
        if body.get("delete_branch_after_merge") and state.get("retarget_children", True):
            for other in state["prs"].values():
                if other["state"] == "open" and other["base"] == pr["head"]["label"]:
                    other["base"] = pr["base"]["ref"]
        raise Reply(200)
    if (m := match("GET", r"/branches/(.+)")) is not None:
        contexts = state.get("protection_contexts")
        raise Reply(200, {"name": m[0], "enable_status_check": contexts is not None, "status_check_contexts": contexts or []})
    if (m := match("GET", r"/commits/([0-9a-f]+)/status")) is not None:
        fault(state, "status")
        data, link = combined_status(state, query, base_url + path, m[0])
        raise Reply(200, data, link)
    if (m := match("POST", r"/statuses/([0-9a-f]+)")) is not None:
        have = state["statuses"].setdefault(m[0], [])
        have.append({"context": body["context"], "status": body["state"], "description": body.get("description", ""),
                     "target_url": body.get("target_url", ""), "index": len(have) + 1})
        raise Reply(201, have[-1])
    if (m := match("GET", r"/compare/(.+)\.\.\.(.+)")) is not None:
        fault(state, "compare")
        raise Reply(200, {"total_commits": int(git(bare, "rev-list", "--count", f"{m[0]}..{m[1]}") or 0)})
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
                state["requests"].append({"method": method, "path": self.path, "body": body, "agent": self.headers.get("User-Agent")})
                if (self.headers.get("User-Agent") or "").startswith("Python-urllib"):  # the live instance's Cloudflare answers so
                    reply = Reply(403, "error code: 1010")
                elif self.headers.get("Authorization") != f"token {TOKEN}":
                    reply = Reply(401, {"message": "token is required"})
                else:
                    try:
                        routes(state, method, parsed.path, urllib.parse.parse_qs(parsed.query), body, fake)
                    except Reply as r:
                        reply = r
                    except Exception as e:  # a route the fake cannot answer: say so instead of dropping the connection
                        reply = Reply(500, {"message": f"fake_forgejo: {type(e).__name__}: {e}"})
                with open(fake.state_path, "w", encoding="utf-8") as f:
                    json.dump(state, f, indent=2)
            raw = b"" if reply.data is None else (reply.data if isinstance(reply.data, str) else json.dumps(reply.data)).encode()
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

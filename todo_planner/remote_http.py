"""Pull/push of the todo file on the todo-planner server over HTTP(S), standard library only.

  GET /api/todo                     -> {"text", "meta", "etag"}
  PUT /api/todo  If-Match: <etag>   -> 200, or 409 if the server changed after the GET
The same compare-and-swap as the SSH transport (sync.py), with a Bearer token.
"""
import json
import urllib.error
import urllib.request

TIMEOUT = 15


class Http:
    def __init__(self, token):
        self.token = token
        self.error = None   # why the last call failed, for the status message

    def _request(self, method, url, body=None, headers=None):
        h = {"Accept": "application/json", "Authorization": "Bearer " + (self.token or "")}
        h.update(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            h["Content-Type"] = "application/json"
        req = urllib.request.Request(url.rstrip("/") + "/api/todo", data=data, method=method, headers=h)
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return json.loads(r.read().decode("utf-8"))

    def pull(self, remote):
        """(text, timestamps, etag), or None if the server does not answer (reason in self.error)."""
        self.error = None
        try:
            r = self._request("GET", remote)
        except urllib.error.HTTPError as e:
            self.error = "token non valido (todo token ...)" if e.code == 401 else "errore del server: HTTP %d" % e.code
            return None
        except (OSError, ValueError) as e:
            self.error = "non raggiungibile (%s)" % getattr(e, "reason", e)
            return None
        meta = r.get("meta")
        return r.get("text") or "", meta if isinstance(meta, dict) else {}, r.get("etag") or ""

    def push(self, remote, text, meta, token):
        """"ok", "changed" (the server changed after the pull: sync again) or "error"."""
        self.error = None
        try:
            self._request("PUT", remote, {"text": text, "meta": meta}, {"If-Match": '"%s"' % token})
            return "ok"
        except urllib.error.HTTPError as e:
            if e.code == 409:
                return "changed"
            self.error = "errore del server: HTTP %d" % e.code
            return "error"
        except (OSError, ValueError) as e:
            self.error = "non raggiungibile (%s)" % getattr(e, "reason", e)
            return "error"


def is_http(remote):
    return remote.startswith("http://") or remote.startswith("https://")

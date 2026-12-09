import http.client
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from findery.serverside_demo import PersistentWorkspace
from findery.store import Problem
from findery.vercel_host import VercelHandler


class MemoryBlob:
    def __init__(self):
        self.files = {}

    def read(self, identifier):
        return self.files.get(identifier)

    def write(self, identifier, content, etag):
        previous = self.files.get(identifier, (None, None))[1]
        if etag != previous:
            raise Problem(409, "Snapshot changed.")
        next_etag = str(int(previous or "0") + 1)
        self.files[identifier] = content, next_etag
        return next_etag


class ServerlessDemoTests(unittest.TestCase):
    key = b"t" * 32

    def test_workspace_reloads_on_a_fresh_process_and_prevents_lost_updates(self):
        blob = MemoryBlob()
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as left, tempfile.TemporaryDirectory() as right:
            initial = PersistentWorkspace(first, blob, self.key)
            workspace, flow = initial.create()
            with flow.store.connection() as conn:
                owner = conn.execute("SELECT id FROM users WHERE username = 'avery'").fetchone()[0]
            token = flow.session(owner)
            initial.save()
            writer = PersistentWorkspace(left, blob, self.key)
            stale = PersistentWorkspace(right, blob, self.key)
            resumed = writer.get(workspace)
            self.assertEqual(resumed.actor(token)["id"], owner)
            stale.get(workspace)
            resumed.logout(token)
            writer.save()
            with self.assertRaises(Problem) as failure:
                stale.save()
            self.assertEqual(failure.exception.status, 409)

    def test_rewritten_vercel_requests_preserve_demo_claim_and_pickup(self):
        host = "findery-detective.vercel.app"
        origin = "https://" + host
        blob = MemoryBlob()
        cookies = {}
        with (patch("findery.vercel_host.allowed_hosts", return_value={host}),
              patch("findery.vercel_host.configured_workspace",
                    side_effect=lambda path: PersistentWorkspace(path, blob, self.key)),
              ThreadingHTTPServer(("127.0.0.1", 0), VercelHandler) as server):
            worker = threading.Thread(target=server.serve_forever)
            worker.start()

            def request(path, payload=None):
                reply = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=7)
                try:
                    headers = {"Host": host, "Cookie": "; ".join(f"{key}={value}" for key, value in cookies.items())}
                    method, data = "GET", None
                    if payload is not None:
                        method, data = "POST", json.dumps(payload)
                        headers.update({"Origin": origin, "X-Findery": "1", "Content-Type": "application/json"})
                    reply.request(method, "/api/index?findery_path=" + path, body=data, headers=headers)
                    response = reply.getresponse()
                    for label, value in response.getheaders():
                        if label.lower() == "set-cookie":
                            key, contents = value.split(";", 1)[0].split("=", 1)
                            cookies[key] = contents
                    return response.status, json.loads(response.read())
                finally:
                    reply.close()

            try:
                self.assertEqual(request("/api/demo", {"role": "owner"})[0], 200)
                self.assertEqual(len(blob.files), 1)
                _, state = request("/api/state")
                match = next(record for record in state["matches"] if record["status"] == "candidate")
                match_path = f"/api/matches/{match['id']}"
                answer = {"answers": ["white mountain sticker", "violet triangle"]}
                status, result = request(match_path + "/verify", answer)
                self.assertEqual(status, 200)
                self.assertTrue(result["verified"])
                self.assertEqual(request("/api/demo", {"role": "desk"})[0], 200)
                self.assertEqual(request(match_path + "/recover", {"code": result["pickup_code"]}), (200, {"recovered": True}))
                self.assertEqual(request("/api/demo", {"role": "owner"})[0], 200)
                self.assertEqual(request("/api/state")[1]["notices"][0]["kind"], "recovered")
            finally:
                server.shutdown()
                worker.join()

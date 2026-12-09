import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from findery.hosting import HostedWorkspaces
from findery.http_api import CampusServer


class HostedDemoTests(unittest.TestCase):
    def test_browser_workspaces_are_isolated_and_https_cookies_are_scoped(self):
        host = "findery-detective-123456.us-central1.run.app"
        with tempfile.TemporaryDirectory() as directory:
            studios = HostedWorkspaces(Path(directory))
            with CampusServer(0, None, True, public_host=host, workspaces=studios) as server:
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    first = self.request(server, host, "/api/demo", {"role": "owner"})
                    second = self.request(server, host, "/api/demo", {"role": "owner"})
                    self.assertEqual((first[0], second[0]), (200, 200))
                    self.assertEqual(len(first[2]), 2)
                    for header in first[2]:
                        self.assertTrue(header.startswith("__Host-"))
                        self.assertIn("; Secure", header)
                        self.assertIn("; HttpOnly", header)

                    cookies_a, cookies_b = map(self.cookie_header, (first, second))
                    state_a = self.request(server, host, "/api/state", cookies=cookies_a)[1]
                    state_b = self.request(server, host, "/api/state", cookies=cookies_b)[1]
                    self.assertNotEqual(state_a["user"]["id"], state_b["user"]["id"])
                    match_a = state_a["matches"][0]
                    claimed = self.request(server, host, f"/api/matches/{match_a['id']}/verify",
                                           {"answers": ["white mountain sticker", "violet triangle"]}, cookies_a)
                    self.assertTrue(claimed[1]["verified"])
                    state_b = self.request(server, host, "/api/state", cookies=cookies_b)[1]
                    self.assertEqual(state_b["matches"][0]["status"], "candidate")
                    wrong_workspace = cookies_a.split("; ")[0] + "; " + cookies_b.split("; ")[1]
                    self.assertEqual(self.request(server, host, "/api/state", cookies=wrong_workspace)[0], 401)
                    self.assertEqual(self.request(server, host, "/api/signup", {})[0], 404)
                    self.assertEqual(self.request(server, host, "/api/demo", {"role": "owner"},
                                                  origin="http://" + host)[0], 403)
                finally:
                    server.shutdown()
                    thread.join()

    @staticmethod
    def cookie_header(response):
        return "; ".join(header.split(";", maxsplit=1)[0] for header in response[2])

    @staticmethod
    def request(server, host, endpoint, data=None, cookies="", origin=None):
        session = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
        try:
            headers = {"Host": host, "Cookie": cookies}
            if data is not None:
                headers.update({"Origin": origin or f"https://{host}", "Content-Type": "application/json",
                                "X-Findery": "1"})
            session.request("GET" if data is None else "POST", endpoint,
                            body=None if data is None else json.dumps(data), headers=headers)
            reply = session.getresponse()
            return (reply.status, json.loads(reply.read()),
                    [value for name, value in reply.getheaders() if name == "Set-Cookie"])
        finally:
            session.close()

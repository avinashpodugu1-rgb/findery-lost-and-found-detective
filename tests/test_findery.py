import base64
import concurrent.futures
import contextlib
import http.client
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from findery import cases, demo, evidence, intake
from findery.__main__ import background_agent
from findery.http_api import CampusServer
from findery.store import Problem, Store, epoch
from findery.workflow import Workflow


class EvidenceTests(unittest.TestCase):
    def test_description_synonyms_and_unicode(self):
        self.assertEqual(evidence.terms("Grey flask with a mountain decal"),
                         evidence.terms("Gray bottle with a mountain sticker"))
        self.assertEqual(evidence.normalize("  GRÉEN—ÉTUI "), "gréen étui")
        self.assertLess(evidence.text_similarity(["bottle"], ["bottle"]), 0.30)

    def test_photo_distinguishes_second_capture_from_distractor(self):
        original = evidence.photo_features(base64.b64decode(demo.load_photo("bottle")))
        alternate = evidence.photo_features(base64.b64decode(demo.load_photo("bottle", True)))
        distractor = evidence.photo_features(base64.b64decode(demo.load_photo("wallet")))
        self.assertGreater(evidence.photo_similarity(original, alternate), 0.90)
        self.assertGreater(evidence.photo_similarity(original, alternate),
                           evidence.photo_similarity(original, distractor) + 0.20)

    def test_rank_uses_location_time_and_missing_photo(self):
        baseline = {"category": "Bottle", "zone": "Central Library", "event_at": 100000,
                    "terms": evidence.terms("forest green metal bottle gray cap"), "visual": None}
        score, signals = evidence.compare(baseline, dict(baseline, event_at=103600))
        farther_score, _ = evidence.compare(baseline, dict(baseline, zone="Sports Complex", event_at=120000))
        self.assertGreater(score, farther_score)
        self.assertIsNone(signals["photo"])
        self.assertIsNone(evidence.compare(baseline, dict(baseline, event_at=100000 - 7 * 3600)))
        self.assertIsNone(evidence.compare(baseline, dict(baseline, event_at=100000 + 31 * 86400)))
        self.assertIsNone(evidence.compare(baseline, dict(baseline, category="Wallet")))


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = Store(Path(self.directory.name) / "tests.sqlite3")
        self.flow = Workflow(self.store)
        self.owner = self.person("owner")
        self.finder = self.person("finder")
        self.staff = self.person("keeper", role="staff")

    def person(self, username, role="member"):
        return self.flow.account({"name": username.title(), "username": username,
                                  "password": "unittest-local-password"}, role)

    @staticmethod
    def body(kind, **overrides):
        report = {"kind": kind, "category": "Bottle", "title": "Forest green steel bottle",
                  "description": "Forest green insulated steel bottle with a gray loop cap.",
                  "zone": "Central Library", "event_at": epoch() - (3600 if kind == "lost" else 60)}
        if kind == "found":
            report["questions"] = [{"index": 0, "answer": "white moon\nwhite crescent"},
                                   {"index": 1, "answer": "purple triangle"}]
        report.update(overrides)
        return report

    def drain(self):
        while self.flow.process_job():
            pass

    def pair(self, photo=False):
        first = self.body("lost")
        second = self.body("found")
        if photo:
            first["photo"] = demo.load_photo("bottle")
            second["photo"] = demo.load_photo("bottle", True)
        lost = self.flow.add_report(self.owner, first)
        found = self.flow.add_report(self.finder, second)
        self.drain()
        return lost, found, self.flow.dashboard(self.owner)["matches"][0]["id"]

    def verify(self, user, match, answers=None):
        return self.flow.verify(user, match, {"answers": answers or ["White Crescent!", "PURPLE TRIANGLE"]})

    def assert_problem(self, status, action):
        with self.assertRaises(Problem) as error:
            action()
        self.assertEqual(error.exception.status, status)

    def test_full_workflow_and_both_recipients(self):
        lost, found, match = self.pair(photo=True)
        owner_state = self.flow.dashboard(self.owner)
        self.assertNotIn("pickup_code", owner_state["matches"][0])
        self.assertEqual(owner_state["matches"][0]["lost_id"], lost)
        self.assertGreaterEqual(owner_state["matches"][0]["evidence"]["photo"], 90)
        self.assertEqual(self.flow.questions(self.owner, match)["remaining"], 3)
        outcome = self.verify(self.owner, match)
        self.assertTrue(outcome["verified"])
        code = outcome["pickup_code"]
        self.assertEqual(self.flow.staff_queue(self.staff)[0]["found_id"], found)
        self.assertNotIn("pickup_code", self.flow.staff_queue(self.staff)[0])
        self.assert_problem(403, lambda: self.flow.recover(self.owner, match, {"code": code}))
        wrong_code = "22222222" if code != "22222222" else "33333333"
        self.assert_problem(400, lambda: self.flow.recover(self.staff, match, {"code": wrong_code}))
        self.assertTrue(self.flow.recover(self.staff, match, {"code": code})["recovered"])
        self.assert_problem(404, lambda: self.flow.recover(self.staff, match, {"code": code}))
        for person in (self.owner, self.finder):
            final = self.flow.dashboard(person)
            self.assertEqual(final["reports"][0]["state"], "recovered")
            self.assertEqual(final["notices"][0]["kind"], "recovered")

    def test_matches_in_both_arrival_orders_and_deduplicates(self):
        self.flow.add_report(self.finder, self.body("found"))
        self.drain()
        self.assertEqual(self.flow.dashboard(self.finder)["notices"][0]["kind"], "report")
        self.flow.add_report(self.owner, self.body("lost"))
        self.drain()
        self.assertEqual(len(self.flow.dashboard(self.owner)["matches"]), 1)
        self.assertEqual(sum(row["kind"] == "match" for row in self.flow.dashboard(self.finder)["notices"]), 1)

    def test_jobs_survive_restart(self):
        self.flow.add_report(self.owner, self.body("lost"))
        self.flow.add_report(self.finder, self.body("found"))
        restarted = Workflow(Store(self.store.path))
        while restarted.process_job():
            pass
        self.assertEqual(len(restarted.dashboard(self.owner)["matches"]), 1)
        self.assertEqual(restarted.dashboard(self.owner)["queued"], 0)

    def test_claim_lock_applies_across_duplicate_reports(self):
        _, _, match = self.pair()
        self.flow.add_report(self.owner, self.body("lost"))
        self.drain()
        duplicate = next(row["id"] for row in self.flow.dashboard(self.owner)["matches"] if row["id"] != match)
        for remaining, identifier in ((2, match), (1, duplicate), (0, match)):
            self.assertEqual(self.verify(self.owner, identifier, ["unknown", "unknown"]),
                             {"verified": False, "remaining": remaining})
        self.assert_problem(429, lambda: self.verify(self.owner, duplicate))

    def test_claim_race_only_one_owner_can_reserve(self):
        _, found, initial = self.pair()
        second_owner = self.person("second")
        self.flow.add_report(second_owner, self.body("lost"))
        self.drain()
        second = self.flow.dashboard(second_owner)["matches"][0]["id"]

        def claim(actor, identifier):
            try:
                return self.verify(actor, identifier)["verified"]
            except Problem as error:
                self.assertEqual(error.status, 409)
                return False

        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            first_result = pool.submit(claim, self.owner, initial)
            second_result = pool.submit(claim, second_owner, second)
            self.assertEqual(sum([first_result.result(), second_result.result()]), 1)
        self.assertEqual(self.flow.staff_queue(self.staff)[0]["found_id"], found)
        self.assertEqual(len(self.flow.staff_queue(self.staff)), 1)

    def test_private_artifacts_and_role_access(self):
        lost, found, match = self.pair(photo=True)
        self.assert_problem(404, lambda: self.flow.questions(self.finder, match))
        self.assert_problem(404, lambda: self.flow.photo(self.owner, found))
        self.assert_problem(404, lambda: self.flow.photo(self.staff, found))
        self.assert_problem(403, lambda: self.flow.staff_queue(self.finder))
        self.assertTrue(self.flow.photo(self.owner, lost).startswith(b"\x89PNG"))
        self.verify(self.owner, match)
        self.assertTrue(self.flow.photo(self.staff, found).startswith(b"\x89PNG"))
        self.assertNotIn("white moon", json.dumps(self.flow.dashboard(self.finder)))
        with self.store.connection() as conn:
            self.assertNotIn("white moon", conn.execute("SELECT answer_hashes FROM proof LIMIT 1").fetchone()[0])

    def test_invalid_input_leaves_no_jobs(self):
        self.assert_problem(400, lambda: self.flow.add_report(self.finder, self.body("found", photo="bad")))
        self.assert_problem(400, lambda: self.flow.add_report(self.finder, self.body("found", questions=[])))
        self.assert_problem(400, lambda: self.flow.add_report(self.finder, self.body("found", zone=[])))
        self.assertEqual(self.flow.dashboard(self.finder)["queued"], 0)

    def test_duplicates_warn_without_leaking_other_accounts_or_writing(self):
        body = self.body("lost")
        first = self.flow.add_report(self.owner, body, check_duplicates=True)
        with self.assertRaises(Problem) as failure:
            self.flow.add_report(self.owner, body, check_duplicates=True)
        self.assertEqual(failure.exception.status, 409)
        self.assertEqual(failure.exception.details["duplicate"]["id"], first)
        self.assertEqual(len(self.flow.dashboard(self.owner)["reports"]), 1)
        self.flow.add_report(self.finder, body, check_duplicates=True)
        self.flow.add_report(self.owner, dict(body, confirm_duplicate=True), check_duplicates=True)
        self.assertEqual(len(self.flow.dashboard(self.owner)["reports"]), 2)

    def test_detective_draft_preserves_details_without_inventing_them(self):
        draft = intake.draft({"kind": "lost", "item": "Wireless earphones", "appearance": "Warm white oval charging case",
                              "detail": "", "zone": "Science Hall", "event_at": epoch() - 10})
        self.assertEqual(draft["category"], "Electronics")
        self.assertEqual(draft["description"], "Warm white oval charging case.")
        self.assertEqual(draft["zone"], "Science Hall")
        self.assertEqual(len(self.flow.dashboard(self.owner)["reports"]), 0)

    def test_expired_reports_stop_matching_and_owner_can_renew(self):
        lost = self.flow.add_report(self.owner, self.body("lost"))
        with self.store.connection(write=True) as conn:
            conn.execute("INSERT INTO report_lifecycle VALUES (?, ?)", (lost, epoch() - 1))
        self.flow.add_report(self.finder, self.body("found"))
        self.drain()
        state = self.flow.dashboard(self.owner)
        self.assertEqual(state["reports"][0]["state"], "expired")
        self.assertEqual(state["matches"], [])
        self.assert_problem(404, lambda: cases.renew(self.flow, self.finder, lost))
        self.assertGreater(cases.renew(self.flow, self.owner, lost)["expires"], epoch())
        self.drain()
        self.assertEqual(self.flow.dashboard(self.owner)["matches"][0]["status"], "candidate")
        self.assert_problem(409, lambda: cases.renew(self.flow, self.owner, lost))

    def test_dismissed_candidate_cannot_be_claimed(self):
        _, _, match = self.pair()
        self.assert_problem(404, lambda: cases.dismiss(self.flow, self.finder, match))
        self.assertEqual(cases.dismiss(self.flow, self.owner, match), {"dismissed": True})
        self.assertEqual(self.flow.dashboard(self.owner)["matches"], [])
        self.assert_problem(409, lambda: self.verify(self.owner, match))
        self.assertEqual(cases.analytics(self.flow, self.staff)["totals"]["unsuccessful"], 1)

    def test_staff_can_decide_dispute_after_automatic_claim_lock(self):
        _, _, match = self.pair()
        for _ in range(3):
            self.verify(self.owner, match, ["incorrect", "incorrect"])
        cases.dispute(self.flow, self.owner, match, {"reason": "I can show the receipt and a prior photo at the desk."})
        self.assert_problem(403, lambda: cases.staff_disputes(self.flow, self.finder))
        review = cases.staff_disputes(self.flow, self.staff)[0]
        decision = {"decision": "approve", "note": "The original receipt and case markings were inspected at the desk."}
        self.assert_problem(403, lambda: cases.resolve_dispute(self.flow, self.owner, review["id"], decision))
        cases.resolve_dispute(self.flow, self.staff, review["id"], decision)
        self.assertEqual(self.flow.dashboard(self.owner)["matches"][0]["status"], "verified")
        self.assert_problem(404, lambda: cases.resolve_dispute(self.flow, self.staff, review["id"], decision))
        with self.store.connection() as conn:
            self.assertEqual(conn.execute("SELECT resolved_by FROM disputes").fetchone()[0], self.staff["id"])

    def test_review_can_replace_conflicting_pickup_with_explicit_staff_choice(self):
        _, _, first = self.pair()
        challenger = self.person("challenger")
        self.flow.add_report(challenger, self.body("lost"))
        self.drain()
        second = self.flow.dashboard(challenger)["matches"][0]["id"]
        first_code = self.verify(self.owner, first)["pickup_code"]
        self.assertEqual(self.flow.dashboard(challenger)["matches"][0]["status"], "superseded")
        cases.dispute(self.flow, challenger, second, {"reason": "I have the receipt and before-loss photographs."})
        review_id = cases.staff_disputes(self.flow, self.staff)[0]["id"]
        decision = {"decision": "approve", "note": "Desk inspected the dated purchase record and private markings."}
        self.assert_problem(409, lambda: cases.resolve_dispute(self.flow, self.staff, review_id, decision))
        cases.resolve_dispute(self.flow, self.staff, review_id, {**decision, "replace_hold": True})
        self.assert_problem(404, lambda: self.flow.recover(self.staff, first, {"code": first_code}))
        updated = self.flow.dashboard(challenger)["matches"][0]
        self.assertEqual(updated["status"], "verified")
        self.assertTrue(self.flow.recover(self.staff, second, {"code": updated["pickup_code"]})["recovered"])

    def test_analytics_counts_and_scope(self):
        _, _, match = self.pair()
        code = self.verify(self.owner, match)["pickup_code"]
        self.assertEqual(cases.analytics(self.flow, self.staff)["totals"]["pending"], 1)
        self.flow.recover(self.staff, match, {"code": code})
        report = cases.analytics(self.flow, self.staff)
        self.assertEqual(report["scope"], "campus")
        self.assertEqual(report["totals"]["found"], 1)
        self.assertEqual(report["totals"]["rate"], 100)
        self.assertGreaterEqual(report["totals"]["average_seconds"], 3600)
        self.assertEqual(cases.analytics(self.flow, self.owner)["totals"]["found"], 0)

    def test_session_rotation_and_logout(self):
        first = self.flow.session(self.owner["id"])
        self.assertEqual(self.flow.actor(first), self.owner)
        second = self.flow.session(self.finder["id"], first)
        self.assertIsNone(self.flow.actor(first))
        self.assertEqual(self.flow.actor(second), self.finder)
        self.flow.logout(second)
        self.assertIsNone(self.flow.actor(second))

    def test_expired_session_is_rejected(self):
        token = self.flow.session(self.owner["id"])
        with self.store.connection(write=True) as conn:
            conn.execute("UPDATE sessions SET expires = ?", (epoch() - 1,))
        self.assertIsNone(self.flow.actor(token))

    def test_notice_seen_is_account_scoped(self):
        self.pair()
        self.flow.mark_read(self.owner)
        self.assertEqual(self.flow.dashboard(self.owner)["unread"], 0)
        self.assertEqual(self.flow.dashboard(self.finder)["unread"], 2)

    def test_mode_cannot_change(self):
        self.store.set_mode("standard")
        with self.assertRaises(ValueError):
            self.store.set_mode("demo")

    def test_existing_proofs_require_original_key(self):
        self.flow.add_report(self.finder, self.body("found"))
        self.store.path.with_name(self.store.path.name + ".key").unlink()
        with self.assertRaisesRegex(ValueError, "instance key is missing"):
            Store(self.store.path)

    def test_sqlite_integrity(self):
        self.pair()
        with contextlib.closing(sqlite3.connect(self.store.path)) as conn:
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            plan = conn.execute("""EXPLAIN QUERY PLAN SELECT id FROM reports WHERE category = 'Bottle'
                AND kind = 'found' AND state = 'open' AND event_at BETWEEN 1 AND 100""").fetchone()[3]
        self.assertIn("report_candidates", plan)

    def test_real_http_session_background_worker_and_request_checks(self):
        halt = threading.Event()
        with CampusServer(0, self.flow, False) as server:
            http_thread = threading.Thread(target=server.serve_forever)
            agent = threading.Thread(target=background_agent, args=(self.flow, halt))
            http_thread.start()
            agent.start()
            conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=4)
            origin = f"http://127.0.0.1:{server.server_port}"

            def request(path, data=None, token=None, same_origin=True):
                headers = {"Cookie": token} if token else {}
                if data is not None:
                    headers["Content-Type"] = "application/json"
                    if same_origin:
                        headers.update({"Origin": origin, "X-Findery": "1"})
                conn.request("GET" if data is None else "POST", path,
                             body=None if data is None else json.dumps(data), headers=headers)
                response = conn.getresponse()
                content = json.loads(response.read())
                return response, content

            try:
                self.assertEqual(request("/api/demo", {"role": "owner"})[0].status, 404)
                self.assertEqual(request("/api/state")[0].status, 401)
                self.assertEqual(request("/api/login", {}, same_origin=False)[0].status, 403)
                with self.subTest("exactly one request marker is required"):
                    conn.putrequest("POST", "/api/login")
                    conn.putheader("Origin", origin)
                    conn.putheader("Content-Type", "application/json")
                    conn.putheader("Content-Length", "2")
                    conn.putheader("X-Findery", "1")
                    conn.putheader("X-Findery", "1")
                    conn.endheaders(b"{}")
                    duplicate = conn.getresponse()
                    self.assertEqual(duplicate.status, 403)
                    duplicate.read()
                with self.subTest("non-finite numbers are rejected before use"):
                    self.assertEqual(request("/api/login", {"value": float("nan")})[0].status, 400)
                response, _ = request("/api/login", {"username": "owner", "password": "unittest-local-password"})
                self.assertEqual(response.status, 200)
                cookie = response.getheader("Set-Cookie")
                self.assertIn("HttpOnly", cookie)
                self.assertIn("SameSite=Strict", cookie)
                self.assertIn("frame-ancestors 'none'", response.getheader("Content-Security-Policy"))
                session = cookie.split(";", maxsplit=1)[0]
                self.assertEqual(request("/api/reports", self.body("lost"), session)[0].status, 201)
                self.flow.add_report(self.finder, self.body("found"))
                for _ in range(40):
                    response, state = request("/api/state", token=session)
                    if state["matches"]:
                        break
                    halt.wait(0.05)
                self.assertEqual(response.status, 200)
                self.assertEqual(len(state["matches"]), 1)
                self.assertEqual(request("/api/desk", token=session)[0].status, 403)
            finally:
                conn.close()
                halt.set()
                self.flow.wake.set()
                server.shutdown()
                http_thread.join()
                agent.join()


if __name__ == "__main__":
    unittest.main()

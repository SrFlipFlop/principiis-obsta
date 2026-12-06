import csv
import http.cookiejar
import io
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import uuid
from html.parser import HTMLParser


ROOT = Path(__file__).resolve().parents[1]
PHP = os.environ.get("TEST_PHP", "php")
PASSWORD = "relay-test-password"
STAFF_EMAIL = "staff@example.test"
OWNER_EMAIL = "owner@example.test"
OBSERVER_EMAIL = "observer@example.test"


class Page(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.forms = {}
        self.links = []
        self.entries = []
        self.form = None
        self.entry = None
        self.depth = 0
        self.feed(source.decode("utf-8"))

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self.form = attrs.get("action")
        if tag == "input" and self.form and attrs.get("name") == "csrf":
            self.forms[self.form] = attrs["value"]
        if tag == "li":
            if "reply" in attrs.get("class", "").split():
                self.entry = {"text": "", "links": []}
                self.entries.append(self.entry)
            if self.entry is not None:
                self.depth += 1
        if tag == "a" and "href" in attrs:
            href = attrs["href"]
            self.links.append(href)
            if self.entry is not None:
                self.entry["links"].append(href)

    def handle_endtag(self, tag):
        if tag == "form":
            self.form = None
        if tag == "li" and self.entry is not None:
            self.depth -= 1
            if self.depth == 0:
                self.entry = None

    def handle_data(self, data):
        if self.entry is not None:
            self.entry["text"] += data


class Client:
    def __init__(self, case):
        self.case = case
        self.http = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )

    def request(self, method, path, status, *, data=None, content_type=None):
        headers = {"Content-Type": content_type} if content_type else {}
        request = urllib.request.Request(
            self.case.base_url + path, data=data, headers=headers, method=method
        )
        try:
            response = self.http.open(request, timeout=5)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            body = response.read()
            self.case.assertEqual(response.status, status, f"{method} {path}: {body[:500]!r}")
            return body, response.headers

    def api(self, method, path, status, fields=None):
        data = json.dumps(fields).encode() if fields is not None else None
        body, headers = self.request(
            method, path, status, data=data, content_type="application/json" if data else None
        )
        if status != 204:
            self.case.assertEqual(headers.get_content_type(), "application/json")
            return json.loads(body)
        self.case.assertEqual(body, b"")

    def page(self, path):
        return Page(self.request("GET", path, 200)[0])

    def submit(self, page, action, fields, files=()):
        fields = {"csrf": self.page(page).forms[action], **fields}
        if files:
            return self.multipart(action, 200, fields, files)[0]
        body, _ = self.request(
            "POST", action, 200, data=urllib.parse.urlencode(fields).encode(),
            content_type="application/x-www-form-urlencoded",
        )
        return body

    def multipart(self, path, status, fields, files):
        boundary = uuid.uuid4().hex
        parts = []
        for key, value in fields.items():
            parts.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n'
                f'{value}\r\n'.encode()
            )
        for filename, contents in files:
            parts.extend([
                f'--{boundary}\r\nContent-Disposition: form-data; name="files[]"; '
                f'filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode(),
                contents,
                b"\r\n",
            ])
        parts.append(f"--{boundary}--\r\n".encode())
        return self.request(
            "POST", path, status, data=b"".join(parts),
            content_type=f"multipart/form-data; boundary={boundary}",
        )


class RelayRegressions(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.env = {**os.environ, "SUPPORT_DATA_DIR": str(directory / "data")}
        self.log = self.enterContext((directory / "server.log").open("w+b"))
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            self.address = f"127.0.0.1:{listener.getsockname()[1]}"
        self.base_url = f"http://{self.address}"
        self.process = None
        self.addCleanup(self.stop_server)
        self.start_server()
        subprocess.run(
            [PHP, "bin/create-staff", STAFF_EMAIL, PASSWORD, "Support Agent"],
            cwd=ROOT, env=self.env, check=True, capture_output=True,
        )
        self.staff = Client(self)
        self.assertIn(b"You signed in.", self.staff.submit(
            "/login", "/login", {"email": STAFF_EMAIL, "password": PASSWORD}
        ))
        self.owner, self.owner_id = self.customer(OWNER_EMAIL, "Ticket Owner")
        self.observer, self.observer_id = self.customer(OBSERVER_EMAIL, "Case Observer")

    def start_server(self):
        self.process = subprocess.Popen(
            [PHP, "-S", self.address, "-t", "public", "public/router.php"],
            cwd=ROOT, env=self.env, stdout=self.log, stderr=subprocess.STDOUT,
        )
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and self.process.poll() is None:
            try:
                with urllib.request.urlopen(self.base_url + "/ready", timeout=0.25) as response:
                    if response.status == 200:
                        return
            except urllib.error.URLError:
                time.sleep(0.05)
        self.log.seek(0)
        self.fail(f"Relay did not start. Server log:\n{self.log.read().decode(errors='replace')}")

    def stop_server(self):
        if self.process is not None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self.process = None

    def customer(self, email, name):
        client = Client(self)
        account = client.api("POST", "/api/customers", 201, {
            "email": email, "password": PASSWORD, "name": name,
        })
        client.api("POST", "/api/session", 200, {"email": email, "password": PASSWORD})
        return client, account["id"]

    def organization_ticket(self):
        organization = self.staff.api("POST", "/api/organizations", 201, {"name": "Field Team"})
        organization_page = f"/organizations/{organization['id']}"
        members = f"/api{organization_page}/members"
        for email in (OWNER_EMAIL, OBSERVER_EMAIL):
            self.staff.api("PUT", members, 204, {"email": email})
        body, _ = self.owner.multipart("/api/tickets", 201, {
            "organization_id": organization["id"],
            "subject": "Field case",
            "message": "Opening message",
        }, [("opening.txt", b"opening attachment")])
        return organization_page, json.loads(body)

    def assert_observer_access(self, ticket, allowed):
        ticket_page = f"/tickets/{ticket['id']}"
        listing = self.observer.api("GET", "/api/tickets", 200)
        self.assertEqual(ticket["id"] in [row["id"] for row in listing], allowed)
        self.assertEqual(ticket_page in self.observer.page("/tickets").links, allowed)
        search = "/tickets?q=opening%20message"
        matches = self.observer.api("GET", f"/api{search}", 200)
        self.assertEqual(ticket["id"] in [row["id"] for row in matches], allowed)
        self.assertEqual(ticket_page in self.observer.page(search).links, allowed)
        expected = 200 if allowed else 404
        self.observer.api("GET", f"/api{ticket_page}", expected)
        self.observer.request("GET", ticket_page, expected)
        file_id = ticket["timeline"][0]["attachments"][0]["id"]
        self.observer.request("GET", f"/api/attachments/{file_id}/download", expected)
        if not allowed:
            self.observer.api("POST", f"/api{ticket_page}/replies", 404, {"message": "Blocked"})
            draft = f"/api{ticket_page}/drafts/reply"
            self.observer.api("GET", draft, 404)
            self.observer.api("PUT", draft, 404, {"message": "Blocked"})
            self.observer.api("DELETE", draft, 404)

    def test_returning_member_needs_a_new_invitation(self):
        organization_page, ticket = self.organization_ticket()
        ticket_page = f"/tickets/{ticket['id']}"
        members = f"/api{organization_page}/members"
        observers = f"/api{ticket_page}/observers"
        invitation = {"customer_id": self.observer_id}
        self.owner.api("PUT", observers, 204, invitation)
        self.assert_observer_access(ticket, True)

        # Remove the member while the ticket invitation is still active.
        self.assertIn(b"Member removed.", self.staff.submit(
            organization_page, f"{organization_page}/members/{self.observer_id}/remove", {}
        ))
        self.assert_observer_access(ticket, False)
        self.assertEqual(self.owner.api("GET", f"/api{ticket_page}", 200)["observers"], [])

        self.staff.api("PUT", members, 204, {"email": OBSERVER_EMAIL})
        self.assert_observer_access(ticket, False)
        self.assertIn(b"Observer added.", self.owner.submit(
            ticket_page, f"{ticket_page}/observers", invitation
        ))
        self.assert_observer_access(ticket, True)
        self.assertIn(b"Your reply was sent.", self.observer.submit(
            ticket_page, f"{ticket_page}/reply", {"message": "Back on the case"}
        ))

        # Remove only the ticket invitation while the observer remains a member.
        self.owner.api("DELETE", f"{observers}/{self.observer_id}", 204)
        self.assertIn(self.observer_id, [
            member["id"] for member in self.observer.api("GET", members, 200)
        ])
        self.assert_observer_access(ticket, False)
        self.assertEqual(self.owner.api("GET", f"/api{ticket_page}", 200)["observers"], [])

    def test_creator_retains_access_and_can_remove_observers_after_leaving(self):
        organization_page, ticket = self.organization_ticket()
        ticket_page = f"/tickets/{ticket['id']}"
        api_ticket = f"/api{ticket_page}"
        members = f"/api{organization_page}/members"
        observers = f"{api_ticket}/observers"
        invitation = {"customer_id": self.observer_id}
        self.owner.api("PUT", observers, 204, invitation)
        self.observer.api("DELETE", f"{observers}/{self.observer_id}", 403)
        self.assertNotIn("observers", self.observer.api("GET", api_ticket, 200))
        self.assertNotIn(ticket_page + "/observers", self.observer.page(ticket_page).forms)

        self.staff.api("DELETE", f"{members}/{self.owner_id}", 204)
        detail = self.owner.api("GET", api_ticket, 200)
        self.assertEqual(detail["organization"], ticket["organization"])
        self.assertEqual([user["id"] for user in detail["observers"]], [self.observer_id])
        self.owner.api("POST", "/api/tickets", 422, {
            "subject": "New case", "message": "Opening", "organization_id": ticket["organization"]["id"],
        })
        self.owner.api("PUT", observers, 403, invitation)
        page = self.owner.page(ticket_page)
        self.assertNotIn(ticket_page + "/observers", page.forms)
        self.assertIn(b"Observer removed.", self.owner.submit(
            ticket_page, f"{ticket_page}/observers/{self.observer_id}/remove", {}
        ))
        self.assert_observer_access(ticket, False)
        self.staff.api("PUT", observers, 204, invitation)
        self.assert_observer_access(ticket, True)

    def test_staff_scope_applies_to_search_export_and_private_drafts(self):
        organization_page, ticket = self.organization_ticket()
        organization_id = organization_page.rsplit("/", 1)[-1]
        ticket_page = f"/tickets/{ticket['id']}"
        api_ticket = f"/api{ticket_page}"
        staff_id = self.staff.api("GET", "/api/session", 200)["user"]["id"]
        draft = f"{api_ticket}/drafts"
        self.staff.api("PUT", f"{api_ticket}/observers", 204, {"customer_id": self.observer_id})
        self.assertIn(b"Assigned to Support Agent.", self.staff.submit(
            ticket_page, ticket_page + "/assignment", {"assignee_id": staff_id}
        ))
        staff_ticket = self.staff.api("PATCH", api_ticket, 200, {"status": "resolved", "priority": "urgent"})
        self.assertEqual(staff_ticket["assignee"]["id"], staff_id)
        public_ticket = self.owner.api("GET", api_ticket, 200)
        self.assertNotIn("assignee", public_ticket)
        self.assertEqual(public_ticket["priority"], "urgent")

        self.owner.api("PUT", f"{draft}/reply", 200, {"message": "Owner's draft"})
        self.staff.api("PUT", f"{draft}/reply", 200, {"message": "Staff's draft"})
        self.staff.api("PUT", f"{draft}/note", 200, {"message": "Staff's private draft"})
        self.assertEqual(self.observer.api("GET", f"{draft}/reply", 200)["message"], "")
        for method in ("GET", "PUT", "DELETE"):
            self.observer.api(method, f"{draft}/note", 403, {"message": "Blocked"} if method == "PUT" else None)
        self.observer.api("POST", f"{api_ticket}/notes", 403, {"message": "Blocked"})
        self.observer.api("PATCH", api_ticket, 403, {"status": "open"})
        self.assertNotIn(ticket_page + "/assignment", self.observer.page(ticket_page).forms)

        note = self.staff.api("POST", f"{api_ticket}/notes", 201, {"message": "## Internal [Ångström_42]"})
        self.assertIn("<h2>", note["rendered_html"])
        self.assertEqual(self.owner.api("GET", api_ticket, 200), public_ticket)
        self.assertEqual(self.staff.api("GET", api_ticket, 200)["status"], "resolved")
        self.assertEqual(self.staff.api("GET", f"{draft}/note", 200)["message"], "")
        self.assertEqual(self.staff.api("GET", f"{draft}/reply", 200)["message"], "Staff's draft")
        self.stop_server()
        self.start_server()
        owner_page, _ = self.owner.request("GET", ticket_page, 200)
        self.assertIn(b"Draft saved", owner_page)
        self.assertIn(b"Owner&#039;s draft", owner_page)
        self.assertNotIn(b"Staff&#039;s draft", owner_page)

        private_query = urllib.parse.urlencode({"q": "[ångström_42]"})
        public_query = urllib.parse.urlencode({"q": "OPENING MESSAGE", "status": "resolved"})
        self.assertEqual(self.observer.api("GET", f"/api/tickets?{private_query}", 200), [])
        self.assertNotIn(ticket_page, self.observer.page(f"/tickets?{private_query}").links)
        self.assertIn(ticket_page, self.observer.page(f"/tickets?{public_query}").links)
        self.assertEqual([row["id"] for row in self.staff.api(
            "GET", f"/api/tickets?{private_query}", 200
        )], [ticket["id"]])
        self.observer.api("GET", "/api/tickets?priority=urgent", 403)
        self.observer.api("GET", "/api/tickets/export", 403)
        filters = private_query + "&" + urllib.parse.urlencode({
            "status": "resolved", "priority": "urgent", "assignee_id": staff_id,
            "organization_id": organization_id,
        })
        personal_ticket = self.owner.api("POST", "/api/tickets", 201, {
            "subject": 'Unrelated, "quoted" subject', "message": "Opening message",
        })
        export_links = [
            link for link in self.staff.page(f"/tickets?{filters}").links
            if link.startswith("/api/tickets/export?")
        ]
        self.assertEqual(len(export_links), 1)
        body, headers = self.staff.request("GET", export_links[0], 200)
        self.assertEqual(headers.get_content_type(), "text/csv")
        rows = list(csv.DictReader(io.StringIO(body.decode("utf-8"))))
        self.assertEqual(rows, [{
            "ticket_id": ticket["id"], "subject": ticket["subject"], "status": "resolved",
            "priority": "urgent", "customer_email": OWNER_EMAIL, "organization": "Field Team",
            "assignee_email": STAFF_EMAIL, "created_at": ticket["created_at"],
            "updated_at": self.staff.api("GET", api_ticket, 200)["updated_at"],
        }])
        body, _ = self.staff.request("GET", "/api/tickets/export", 200)
        rows = list(csv.DictReader(io.StringIO(body.decode("utf-8"))))
        self.assertEqual([row["ticket_id"] for row in rows], sorted([ticket["id"], personal_ticket["id"]]))
        personal_row = next(row for row in rows if row["ticket_id"] == personal_ticket["id"])
        self.assertEqual(personal_row["subject"], personal_ticket["subject"])
        self.assertEqual(personal_row["organization"], "")
        self.assertEqual(personal_row["assignee_email"], "")
        self.observer.api("POST", f"{api_ticket}/replies", 201, {"message": "Reopening the case"})
        self.assertEqual(self.owner.api("GET", api_ticket, 200)["status"], "open")
        self.assertEqual(self.owner.api("GET", f"{draft}/reply", 200)["message"], "Owner's draft")
        self.assertIsNone(self.staff.api("PATCH", api_ticket, 200, {"assignee_id": None})["assignee"])

    def test_same_filename_downloads_follow_their_timeline_entries_across_restart(self):
        _, ticket = self.organization_ticket()
        ticket_page = f"/tickets/{ticket['id']}"
        api_ticket = f"/api{ticket_page}"
        self.staff.api("PUT", api_ticket + "/observers", 204, {"customer_id": self.observer_id})
        filename = "screenshot.png"
        first = b"\x89PNG\r\n\x1a\nfirst\x00\xff"
        second = b"\x89PNG\r\n\x1a\nsecond\x00\xfe"
        private = b"\x89PNG\r\n\x1a\nprivate\x00\xfd"

        self.assertIn(b"Your reply was sent.", self.owner.submit(
            ticket_page, ticket_page + "/reply", {"message": "First public screenshot"},
            [(filename, first)],
        ))
        self.staff.multipart(api_ticket + "/replies", 201, {"message": "Second public screenshot"},
                             [(filename, second)])
        self.assertIn(b"Internal note added.", self.staff.submit(
            ticket_page, ticket_page + "/reply",
            {"message": "Private screenshot", "type": "note"}, [(filename, private)],
        ))

        expected = {
            "First public screenshot": ("reply", first),
            "Second public screenshot": ("reply", second),
            "Private screenshot": ("note", private),
        }
        staff_timeline = self.staff.api("GET", api_ticket, 200)["timeline"]
        original_ids = {entry["message"]: entry["attachments"][0]["id"] for entry in staff_timeline}
        self.assertEqual(len(set(original_ids.values())), 4)
        private_link = f"/api/attachments/{original_ids['Private screenshot']}/download"

        for phase in ("before restart", "after restart"):
            if phase == "after restart":
                self.stop_server()
                self.start_server()
            for role, client in (("owner", self.owner), ("observer", self.observer), ("staff", self.staff)):
                with self.subTest(phase=phase, role=role):
                    page = client.page(ticket_page)
                    timeline = client.api("GET", api_ticket, 200)["timeline"]
                    visible = [message for message, (kind, _) in expected.items()
                               if kind == "reply" or role == "staff"]
                    self.assertEqual([entry["message"] for entry in timeline], ["Opening message", *visible])
                    self.assertEqual(len(page.entries), len(timeline))
                    for entry, html_entry in zip(timeline[1:], page.entries[1:]):
                        message = entry["message"]
                        kind, contents = expected[message]
                        self.assertEqual(entry["type"], kind)
                        self.assertEqual(entry["attachments"], [{
                            "id": original_ids[message], "filename": filename, "size": len(contents),
                        }])
                        self.assertIn(message, html_entry["text"])
                        self.assertIn(filename, html_entry["text"])
                        self.assertEqual("Internal note" in html_entry["text"], kind == "note")
                        self.assertEqual(html_entry["links"], [
                            f"/api/attachments/{original_ids[message]}/download"
                        ])
                        body, headers = client.request("GET", html_entry["links"][0], 200)
                        self.assertEqual(body, contents)
                        self.assertEqual(headers.get_content_disposition(), "attachment")
                        self.assertEqual(headers.get_filename(), filename)
                    if role != "staff":
                        self.assertNotIn(private_link, page.links)
                        client.api("GET", private_link, 404)

    def test_staff_saved_views_are_private_live_and_editable(self):
        organization_page, ticket = self.organization_ticket()
        ticket_api = f"/api/tickets/{ticket['id']}"
        staff_id = self.staff.api("GET", "/api/session", 200)["user"]["id"]
        filters = {
            "q": "PRIVATE [queue] 100%",
            "priority": "high",
            "status": "open",
            "assignee_id": staff_id,
            "organization_id": organization_page.rsplit("/", 1)[1],
        }
        self.assertIn(b"View saved.", self.staff.submit(
            f"/tickets?{urllib.parse.urlencode(filters)}", "/views", {"name": "Triage", **filters}
        ))
        views = self.staff.api("GET", "/api/views", 200)
        self.assertEqual(len(views), 1)
        view = views[0]
        self.assertEqual(view["name"], "Triage")
        self.assertEqual(view["filters"], filters)
        path = f"/views/{view['id']}"
        api = f"/api{path}"
        self.assertIn(path, self.staff.page("/tickets").links)
        self.assertEqual(self.staff.api("GET", api + "/tickets", 200), [])
        self.staff.api("PATCH", ticket_api, 200, {"priority": "high", "assignee_id": staff_id})
        self.staff.api("POST", ticket_api + "/notes", 201, {"message": "private [QUEUE] 100%"})
        self.assertEqual([row["id"] for row in self.staff.api("GET", api + "/tickets", 200)], [ticket["id"]])
        self.assertIn(ticket_api.removeprefix("/api"), self.staff.page(path).links)

        for invalid in ([], None, {"page_size": "5"}, {"q": None}, {"status": "closed"},
                        {"assignee_id": self.owner_id}, {"organization_id": "missing"}):
            self.staff.api("PATCH", api, 422, {"filters": invalid})
        self.staff.api("POST", "/api/views", 422, {"name": "  ", "filters": {}})
        self.staff.api("POST", "/api/views", 422, {"name": "a" * 101, "filters": {}})
        self.staff.api("POST", "/api/views", 409, {"name": "Triage", "filters": {}})
        self.owner.api("GET", "/api/views", 403)
        self.owner.request("GET", path, 403)
        self.assertNotIn("/views", self.owner.page("/tickets").forms)

        other_email = "second-staff@example.test"
        subprocess.run(
            [PHP, "bin/create-staff", other_email, PASSWORD, "Second Agent"],
            cwd=ROOT, env=self.env, check=True, capture_output=True,
        )
        other = Client(self)
        other.api("POST", "/api/session", 200, {"email": other_email, "password": PASSWORD})
        self.assertEqual(other.api("GET", "/api/views", 200), [])
        other.api("POST", "/api/views", 201, {"name": "Triage", "filters": {}})
        other.api("GET", api, 404)
        other.api("GET", api + "/tickets", 404)
        other.api("PATCH", api, 404, {"name": "Ours"})
        other.api("DELETE", api, 404)
        other.request("GET", path + "/export", 404)

        self.assertEqual(self.staff.api("PATCH", api, 200, {"name": "Priority work"})["filters"], filters)
        self.stop_server()
        self.start_server()
        self.assertEqual(self.staff.api("GET", api, 200)["name"], "Priority work")
        self.assertIn(b"View updated.", self.staff.submit(path + "/edit", path + "/edit", {
            "name": "Resolved work", "status": "resolved",
        }))
        self.assertEqual(self.staff.api("GET", api, 200)["filters"], {"status": "resolved"})
        self.assertEqual(self.staff.api("GET", api + "/tickets", 200), [])
        self.assertEqual(self.staff.api("PATCH", api, 200, {"filters": {}})["filters"], {})
        self.assertEqual(len(self.staff.api("GET", api + "/tickets", 200)), 1)
        self.assertIn(b"View deleted.", self.staff.submit(path + "/edit", path + "/delete", {}))
        self.staff.api("GET", api, 404)
        other_view = other.api("GET", "/api/views", 200)[0]
        other.api("DELETE", f"/api/views/{other_view['id']}", 204)

    def test_pagination_reapplies_scope_and_export_keeps_all_matches(self):
        organization_page, ticket = self.organization_ticket()
        organization_id = organization_page.rsplit("/", 1)[1]
        second = self.owner.api("POST", "/api/tickets", 201, {
            "subject": "Opening message from the field", "message": "Public text",
            "organization_id": organization_id,
        })
        ids = sorted([ticket["id"], second["id"]])
        for ticket_id in ids:
            self.staff.api("PUT", f"/api/tickets/{ticket_id}/observers", 204, {"customer_id": self.observer_id})
        self.observer.api("POST", "/api/tickets", 201, {
            "subject": "Unrelated", "message": "Does not match",
        })

        def ids_from(rows):
            return [row["id"] for row in rows]

        query = "/api/tickets?q=opening%20message&status=open"
        first_page = self.observer.api("GET", query + "&page_size=1", 200)
        self.assertEqual(ids_from(first_page["items"]), ids[:1])
        cursor = urllib.parse.quote(first_page["next_cursor"])
        continuation = query + "&page_size=1&cursor=" + cursor
        browser_page = self.observer.page(query.removeprefix("/api") + "&page_size=1")
        self.assertIn("/tickets/" + ids[0], browser_page.links)
        self.assertNotIn("/tickets/" + ids[1], browser_page.links)
        browser_next = next(link for link in browser_page.links if "&cursor=" in link)
        self.assertIn("/tickets/" + ids[1], self.observer.page(browser_next).links)
        self.assertEqual(self.observer.api("GET", continuation, 200), {
            "items": [self.observer.api("GET", query, 200)[1]], "next_cursor": None,
        })
        for client, invalid in (
            (self.owner, continuation),
            (self.observer, continuation.replace("status=open", "status=resolved")),
            (self.observer, continuation.replace("page_size=1", "page_size=2")),
            (self.observer, continuation + "0"),
            (self.observer, query + "&cursor=" + cursor),
        ):
            client.api("GET", invalid, 422)
        for size in ("0", "101", "1.5", "all", ""):
            self.observer.api("GET", query + "&page_size=" + size, 422)

        self.staff.api("DELETE", f"/api/tickets/{ids[1]}/observers/{self.observer_id}", 204)
        self.assertEqual(self.observer.api("GET", continuation, 200), {"items": [], "next_cursor": None})
        self.assertNotIn("/tickets/" + ids[1], self.observer.page(browser_next).links)

        view = self.staff.api("POST", "/api/views", 201, {
            "name": "Field queue", "filters": {"status": "open", "q": "opening message"},
        })
        view_path = f"/views/{view['id']}"
        api_path = "/api" + view_path
        staff_page = self.staff.api("GET", api_path + "/tickets?page_size=1", 200)
        self.assertEqual(ids_from(staff_page["items"]), ids[:1])
        cursor = urllib.parse.quote(staff_page["next_cursor"])
        staff_next = api_path + "/tickets?page_size=1&cursor=" + cursor
        self.stop_server()
        self.start_server()
        self.assertEqual(ids_from(self.staff.api("GET", staff_next, 200)["items"]), ids[1:])
        page = self.staff.page(view_path + "?page_size=1")
        self.assertIn("/tickets/" + ids[0], page.links)
        self.assertNotIn("/tickets/" + ids[1], page.links)
        next_link = next(link for link in page.links if link.startswith(view_path + "?page_size=1&cursor="))
        self.assertIn("/tickets/" + ids[1], self.staff.page(next_link).links)
        self.assertIn(view_path + "/export", page.links)
        for path in (view_path + "/export", query.replace("/tickets?", "/tickets/export?") + "&page_size=1"):
            body, _ = self.staff.request("GET", path, 200)
            rows = csv.DictReader(io.StringIO(body.decode()))
            self.assertEqual([row["ticket_id"] for row in rows], ids)
        self.staff.api("PATCH", api_path, 200, {"filters": {"status": "resolved"}})
        self.staff.api("GET", staff_next, 422)

    def test_v5_upgrade_and_view_with_unavailable_organization(self):
        _, ticket = self.organization_ticket()
        self.stop_server()
        with sqlite3.connect(Path(self.env["SUPPORT_DATA_DIR"]) / "relay.sqlite3") as db:
            db.executescript("""
                DROP TABLE customer_transfers;
                ALTER TABLE users DROP COLUMN active;
                DROP TABLE saved_views;
                DROP TABLE cursor_signing_key;
                PRAGMA user_version = 5;
            """)
        self.start_server()
        self.assertEqual(self.staff.api("GET", "/api/views", 200), [])
        self.assertEqual(self.owner.api("GET", f"/api/tickets/{ticket['id']}", 200), ticket)

        organization = self.staff.api("POST", "/api/organizations", 201, {"name": "Legacy team"})
        filters = {"organization_id": organization["id"]}
        view = self.staff.api("POST", "/api/views", 201, {"name": "Legacy queue", "filters": filters})
        with sqlite3.connect(Path(self.env["SUPPORT_DATA_DIR"]) / "relay.sqlite3") as db:
            db.execute("DELETE FROM organizations WHERE id = ?", (organization["id"],))
        path = f"/views/{view['id']}"
        api = "/api" + path
        self.assertEqual(self.staff.api("GET", api + "/tickets?page_size=1", 200), {
            "items": [], "next_cursor": None,
        })
        self.assertEqual(self.staff.api("PATCH", api, 200, {"name": "Renamed"})["filters"], filters)
        self.assertIn(b"Unavailable", self.staff.request("GET", path + "/edit", 200)[0])
        self.assertIn(b"View updated.", self.staff.submit(path + "/edit", path + "/edit", {
            "name": "All work", "organization_id": "",
        }))
        self.assertEqual(self.staff.api("GET", api, 200)["filters"], {})
        self.assertEqual(len(self.staff.api("GET", api + "/tickets", 200)), 1)

    def test_api_transfer_moves_responsibilities_and_preserves_history(self):
        organization_page, shared = self.organization_ticket()
        shared_path = f"/api/tickets/{shared['id']}"
        members = f"/api{organization_page}/members"
        replacement_email = "replacement@example.test"
        replacement, replacement_id = self.customer(replacement_email, "Replacement Contact")
        self.staff.api("PUT", members, 204, {"email": replacement_email})
        self.staff.api("PUT", f"{shared_path}/observers", 204, {"customer_id": replacement_id})

        personal = self.owner.api("POST", "/api/tickets", 201, {"subject": "Personal", "message": "Old contact"})
        observer_only = self.observer.api("POST", "/api/tickets", 201, {
            "subject": "Observer only", "message": "Opening", "organization_id": shared["organization"]["id"],
        })
        observer_path = f"/api/tickets/{observer_only['id']}"
        for customer_id in (self.owner_id, replacement_id):
            self.observer.api("PUT", f"{observer_path}/observers", 204, {"customer_id": customer_id})
        self.owner.api("POST", f"{observer_path}/replies", 201, {"message": "Historical observer reply"})
        inherited_org = self.staff.api("POST", "/api/organizations", 201, {"name": "Second team"})
        inherited_members = f"/api/organizations/{inherited_org['id']}/members"
        for email in (OWNER_EMAIL, OBSERVER_EMAIL):
            self.staff.api("PUT", inherited_members, 204, {"email": email})
        inherited = self.observer.api("POST", "/api/tickets", 201, {
            "subject": "Second team case", "message": "Opening", "organization_id": inherited_org["id"],
        })
        inherited_path = f"/api/tickets/{inherited['id']}"
        self.observer.api("PUT", f"{inherited_path}/observers", 204, {"customer_id": self.owner_id})
        replacement.api("GET", inherited_path, 404)

        staff_id = self.staff.api("GET", "/api/session", 200)["user"]["id"]
        private_bytes = b"private\x00\xff"
        note_body, _ = self.staff.multipart(
            shared_path + "/notes", 201, {"message": "Private history"}, [("opening.txt", private_bytes)],
        )
        private_link = f"/api/attachments/{json.loads(note_body)['attachments'][0]['id']}/download"
        public_link = f"/api/attachments/{shared['timeline'][0]['attachments'][0]['id']}/download"
        before = self.staff.api("PATCH", shared_path, 200, {
            "status": "resolved", "priority": "high", "assignee_id": staff_id,
        })
        draft = f"{shared_path}/drafts"
        self.owner.api("PUT", f"{draft}/reply", 200, {"message": "Former draft"})
        replacement.api("PUT", f"{draft}/reply", 200, {"message": "Replacement draft"})
        self.staff.api("PUT", f"{draft}/note", 200, {"message": "Staff draft"})
        queue = self.staff.api("POST", "/api/views", 201, {
            "name": "High priority", "filters": {"priority": "high"},
        })

        self.stop_server()
        with sqlite3.connect(Path(self.env["SUPPORT_DATA_DIR"]) / "relay.sqlite3") as db:
            db.executescript("""
                DROP TABLE customer_transfers;
                ALTER TABLE users DROP COLUMN active;
                PRAGMA user_version = 6;
            """)
        self.start_server()
        self.assertEqual(self.staff.api("GET", shared_path, 200), before)
        self.assertEqual(self.staff.api("GET", f"/api/views/{queue['id']}", 200), queue)
        self.assertTrue(all(row["active"] is True for row in self.staff.api("GET", "/api/customers", 200)))

        transfer_path = f"/api/customers/{self.owner_id}/transfer"
        fields = {"replacement_email": replacement_email.upper(), "keep_former_active": False}
        self.owner.api("POST", transfer_path, 403, fields)
        self.owner.api("GET", "/api/customers", 403)
        Client(self).api("GET", "/api/customers", 401)
        self.assertEqual(self.staff.api("POST", transfer_path, 200, fields), {
            "former_customer_id": self.owner_id, "replacement_customer_id": replacement_id,
            "transferred_ticket_count": 2, "disabled": True,
        })
        self.staff.api("POST", transfer_path, 409, fields)
        self.owner.api("GET", "/api/session", 401)
        self.owner.api("GET", public_link, 401)
        self.owner.api("POST", "/api/session", 401, {"email": OWNER_EMAIL, "password": PASSWORD})
        self.assertIn(b"Sign in", self.owner.request("GET", "/tickets", 200)[0])

        self.stop_server()
        self.start_server()
        self.owner.api("GET", "/api/session", 401)
        directory = {row["id"]: row for row in self.staff.api("GET", "/api/customers", 200)}
        self.assertEqual(directory[self.owner_id], {
            "id": self.owner_id, "email": OWNER_EMAIL, "name": "Ticket Owner", "active": False,
        })
        self.assertIs(directory[replacement_id]["active"], True)
        self.assertNotIn(staff_id, directory)
        self.assertEqual(
            {row["id"] for row in replacement.api("GET", "/api/tickets", 200)},
            {item["id"] for item in (shared, personal, observer_only, inherited)},
        )
        for path in (members, inherited_members):
            self.assertEqual(
                {row["id"] for row in self.staff.api("GET", path, 200)}, {self.observer_id, replacement_id},
            )
        after = self.staff.api("GET", shared_path, 200)
        self.assertEqual(after, {**before, "creator": replacement.api("GET", shared_path, 200)["creator"],
                                 "observers": []})
        self.assertEqual(after["creator"]["id"], replacement_id)
        self.assertEqual(after["timeline"][0]["author"], {
            "id": self.owner_id, "name": "Ticket Owner", "role": "customer",
        })
        for path in (observer_path, inherited_path):
            self.assertEqual([row["id"] for row in self.staff.api("GET", path, 200)["observers"]], [replacement_id])
        self.assertEqual(replacement.api("GET", observer_path, 200)["timeline"][-1]["author"]["id"], self.owner_id)
        replacement.api("GET", private_link, 404)
        self.assertEqual(self.staff.request("GET", private_link, 200)[0], private_bytes)
        self.assertEqual(replacement.request("GET", public_link, 200)[0], b"opening attachment")
        self.assertEqual(replacement.api("GET", f"{draft}/reply", 200)["message"], "Replacement draft")
        self.assertEqual(self.staff.api("GET", f"{draft}/note", 200)["message"], "Staff draft")
        with sqlite3.connect(Path(self.env["SUPPORT_DATA_DIR"]) / "relay.sqlite3") as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM drafts WHERE user_id = ?", (self.owner_id,)).fetchone()[0], 0)
        rows = self.staff.api("GET", f"/api/views/{queue['id']}/tickets", 200)
        self.assertEqual([(row["id"], row["creator"]["email"]) for row in rows], [(shared["id"], replacement_email)])
        body, _ = self.staff.request("GET", "/api/tickets/export?priority=high", 200)
        self.assertEqual(next(csv.DictReader(io.StringIO(body.decode())))["customer_email"], replacement_email)
        replacement.api("POST", f"{shared_path}/replies", 201, {"message": "Continuing this case"})
        self.assertEqual(replacement.api("GET", shared_path, 200)["status"], "open")

        self.assertEqual(self.staff.api("POST", f"/api/customers/{replacement_id}/transfer", 200, {
            "replacement_email": OBSERVER_EMAIL, "keep_former_active": True,
        })["transferred_ticket_count"], 2)
        replacement.api("GET", shared_path, 404)
        self.assertEqual(self.observer.api("GET", shared_path, 200)["timeline"][0]["author"]["id"], self.owner_id)
        self.assertEqual(self.observer.api("GET", observer_path, 200)["observers"], [])

    def test_browser_transfer_confirms_and_keeps_former_observer_active(self):
        organization_page, ticket = self.organization_ticket()
        ticket_page = f"/tickets/{ticket['id']}"
        api_ticket = f"/api{ticket_page}"
        self.owner.api("PUT", f"{api_ticket}/observers", 204, {"customer_id": self.observer_id})
        self.observer.api("POST", f"{api_ticket}/replies", 201, {"message": "Comment from former observer"})
        self.observer.api("PUT", f"{api_ticket}/drafts/reply", 200, {"message": "Draft to discard"})
        replacement_email = "replacement@example.test"
        replacement, replacement_id = self.customer(replacement_email, "Replacement Observer")
        page = f"/customers/{self.observer_id}"
        action = page + "/transfer"
        self.assertIn("/customers", self.staff.page("/tickets").links)
        self.assertIn(page, self.staff.page("/customers").links)
        self.assertNotIn("/customers", self.observer.page("/tickets").links)
        self.observer.request("GET", page, 403)
        html, _ = self.staff.request("GET", page, 200)
        self.assertIn(b"Transfer account", html)
        self.assertNotRegex(html, rb'name="keep_former_active"[^>]*\bchecked\b')
        csrf = self.staff.page(page).forms[action]
        fields = {"csrf": csrf, "replacement_email": replacement_email, "keep_former_active": "1"}
        html, _ = self.staff.request("POST", action, 422, data=urllib.parse.urlencode(fields).encode(),
                                     content_type="application/x-www-form-urlencoded")
        self.assertIn(b"Confirm the account transfer", html)
        self.assert_observer_access(ticket, True)
        html = self.staff.submit(page, action, {**fields, "confirm_transfer": "1"})
        self.assertIn(b"Account transferred. 0 tickets reassigned.", html)
        self.assertIn(b"former account is still active", html)
        self.observer.api("GET", "/api/session", 200)
        self.assert_observer_access(ticket, False)
        self.assertIn(ticket_page, replacement.page("/tickets").links)
        self.assertEqual(self.owner.api("GET", api_ticket, 200)["creator"]["id"], self.owner_id)
        self.assertEqual(replacement.api("GET", api_ticket, 200)["timeline"][-1]["author"]["id"], self.observer_id)

        self.staff.api("PUT", f"/api{organization_page}/members", 204, {"email": OBSERVER_EMAIL})
        self.assert_observer_access(ticket, False)
        self.owner.api("PUT", f"{api_ticket}/observers", 204, {"customer_id": self.observer_id})
        self.assertEqual(self.observer.api("GET", f"{api_ticket}/drafts/reply", 200)["message"], "")
        self.observer.api("POST", "/api/tickets", 201, {"subject": "New case", "message": "Opening"})
        self.staff.api("POST", f"/api{action}", 409, {
            "replacement_email": OWNER_EMAIL, "keep_former_active": False,
        })
        self.assertEqual(
            {row["id"] for row in self.owner.api("GET", api_ticket, 200)["observers"]},
            {self.observer_id, replacement_id},
        )

    def test_invalid_or_failed_transfer_leaves_database_unchanged(self):
        organization_page, ticket = self.organization_ticket()
        api_ticket = f"/api/tickets/{ticket['id']}"
        draft = f"{api_ticket}/drafts/reply"
        self.owner.api("PUT", draft, 200, {"message": "Keep this draft"})
        self.owner.api("PUT", f"{api_ticket}/observers", 204, {"customer_id": self.observer_id})
        members = f"/api{organization_page}/members"
        original_members = self.staff.api("GET", members, 200)
        original_ticket = self.staff.api("GET", api_ticket, 200)
        original_accounts = self.staff.api("GET", "/api/customers", 200)
        transfer = f"/api/customers/{self.owner_id}/transfer"
        for email in (OWNER_EMAIL, STAFF_EMAIL, "missing@example.test"):
            self.staff.api("POST", transfer, 422, {"replacement_email": email, "keep_former_active": False})
        for flag in ("false", 0, None):
            self.staff.api("POST", transfer, 422, {"replacement_email": OBSERVER_EMAIL, "keep_former_active": flag})
        self.staff.api("POST", transfer, 422, {"replacement_email": OBSERVER_EMAIL})

        # Fail at the last write, after the transfer has attempted all changes.
        with sqlite3.connect(Path(self.env["SUPPORT_DATA_DIR"]) / "relay.sqlite3") as db:
            db.executescript("""
                CREATE TRIGGER break_transfer BEFORE INSERT ON customer_transfers
                BEGIN
                    SELECT RAISE(ABORT, 'test transfer failure');
                END;
            """)
        fields = {"replacement_email": OBSERVER_EMAIL, "keep_former_active": False}
        self.staff.api("POST", transfer, 500, fields)
        self.assertEqual(self.staff.api("GET", api_ticket, 200), original_ticket)
        self.assertEqual(self.staff.api("GET", members, 200), original_members)
        self.assertEqual(self.staff.api("GET", "/api/customers", 200), original_accounts)
        self.assertEqual(self.owner.api("GET", draft, 200)["message"], "Keep this draft")
        with sqlite3.connect(Path(self.env["SUPPORT_DATA_DIR"]) / "relay.sqlite3") as db:
            db.execute("DROP TRIGGER break_transfer")
        self.assertEqual(self.staff.api("POST", transfer, 200, fields)["transferred_ticket_count"], 1)
        self.staff.api("POST", f"/api/customers/{self.observer_id}/transfer", 422, {
            "replacement_email": OWNER_EMAIL, "keep_former_active": True,
        })


if __name__ == "__main__":
    unittest.main()

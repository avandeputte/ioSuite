"""The suite's inbox by email (iostart/inbox): taking messages apart, what kind each is, whose it is, who sees it,
filing it as its sender (by itself only when the mail server vouched for them), and the mailbox's settings. The mail
server and the other apps are stood in for."""
import datetime as dt
import json
import time
from email.message import EmailMessage
from pathlib import Path

import pytest

from iosuite_shared import credentials, family, ical as shared_ical, testing, users

from iostart import db, inbox
from iostart.inbox import events, mail

ALEX = "alex@family.example"
GOOD = "mx.example.net; dkim=pass header.d=family.example header.s=x; spf=pass smtp.mailfrom=family.example; dmarc=pass (p=none) header.from=family.example"


def message(sender=ALEX, subject="Hello", text="Hi", html=None, files=(), to="inbox@family.example", auth=GOOD, mid=None, date=None):
    m = EmailMessage()
    m["From"] = f"Someone <{sender}>"
    m["To"] = to
    m["Subject"] = subject
    m["Date"] = date or "Mon, 23 Nov 2026 10:00:00 +0000"
    m["Message-ID"] = mid or f"<{time.time_ns()}@family.example>"
    if auth:
        m["Authentication-Results"] = auth
    m.set_content(text)
    if html:
        m.add_alternative(html, subtype="html")
    for name, mime, data in files:
        main, sub = mime.split("/")
        m.add_attachment(data, maintype=main, subtype=sub, filename=name)
    return m.as_bytes()


PDF = b"%PDF-1.4\n%fake\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
ICS = (b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nMETHOD:REQUEST\r\nBEGIN:VEVENT\r\nUID:dentist-1@example\r\nSUMMARY:Dentist\r\n"
       b"DTSTART:20261201T150000Z\r\nDTEND:20261201T160000Z\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")


@pytest.fixture()
def apps(monkeypatch):
    """The other apps, stood in for: {(app, method, path): reply or callable(params, body, data)}; calls: every
    (app, method, path, params, body, data, cookie) asked."""
    table, calls = {}, []

    def fake(req, app, path, params=None, body=None, method=None, data=None, content_type=None, **kw):
        m = method or ("POST" if body is not None or data is not None else "GET")
        calls.append((app, m, path, dict(params or {}), body, data, content_type, req.cookies.get("iothing_session")))
        r = table.get((app, m, path))
        if r is None:
            raise AssertionError(f"not stood in for: {app} {m} {path}")
        return r(params or {}, body, data) if callable(r) else r
    monkeypatch.setattr(inbox.links, "as_viewer", fake)
    monkeypatch.setattr(inbox.links, "available", lambda app: True)
    return table, calls


def alex_email():
    uid = users.find("alex")["id"]
    users.update(uid, email=ALEX)
    return uid


# ------------------------------------------------------------------ reading a message

def test_what_a_message_is():
    # a receipt whose amount is in its HTML only, the grand total over the subtotal
    m = mail.parse(message(subject="Your receipt from Corner Bakery", text="",
                           html="<p>Subtotal $80.00</p><p>Tax $4.12</p><table><tr><td>Grand Total</td><td>$84.12</td></tr></table><script>x()</script>"))
    assert "Grand Total" in m["text"] and "<" not in m["text"] and "x()" not in m["text"]
    kind, tag, g = inbox.classify(m)
    assert kind == "receipt" and tag is None and g["amount"] == 84.12 and g["day"] == "2026-11-23"
    # a PDF with no money words: a document; an invitation; a plain note
    assert inbox.classify(mail.parse(message(subject="Passport scan", files=[("scan.pdf", "application/pdf", PDF)])))[0] == "document"
    inv = mail.parse(message(subject="Invitation: Dentist", files=[("invite.ics", "text/calendar", ICS)]))
    assert inv["invite"] and inbox.classify(inv)[0] == "invite"
    assert inbox.classify(mail.parse(message(subject="Lunch?", text="Lunch tomorrow?")))[0] == "other"
    # the +word of the address says where it goes, whatever it looks like
    k, tag, _ = inbox.classify(mail.parse(message(subject="Lunch?", to="inbox+docs@family.example", files=[("a.pdf", "application/pdf", PDF)])),
                               "inbox@family.example")
    assert (k, tag) == ("document", "docs")
    assert inbox.classify(mail.parse(message(subject="Receipt", text="Total $5.00", to="inbox+hold@family.example")))[0] == "other"


def test_amounts_and_forwarded_receipts():
    assert inbox.money("1,234.56") == 1234.56 and inbox.money("1.234,56") == 1234.56 and inbox.money("84,12") == 84.12
    assert inbox.amount_of("Subtotal: $10.00\nShipping $2.00\nOrder total: $12.00\nTotal paid $12.00") == 12.0
    assert inbox.amount_of("Sub-total 9.00\nTotal 9.99") == 9.99
    assert inbox.amount_of("nothing to pay") is None
    fwd = ("Here it is\n\n---------- Forwarded message ---------\nFrom: Corner Bakery <orders@cornerbakery.example>\n"
           "Date: Mon, Nov 23, 2026\nSubject: Your receipt\n\nTotal: $84.12\n")
    m = mail.parse(message(subject="Fwd: Your receipt", text=fwd))
    assert m["forwarded"] == {"name": "Corner Bakery", "from": "orders@cornerbakery.example"}
    kind, _, g = inbox.classify(m)
    assert kind == "receipt" and g["merchant"] == "Corner Bakery" and g["title"] == "Your receipt"
    assert inbox.merchant_of({"from": "receipts@shop.acme.example", "name": ""}) == "Acme"


def test_only_the_mailbox_servers_word_on_the_sender_counts():
    assert mail.parse(message())["trusted"]
    assert not mail.parse(message(auth=None))["trusted"]
    assert not mail.parse(message(auth="mx.example.net; dmarc=fail header.from=family.example"))["trusted"]
    assert not mail.parse(message(auth="mx.example.net; dkim=pass header.d=other.example"))["trusted"]
    assert mail.parse(message(auth="mx.example.net; dkim=pass header.d=family.example; dmarc=none"))["trusted"]
    # a sender who writes their own "pass" line below the server's gets nowhere
    m = EmailMessage()
    m["Authentication-Results"] = "mx.example.net; dmarc=fail header.from=family.example"
    m["Authentication-Results"] = GOOD
    m["From"] = ALEX
    m.set_content("x")
    assert not mail.parse(m.as_bytes())["trusted"]


# ------------------------------------------------------------------ whose it is, who sees it

def test_whose_mail_it_is_and_who_sees_it(client):
    uid = alex_email()
    mine = inbox.keep(mail.parse(message(subject="Mine")))
    nobody = inbox.keep(mail.parse(message(sender="stranger@else.example", subject="Who?")))
    assert inbox.keep(mail.parse(message(mid="<same@x>"))) and inbox.keep(mail.parse(message(mid="<same@x>"))) is None  # once
    got = client.get("/api/inbox").json()
    assert {i["subject"] for i in got["items"]} >= {"Mine", "Who?"} and got["unclaimed"] == 1
    assert client.get(f"/api/inbox/{nobody}").json()["person"] is None
    # riley (a member, no suite admin) sees neither alex's nor the stranger's
    testing.add_account(client, {"name": "riley", "password": "secret123", "role": "member", "email": "riley@family.example"})
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"name": "riley", "password": "secret123"})
    assert client.get("/api/inbox").json()["items"] == []
    assert client.get(f"/api/inbox/{mine}").status_code == 404 and client.get(f"/api/inbox/{nobody}").status_code == 404
    assert client.post(f"/api/inbox/{nobody}/give", json={"person": "riley"}).status_code == 403
    assert client.get("/api/inbox/mailbox").status_code == 403
    # another address of riley's makes mail from it riley's
    assert client.put("/api/inbox/me", json={"addresses": "Riley@Work.example, " + ALEX}).status_code == 400  # alex's
    assert client.put("/api/inbox/me", json={"addresses": "Riley@Work.example"}).json()["addresses"] == ["riley@work.example"]
    hers = inbox.keep(mail.parse(message(sender="riley@work.example", subject="From work")))
    assert [i["id"] for i in client.get("/api/inbox").json()["items"]] == [hers]
    # the suite admin gives the stranger's to riley
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"name": "alex", "password": "secret123"})
    assert client.post(f"/api/inbox/{nobody}/give", json={"person": "riley"}).json()["person"] != uid
    assert client.get(f"/api/inbox/{nobody}").status_code == 404
    assert inbox.person_data(uid, False) == 2 and inbox.person_data(uid, True) == 2
    assert client.get(f"/api/inbox/{mine}").status_code == 404


def test_the_addresses_on_a_persons_own_card_in_iocontact_are_theirs(client, apps):
    table, calls = apps
    uid = alex_email()
    inbox._cards.clear()
    table[("iocontact", "GET", "/api/contacts/7")] = {"id": 7, "fn": "Alex Example", "emails": [{"value": "Alex@Other.example"}, {"value": ALEX}]}
    early = inbox.keep(mail.parse(message(sender="alex@other.example", subject="Before the card")))
    assert client.get(f"/api/inbox/{early}").json()["person"] is None, "no card of their own yet"
    users.set_value(uid, "iocontact", "me_contact_id", 7)
    later = inbox.keep(mail.parse(message(sender="alex@other.example", subject="From my other address")))
    assert client.get(f"/api/inbox/{later}").json()["person"] == uid
    assert calls[-1][:3] == ("iocontact", "GET", "/api/contacts/7") and calls[-1][-1], "read as the person, with a sign-in of theirs"
    n = len(calls)
    assert inbox.claim() == 1 and client.get(f"/api/inbox/{early}").json()["person"] == uid, "what waited as nobody's is theirs too"
    assert len(calls) == n, "the card is not read again for every message"
    assert client.get("/api/inbox/me").json()["card"] == ["alex@other.example", ALEX.lower()]
    assert inbox.keep(mail.parse(message(sender="stranger@else.example", subject="Still nobody's"))) and client.get("/api/inbox").json()["unclaimed"] == 1
    users.set_value(uid, "iocontact", "me_contact_id", None)
    inbox._cards.clear()


def test_files_are_served_safely(client):
    alex_email()
    iid = inbox.keep(mail.parse(message(subject="Scan", files=[("scan.pdf", "application/pdf", PDF), ("x.png", "image/png", b"\x89PNG\r\n\x1a\nxx")])))
    it = client.get(f"/api/inbox/{iid}").json()
    assert [f["name"] for f in it["files"]] == ["scan.pdf", "x.png"]
    r = client.get(it["files"][1]["url"])
    assert r.status_code == 200 and "sandbox" in r.headers["content-security-policy"]
    assert client.get(it["files"][0]["url"] + "?download=true").headers["content-type"] == "application/octet-stream"


# ------------------------------------------------------------------ filing

def test_a_vouched_receipt_lands_on_its_transaction_by_itself(client, apps):
    table, calls = apps
    alex_email()
    table[("iomoney", "GET", "/api/transactions")] = {"items": [{"id": 7, "day": "2026-11-22", "amount": -84.12, "merchant": "CORNER BAKERY #12"},
                                                                {"id": 8, "day": "2026-11-21", "amount": -84.12, "merchant": "Gas station"}]}
    table[("iomoney", "POST", "/api/transactions/7/receipts")] = {"id": 1}
    table[("iomoney", "GET", "/api/transactions/7")] = {"id": 7, "day": "2026-11-22", "amount": -84.12, "merchant": "Corner Bakery"}
    iid = inbox.keep(mail.parse(message(subject="Your receipt from Corner Bakery", text="Total: $84.12",
                                        files=[("receipt.pdf", "application/pdf", PDF)])))
    inbox.by_itself(iid)
    r = db.one("SELECT * FROM prt_inbox WHERE id = %s", (iid,))
    assert r["status"] == "filed", r["note"]
    filed = json.loads(r["filed"])
    assert filed["app"] == "iomoney" and filed["id"] == 7 and filed["auto"] is True
    ask = calls[0]
    assert ask[3]["amount"] == "84.12" and ask[3]["flow"] == "out" and ask[3]["start"] == "2026-11-16" and ask[3]["end"] == "2026-11-27"
    post = next(c for c in calls if c[1] == "POST")
    assert post[5] == PDF and post[6] == "application/pdf" and post[7]  # the file, as alex
    # the sign-in made for it is gone again
    assert email_sessions() == 0


def email_sessions():
    from iosuite_shared import db as shared
    return shared.one("SELECT count(*) AS n FROM ios_sessions WHERE via = 'email'")["n"]


def test_what_is_not_vouched_or_not_clear_waits(client, apps):
    table, calls = apps
    alex_email()
    a = inbox.keep(mail.parse(message(subject="Receipt", text="Total $5.00", auth=None)))
    inbox.by_itself(a)
    r = db.one("SELECT * FROM prt_inbox WHERE id = %s", (a,))
    assert r["status"] == "waiting" and "vouch" in r["note"] and calls == []
    # two transactions of the amount, neither named like the shop: pick one by hand
    table[("iomoney", "GET", "/api/transactions")] = {"items": [{"id": 7, "merchant": "A"}, {"id": 8, "merchant": "B"}]}
    b = inbox.keep(mail.parse(message(subject="Receipt", text="Total $5.00")))
    inbox.by_itself(b)
    r = db.one("SELECT * FROM prt_inbox WHERE id = %s", (b,))
    assert r["status"] == "waiting" and "pick" in r["note"] and r["retry_at"] is None
    table[("iomoney", "POST", "/api/transactions/8/receipts")] = {"id": 3}
    table[("iomoney", "GET", "/api/transactions/8")] = {"id": 8, "merchant": "B"}
    got = client.post(f"/api/inbox/{b}/file", json={"to": "money", "transaction": 8}).json()
    assert got["status"] == "filed" and got["filed"]["auto"] is False
    post = [c for c in calls if c[1] == "POST"][-1]
    assert post[5][:5] == b"%PDF-" and post[3]["name"].endswith(".pdf")  # no file came with it: the mail itself as a PDF
    # someone who turned "file by itself" off gets everything to tap
    client.put("/api/inbox/me", json={"auto": False})
    c = inbox.keep(mail.parse(message(subject="Receipt", text="Total $5.00")))
    n = len(calls)
    inbox.by_itself(c)
    assert len(calls) == n and db.one("SELECT status FROM prt_inbox WHERE id = %s", (c,))["status"] == "waiting"


def test_a_receipt_before_its_transaction_is_tried_again(client, apps):
    table, calls = apps
    alex_email()
    table[("iomoney", "GET", "/api/transactions")] = {"items": []}
    iid = inbox.keep(mail.parse(message(subject="Order confirmation", text="Order total: $19.99")))
    inbox.by_itself(iid)
    r = db.one("SELECT * FROM prt_inbox WHERE id = %s", (iid,))
    assert r["status"] == "waiting" and r["retry_at"] and "bank" in r["note"]
    table[("iomoney", "GET", "/api/transactions")] = {"items": [{"id": 4, "merchant": "Shop"}]}
    table[("iomoney", "POST", "/api/transactions/4/receipts")] = {"id": 1}
    table[("iomoney", "GET", "/api/transactions/4")] = {"id": 4}
    assert inbox.retry_due() == 0  # not yet due
    db.ex("UPDATE prt_inbox SET retry_at = 1 WHERE id = %s", (iid,))
    inbox.tick()
    assert db.one("SELECT status FROM prt_inbox WHERE id = %s", (iid,))["status"] == "filed"


def test_papers_go_to_iodocs_privately_and_invitations_to_the_calendar(client, apps):
    table, calls = apps
    uid = alex_email()
    table[("iodocs", "POST", "/api/documents")] = {"id": 12, "title": "Passport scan"}
    table[("iodocs", "POST", "/api/documents/12/files")] = {"file": {"id": 1}}
    d = inbox.keep(mail.parse(message(subject="Fwd: Passport scan", files=[("passport.pdf", "application/pdf", PDF)])))
    inbox.by_itself(d)
    made = next(c for c in calls if c[2] == "/api/documents")
    assert made[4]["visibility"] == "private" and made[4]["title"] == "Passport scan"
    up = next(c for c in calls if c[2] == "/api/documents/12/files")
    assert up[3] == {"ext": "pdf"} and up[5] == PDF and "name" not in up[3]  # ioDocs names the file itself
    assert json.loads(db.one("SELECT filed FROM prt_inbox WHERE id = %s", (d,))["filed"])["href"]
    table[("iocalendar", "GET", "/api/calendars")] = {"items": [{"id": 1, "name": "Family", "writable": True, "mine": False},
                                                                 {"id": 2, "name": "Alex", "writable": True, "mine": True},
                                                                 {"id": 3, "name": "Holidays", "writable": False, "mine": False}]}
    table[("iocalendar", "POST", "/api/calendars/2/import")] = {"created": 1, "updated": 0, "errors": []}
    table[("iocalendar", "POST", "/api/calendars/1/import")] = {"created": 0, "updated": 1, "errors": []}
    e = inbox.keep(mail.parse(message(subject="Invitation: Dentist", files=[("invite.ics", "text/calendar", ICS)])))
    inbox.by_itself(e)
    imp = next(c for c in calls if c[2] == "/api/calendars/2/import")
    assert b"Dentist" in imp[5] and imp[6] == "text/calendar"
    assert "Dentist in Alex" in json.loads(db.one("SELECT filed FROM prt_inbox WHERE id = %s", (e,))["filed"])["label"]
    # a calendar of one's choice, for the next ones
    inbox.set_own(uid, {"calendar": 1})
    f = inbox.keep(mail.parse(message(subject="Updated invitation: Dentist", files=[("invite.ics", "text/calendar", ICS)])))
    inbox.by_itself(f)
    assert any(c[2] == "/api/calendars/1/import" for c in calls)
    assert client.get("/api/inbox/calendars").json()["items"] == [{"id": 1, "name": "Family", "mine": False, "color": None, "chosen": True},
                                                                  {"id": 2, "name": "Alex", "mine": True, "color": None, "chosen": False}]
    inbox.set_own(uid, {"calendar": None})   # none picked: their own first one
    assert [c["chosen"] for c in client.get("/api/inbox/calendars").json()["items"]] == [False, True]


def test_let_go_bring_back_and_remove(client):
    alex_email()
    iid = inbox.keep(mail.parse(message(subject="Lunch?")))
    assert client.post(f"/api/inbox/{iid}/let-go").json()["status"] == "gone"
    assert client.get("/api/inbox").json()["waiting"] == 0
    assert [i["id"] for i in client.get("/api/inbox?show=done").json()["items"]] == [iid]
    assert client.post(f"/api/inbox/{iid}/back").json()["status"] == "waiting"
    assert client.post(f"/api/inbox/{iid}/file", json={"to": "nowhere"}).status_code == 400
    assert client.delete(f"/api/inbox/{iid}").status_code == 200 and client.get(f"/api/inbox/{iid}").status_code == 404
    db.ex("UPDATE prt_inbox SET status = 'gone', done_at = 1")
    inbox.purge()


# ------------------------------------------------------------------ the mailbox

def test_the_mailbox_settings_and_reading_it(client, apps, monkeypatch):
    alex_email()
    assert client.get("/api/inbox").json()["mailbox"]["ready"] is False
    assert client.put("/api/inbox/mailbox", json={"host": "imap.example.net/x"}).status_code == 400
    got = client.put("/api/inbox/mailbox", json={"host": "imap.example.net", "user": "inbox@family.example", "password": "pw-1"}).json()
    assert got["ready"] and got["passwordSet"] and "pw-1" not in json.dumps(got) and got["port"] == 993
    assert credentials.get("iostart", "mail_password") == "pw-1"
    assert any(k["name"] == "mail_password" for k in credentials.listing("iostart"))  # Settings › Suite › Keys lists it
    seen, raws = [], [("1", message(subject="Lunch?")), ("2", None), ("3", message(subject="Lunch?", mid="<l@x>"))]

    class Box:
        def __init__(self, host, port, user, password, folder):
            assert (host, port, user, password, folder) == ("imap.example.net", 993, "inbox@family.example", "pw-1", "INBOX")

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def unread(self, limit):
            yield from raws

        def seen(self, uid):
            seen.append(uid)
    monkeypatch.setattr(mail, "Mailbox", Box)
    assert client.post("/api/inbox/mailbox/check").json() == {"read": 3, "kept": 2}
    assert seen == ["1", "2", "3"]
    items = client.get("/api/inbox").json()["items"]
    assert len(items) == 3 and any("too large" in i["subject"] for i in items)
    assert client.get("/api/inbox/mailbox").json()["state"]["error"] is None

    class Broken(Box):
        def __enter__(self):
            raise mail.MailError("The mail server did not take this user name and password")
    monkeypatch.setattr(mail, "Mailbox", Broken)
    r = client.post("/api/inbox/mailbox/check")
    assert r.status_code == 400 and "user name" in r.json()["detail"]
    assert "user name" in client.get("/api/inbox/mailbox").json()["state"]["error"]
    # the password can be taken away; then the job leaves the mailbox alone
    client.put("/api/inbox/mailbox", json={"password": None})
    assert not inbox.ready() and client.post("/api/inbox/mailbox/check").status_code == 400


# ------------------------------------------------------------------ events read off a message with no invitation

FLIGHTS = (Path(__file__).parent / "mail" / "flights.txt").read_text()   # an airline's confirmation, forwarded twice
DEC17 = dt.datetime(2026, 12, 17, 12).timestamp()


def test_a_flight_confirmation_is_one_event_per_flight_in_each_airports_own_time():
    found = events.read(FLIGHTS, "eTicket Itinerary and Receipt", DEC17)
    utc = dt.timezone.utc
    assert [(e["title"], e["start"].astimezone(utc).strftime("%m-%d %H:%M"), e["end"].astimezone(utc).strftime("%m-%d %H:%M")) for e in found] == [
        ("UA583 PIT → SFO", "02-08 13:00", "02-08 18:56"),    # 8:00 in Pittsburgh, 10:56 in San Francisco
        ("UA871 SFO → TPE", "02-08 21:35", "02-09 11:50"),    # lands the next day in Taipei
        ("UA852 TPE → SFO", "03-22 14:20", "03-23 02:00"),    # lands "before" it leaves by the clock: 22:20 Taipei, 19:00 San Francisco
        ("UA1341 SFO → PIT", "03-23 04:27", "03-23 09:15")]   # after the clocks changed in March
    assert found[0]["notes"].splitlines()[2:] == ["Traveller: Maryemma Smith", "Seat 30C", "Confirmation K4T9QX"]
    assert "Seat 37D" in found[2]["notes"] and found[0]["location"] == "Pittsburgh International Airport (PIT)"
    # the same flight read again is the same event (its UID), so ioCalendar changes it and adds no second one
    assert [e["uid"] for e in events.read(FLIGHTS.replace("08:00 AM", "08:25 AM"), "", DEC17)] == [e["uid"] for e in found]
    # the calendar file: each end in its own zone, tagged with the family member the ticket names
    tags = events.family_of(found[0]["travellers"], [{"displayName": "Emma Smith"}, {"displayName": "Alex Smith"}, {"displayName": "Mary Jones"}])
    assert tags == {"Maryemma Smith": "Emma Smith"}
    cal = shared_ical.parse(events.ics(found, tags))
    evs = [c for c in cal.walk("VEVENT")]
    assert len(evs) == 4 and str(evs[2]["SUMMARY"]) == "UA852 TPE → SFO"
    assert evs[2]["DTSTART"].dt.astimezone(utc) == found[2]["start"] and evs[2]["DTEND"].dt.astimezone(utc) == found[2]["end"]
    assert shared_ical.tz_name(evs[2]["DTSTART"].dt) == "Asia/Taipei" and shared_ical.tz_name(evs[2]["DTEND"].dt) == "America/Los_Angeles"
    assert [str(c) for c in evs[0]["CATEGORIES"].cats] == ["Emma Smith"] and "Seat 30C" in str(evs[0]["DESCRIPTION"])
    # two of the family with a first name in the ticket's: nobody is tagged
    assert events.family_of(["Maryemma Smith"], [{"displayName": "Emma Smith"}, {"displayName": "Mary Smith"}]) == {}


def test_other_ways_flights_are_written_and_what_is_no_flight():
    def read(text, subject="Subject"):
        return [(e["title"], f"{e['start']:%m-%d %H:%M}", f"{e['end']:%m-%d %H:%M}") for e in events.read(text, subject, DEC17)]
    # the number after the details; a landing with no day of its own; no year; 24 hours and "07h15"
    assert read("Depart 8 Feb 2027 08:00 PIT Pittsburgh\nArrive 10:56 SFO San Francisco\nBA 285\n\nDepart 9 Feb 14:00 SFO\nArrive 15:30 LAX\nBA 1234") == [
        ("BA285 PIT → SFO", "02-08 08:00", "02-08 10:56"), ("BA1234 SFO → LAX", "02-09 14:00", "02-09 15:30")]
    assert read("DL 1234\nJFK 6:05pm - LHR 6:20am (+1)\nFri, Jan 15") == [("DL1234 JFK → LHR", "01-15 18:05", "01-16 06:20")]
    assert read("Vol AF 1280 Paris (CDG) 15 janvier 2027 07h15 - Londres (LHR) 07h40") == [("AF1280 CDG → LHR", "01-15 07:15", "01-15 07:40")]
    # a stay: whole days, the check-out day included
    stay = events.read("Hotel Example\nCheck-in: Tue, Feb 9, 2027 (from 3:00 PM)\nCheck-out: Fri, Feb 12, 2027 (until 11:00 AM)\nBooking reference: 12345ABC", "Your booking", DEC17)
    assert [(e["allDay"], e["start"], e["end"]) for e in stay] == [(True, dt.date(2027, 2, 9), dt.date(2027, 2, 13))] and "12345ABC" in stay[0]["notes"]
    assert "DTSTART;VALUE=DATE:20270209" in events.ics(stay) and events.summary(stay)[0]["end"] == "2027-02-12"
    # one day with a time: an hour then, or until the second time; in the calendar's own zone (no zone said)
    assert read("Your appointment with Dr. Lee is confirmed for Tuesday, January 12, 2027 at 2:30 PM.\nPlease arrive early.", "Dentist") == [
        ("Dentist", "01-12 14:30", "01-12 15:30")]
    assert read("Your table\nSaturday 16 January 2027, 19:30 - 21:30\n2 guests") == [("Subject", "01-16 19:30", "01-16 21:30")]
    one = events.read("See you on Jan 12, 2027 at 2:30 PM", "Dentist", DEC17)
    assert "DTSTART:20270112T143000" in events.ics(one)
    # several days and times that are no flights, an order with a ZIP code, the date in a forwarded message's heading: nothing
    assert read("Lunch on Dec 20 at 12:00 or Dec 21 at 1:00 PM?") == []
    assert read("Thanks for your order #12345. Total 84.12 USD. Ships to 12 Main St, PA 15222.") == []
    assert read("---------- Forwarded message ---------\nDate: Wed, Dec 23, 2026 at 9:30 AM\nSubject: Hello\n\nHow are you?") == []


def test_a_forwarded_flight_confirmation_lands_in_the_calendar(client, apps):
    table, calls = apps
    alex_email()
    users.create("emma", "pw-emma-12345", display_name="Emma Smith")
    family.forget()
    table[("iocalendar", "GET", "/api/calendars")] = {"items": [{"id": 1, "name": "Family", "writable": True, "mine": False},
                                                                 {"id": 2, "name": "Alex", "writable": True, "mine": True}]}
    for cid in (1, 2):
        table[("iocalendar", "POST", f"/api/calendars/{cid}/import")] = lambda params, body, data: {"created": data.count(b"BEGIN:VEVENT"), "updated": 0, "errors": []}
    # sent to +calendar: to the calendar by itself, although it reads like a receipt too
    m = mail.parse(message(subject="Fwd: Fwd: eTicket Itinerary and Receipt for Confirmation K4T9QX", text=FLIGHTS, to="inbox+calendar@family.example"))
    assert inbox.classify(m, "inbox@family.example")[0] == "invite"
    iid = inbox.keep(m, "inbox@family.example")
    inbox.by_itself(iid)
    imp = next(c for c in calls if c[2] == "/api/calendars/2/import")
    assert imp[5].count(b"BEGIN:VEVENT") == 4 and b"DTSTART;TZID=Asia/Taipei:20270322T222000" in imp[5] and b"CATEGORIES" not in imp[5]  # their own calendar: no tag
    r = db.one("SELECT status, filed FROM prt_inbox WHERE id = %s", (iid,))
    assert r["status"] == "filed" and json.loads(r["filed"])["label"] == "UA583 PIT → SFO and 3 more in Alex"
    # untagged, the same mail is a receipt (its total), and the page still offers the calendar: it lists what it read
    rid = inbox.keep(mail.parse(message(subject="Fwd: eTicket Itinerary and Receipt", text=FLIGHTS)))
    got = client.get(f"/api/inbox/{rid}").json()
    assert got["kind"] == "receipt" and [e["title"] for e in got["events"]][0] == "UA583 PIT → SFO" and got["events"][2] == {
        "title": "UA852 TPE → SFO", "allDay": False, "start": "2027-03-22T22:20", "end": "2027-03-22T19:00"}
    assert got["ai"] is False   # read by rule: the model is not asked
    # filed by hand on the Family calendar: tagged with the family member the ticket names
    assert client.post(f"/api/inbox/{rid}/file", json={"to": "calendar", "calendar": 1}).json()["filed"]["label"] == "UA583 PIT → SFO and 3 more in Family"
    fam = next(c for c in calls if c[2] == "/api/calendars/1/import")
    assert fam[5].count(b"CATEGORIES:Emma Smith") == 4
    # flights with no total are plain enough untagged; a note with nothing to read says so
    plain = FLIGHTS.split("> Purchase Summary")[0].replace("Receipt", "Trip").replace("receipt", "trip")
    assert inbox.classify(mail.parse(message(subject="Your trip", text=plain)))[0] == "invite"
    nid = inbox.keep(mail.parse(message(subject="Hello", text="How are you?", to="inbox+calendar@family.example")), "inbox@family.example")
    inbox.by_itself(nid)
    assert "no event ioSuite could read" in db.one("SELECT note FROM prt_inbox WHERE id = %s", (nid,))["note"]


SCHOOL = """Dear parents,

The winter concert is on Thursday, January 14, 2027 at 6:30 PM in the school gym; doors open at 6:00 PM.
Parent-teacher conferences follow on Tuesday, January 19, 2027, from 3:00 PM to 7:00 PM in the classrooms.
There is no school on Monday, January 18, 2027.

Sent on December 17, 2026 by the school office.
"""


def test_what_the_rules_cannot_read_is_read_by_the_servers_own_model(client, apps, monkeypatch):
    table, calls = apps
    alex_email()
    assert events.read(SCHOOL, "School news", DEC17) == []   # several days and times, no flights: not guessed at by rule
    answer = {"events": [
        {"title": "Winter concert", "date": "2027-01-14", "time": "18:30", "endDate": "", "endTime": "", "place": "school gym"},
        {"title": "Parent-teacher conferences", "date": "2027-01-19", "time": "15:00", "endDate": "", "endTime": "19:00", "place": "Room 12"},
        {"title": "No school", "date": "2027-01-18", "time": "", "endDate": "", "endTime": "", "place": ""},
        {"title": "Spring fair", "date": "2027-04-03", "time": "10:00", "endDate": "", "endTime": "", "place": ""},      # a day the message does not name
        {"title": "Winter concert rehearsal", "date": "2027-01-14", "time": "17:15", "endDate": "", "endTime": "", "place": ""},  # nor this time
        {"title": "Newsletter", "date": "2026-12-17", "time": "", "endDate": "", "endTime": "", "place": ""}, "junk"]}
    found = events.from_model(answer, SCHOOL, "School news", DEC17)
    assert [(e["title"], e["allDay"], f"{e['start']:%m-%d %H:%M}", f"{e['end']:%m-%d %H:%M}", e["location"]) for e in found] == [
        ("Winter concert", False, "01-14 18:30", "01-14 19:30", "school gym"),
        ("No school", True, "01-18 00:00", "01-19 00:00", None),
        ("Parent-teacher conferences", False, "01-19 15:00", "01-19 19:00", None)]   # "Room 12" is not the message's; the day it was sent is no event
    assert events.from_model({"events": [{"title": "Fête de l'école", "date": "2027-01-14", "time": "18:30"}]}, SCHOOL, "School news", DEC17)[0]["title"] == "School news"
    assert events.from_model(None, SCHOOL) == [] and events.for_model("> Hi", "School news", DEC17) == (
        'An email with the subject "School news", sent on Thursday, December 17, 2026:', "Hi")
    # in the Inbox: without the model nothing is offered; with it, a tap reads the message once and files what it read
    asked = []
    monkeypatch.setattr(inbox.MODEL, "ask", lambda system, head, text, schema, anchor="": asked.append(head) or answer)
    iid = inbox.keep(mail.parse(message(subject="Fwd: School news", text=SCHOOL, date="Thu, 17 Dec 2026 10:00:00 +0000")))
    monkeypatch.setattr(inbox.MODEL, "state", lambda: "off")
    assert client.get(f"/api/inbox/{iid}").json()["ai"] is False and client.get(f"/api/inbox/{iid}/events").json() == {"items": [], "ai": False}
    monkeypatch.setattr(inbox.MODEL, "state", lambda: "ready")
    got = client.get(f"/api/inbox/{iid}").json()
    assert got["ai"] is True and got["events"] == [] and not asked   # looking at the message asks nothing
    read = client.get(f"/api/inbox/{iid}/events").json()
    assert read["ai"] and read["items"][0] == {"title": "Winter concert", "allDay": False, "start": "2027-01-14T18:30", "end": "2027-01-14T19:30"}
    assert read["items"][1] == {"title": "No school", "allDay": True, "start": "2027-01-18", "end": "2027-01-18"}
    table[("iocalendar", "GET", "/api/calendars")] = {"items": [{"id": 2, "name": "Alex", "writable": True, "mine": True}]}
    table[("iocalendar", "POST", "/api/calendars/2/import")] = lambda params, body, data: {"created": data.count(b"BEGIN:VEVENT"), "updated": 0, "errors": []}
    done = client.post(f"/api/inbox/{iid}/file", json={"to": "calendar", "calendar": 2}).json()
    assert done["filed"]["label"] == "Winter concert and 2 more in Alex" and len(asked) == 1   # asked once: the reading was kept
    imp = next(c for c in calls if c[2] == "/api/calendars/2/import")
    assert b"DTSTART:20270114T183000" in imp[5] and b"DTSTART;VALUE=DATE:20270118" in imp[5] and b"LOCATION:school gym" in imp[5]
    # sent to +calendar: read and filed by itself; a model that takes too long leaves it waiting, with why
    jid = inbox.keep(mail.parse(message(subject="School news again", text=SCHOOL, date="Thu, 17 Dec 2026 10:00:00 +0000", to="inbox+calendar@family.example")), "inbox@family.example")
    inbox.by_itself(jid)
    assert db.one("SELECT status FROM prt_inbox WHERE id = %s", (jid,))["status"] == "filed" and len(asked) == 2

    def slow(*a, **kw):
        raise inbox.Invalid("Reading that with AI took too long on this server")
    monkeypatch.setattr(inbox.MODEL, "ask", slow)
    kid = inbox.keep(mail.parse(message(subject="More school news", text=SCHOOL, date="Thu, 17 Dec 2026 10:00:00 +0000", to="inbox+calendar@family.example")), "inbox@family.example")
    inbox.by_itself(kid)
    r = db.one("SELECT status, note FROM prt_inbox WHERE id = %s", (kid,))
    assert r["status"] == "waiting" and "took too long" in r["note"]

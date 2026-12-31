from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest

pytestmark = pytest.mark.review


def test_owner_and_pairing(client, paired, account, capture):
    _, alice, _ = account()
    _, bob, _ = account()
    path, paired_headers = paired(alice)
    assert client.get("/api/devices", headers=bob).json() == []
    assert client.get("/api/devices", headers=alice).json()[0]["is_on"]
    for wrong in (bob, paired_headers | bob, alice):
        assert (
            client.post(path + "/events", headers=wrong, json={"events": [capture()]}).status_code
            == 404
        )
        assert (
            client.post(
                path + "/switch", headers=wrong, json={"report_id": str(uuid4()), "is_on": False}
            ).status_code
            == 404
        )
    assert (
        client.post(
            "/api/devices", headers=bob, json={"name": "x", "user_id": str(uuid4())}
        ).status_code
        == 422
    )
    assert not client.get("/api/events", headers=alice).json()


def test_switch_history_and_replay(client, account, capture):
    _, h, _ = account()
    d = client.post("/api/devices", headers=h, json={"name": "Lab"}).json()
    path = "/api/devices/" + d["id"]
    h["X-Device-Secret"] = d["secret"]
    assert not d["is_on"]

    def send(item):
        return client.post(path + "/events", headers=h, json={"events": [item]})

    def report(state):
        return client.post(path + "/switch", headers=h, json=state).json()

    on = {"is_on": True, "report_id": str(uuid4())}
    report(on)
    eligible = capture(days=0)
    report({"is_on": False, "report_id": str(uuid4())})
    forbidden = capture("off", days=0)
    assert not report(on)["is_on"]
    assert send(eligible).status_code == 409
    report(dict(on, report_id=str(uuid4())))
    assert send(forbidden).status_code == 409
    assert send(eligible).json()["inserted"] == 1
    assert send(eligible).json()["duplicates"] == 1
    assert len(client.get("/api/events", headers=h).json()) == 1


def test_scope_late_and_conflict(client, paired, capture):
    path, h = paired()
    other, h2 = paired(h)
    item = capture()
    for endpoint, auth in [(path, h), (other, h2)]:
        assert client.post(
            endpoint + "/events", headers=auth, json={"events": [item, item]}
        ).json() == {"inserted": 1, "duplicates": 1}
    late = capture("late", days=20, seq=99)
    changed = dict(item, text="different")
    assert (
        client.post(path + "/events", headers=h, json={"events": [late, changed]}).status_code
        == 409
    )
    assert len(client.get("/api/events", headers=h).json()) == 2
    assert client.post(path + "/events", headers=h, json={"events": [late]}).status_code == 200
    assert [e["event_id"] for e in client.get("/api/events", headers=h).json()] == [
        "late",
        "sample",
        "sample",
    ]


def test_simultaneous_batches(client, paired, capture, monkeypatch):
    from app.services import access

    path, h = paired()
    batch = [capture(str(i)) for i in range(5)]
    ready = Barrier(2, timeout=8)
    original = access.lock_owner

    def synchronized(db, uid):
        ready.wait()
        original(db, uid)

    with monkeypatch.context() as m:
        m.setattr(access, "lock_owner", synchronized)
        with ThreadPoolExecutor(max_workers=2) as pool:

            def send(_):
                return client.post(path + "/events", headers=h, json={"events": batch}).json()[
                    "inserted"
                ]

            assert sorted(pool.map(send, [1, 2])) == [0, 5]
    assert len(client.get("/api/events", headers=h).json()) == 5


def test_size_dates_and_private_fields(client, paired, capture, caplog):
    path, h = paired()

    def send(item):
        return client.post(path + "/events", headers=h, json={"events": [item]})

    assert send(capture(text="🙂" * 1024)).status_code == 200
    assert send(capture("2", "🙂" * 1024 + "a")).status_code == 413
    for field in ("text", "captured_at", "event_id", "sequence"):
        item = capture()
        del item[field]
        assert send(item).status_code == 422
    for value in ("invalid", "2026-02-30T00:00:00Z", "2026-01-01T00:00:00"):
        r = send(dict(capture(text="secret-transcript"), captured_at=value))
        assert r.status_code == 422
        assert "secret-transcript" not in r.text + caplog.text
    assert send(capture("3", "null\0character")).status_code == 422
    assert len(client.get("/api/events", headers=h).json()) == 1


def test_replay_cannot_restore_erased_source(client, paired, capture):
    path, h = paired()
    original = {"events": [capture("removed", "I decided to withdraw.")]}
    client.post(path + "/events", headers=h, json=original).raise_for_status()
    pk = client.get("/api/events", headers=h).json()[0]["id"]
    client.delete("/api/events/" + pk, headers=h).raise_for_status()
    replay = client.post(path + "/events", headers=h, json=original)
    assert replay.status_code == 409
    assert client.get("/api/events", headers=h).json() == []
    assert not client.post(
        "/api/recall", headers=h, json={"question": "What did I decide?"}
    ).json()["citations"]


def test_mixed_batch_off_interval_rolls_back(client, account, capture):
    _, h, _ = account()
    d = client.post("/api/devices", headers=h, json={"name": "Mixed"}).json()
    path = "/api/devices/" + d["id"]
    h["X-Device-Secret"] = d["secret"]
    client.post(
        path + "/switch", headers=h, json={"is_on": True, "report_id": str(uuid4())}
    ).raise_for_status()
    eligible = capture("eligible", "I will read.", days=0, seq=1)
    client.post(
        path + "/switch", headers=h, json={"is_on": False, "report_id": str(uuid4())}
    ).raise_for_status()
    forbidden = capture("forbidden", "I will skip.", days=0, seq=2)
    client.post(
        path + "/switch", headers=h, json={"is_on": True, "report_id": str(uuid4())}
    ).raise_for_status()
    res = client.post(path + "/events", headers=h, json={"events": [eligible, forbidden]})
    assert res.status_code == 409
    assert client.get("/api/events", headers=h).json() == []


def test_equal_timestamps_ordered_deterministically(client, paired, capture):
    p1, h1 = paired()
    p2, h2 = paired(h1)
    item = capture(days=2)
    ts = item["captured_at"]
    client.post(
        p1 + "/events",
        headers=h1,
        json={"events": [{"event_id": "b", "text": "seq2", "captured_at": ts, "sequence": 2}]},
    ).raise_for_status()
    client.post(
        p2 + "/events",
        headers=h2,
        json={"events": [{"event_id": "a", "text": "seq1", "captured_at": ts, "sequence": 1}]},
    ).raise_for_status()
    client.post(
        p1 + "/events",
        headers=h1,
        json={"events": [{"event_id": "c", "text": "seq1", "captured_at": ts, "sequence": 1}]},
    ).raise_for_status()
    got = [
        (e["sequence"], e["device_id"], e["event_id"])
        for e in client.get("/api/events", headers=h1).json()
    ]
    assert got == sorted(got) and len(got) == 3


def test_same_batch_conflict_and_oversized_rollback(client, paired, capture):
    path, h = paired()
    base = capture("dup", "I will buy milk.")
    conflict = client.post(
        path + "/events",
        headers=h,
        json={"events": [base, dict(base, text="I will buy eggs.")]},
    )
    assert conflict.status_code == 409
    assert client.get("/api/events", headers=h).json() == []
    oversized = client.post(
        path + "/events",
        headers=h,
        json={"events": [capture("good", "valid"), capture("big", "a" * 4097, seq=2)]},
    )
    assert oversized.status_code == 413
    assert client.get("/api/events", headers=h).json() == []


def test_offset_conflict_and_switch_report_conflict(client, paired, capture):
    path, h = paired()
    first = dict(capture("tz", "I will test tz."), captured_at="2026-12-30T18:30:00Z")
    same_instant_other_offset = dict(first, captured_at="2026-12-31T00:00:00+05:30")
    assert client.post(path + "/events", headers=h, json={"events": [first]}).status_code == 200
    assert (
        client.post(
            path + "/events", headers=h, json={"events": [same_instant_other_offset]}
        ).status_code
        == 409
    )
    report_id = str(uuid4())
    assert (
        client.post(
            path + "/switch", headers=h, json={"report_id": report_id, "is_on": False}
        ).status_code
        == 200
    )
    assert (
        client.post(
            path + "/switch", headers=h, json={"report_id": report_id, "is_on": True}
        ).status_code
        == 409
    )


def test_request_body_size_limit(client, paired):
    import asyncio
    import json

    from app.main import MAX_REQUEST_BODY_BYTES, MaxBodySizeMiddleware

    path, h = paired()
    oversized = b'{"events":[{"event_id":"big","text":"' + (b"x" * (MAX_REQUEST_BODY_BYTES + 1)) + b'"}]}'
    res = client.post(
        path + "/events",
        headers=h | {"Content-Type": "application/json"},
        content=oversized,
    )
    assert res.status_code == 413
    assert res.headers["cache-control"] == "no-store"
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["referrer-policy"] == "no-referrer"

    # Also verify streaming enforcement when Content-Length is omitted.
    async def run_streaming(headers, chunks):
        sent = []
        called = False

        async def downstream(scope, receive, send):
            nonlocal called
            called = True

        idx = 0

        async def receive():
            nonlocal idx
            chunk = chunks[idx]
            idx += 1
            return {"type": "http.request", "body": chunk, "more_body": idx < len(chunks)}

        async def send(msg):
            sent.append(msg)

        mw = MaxBodySizeMiddleware(downstream, max_bytes=16)
        await mw({"type": "http", "headers": headers}, receive, send)
        return called, sent

    called, sent = asyncio.run(run_streaming([], [b"a" * 10, b"b" * 10]))
    assert not called
    assert sent[0]["status"] == 413
    assert json.loads(sent[1]["body"])["detail"]

    called_dup, sent_dup = asyncio.run(
        run_streaming([(b"content-length", b"10"), (b"content-length", b"10")], [b""])
    )
    assert not called_dup
    assert sent_dup[0]["status"] == 400

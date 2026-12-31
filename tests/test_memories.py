from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services.memories import qualifying_days, resolve


def ask(client, h, q):
    return client.post("/api/recall", headers=h, json={"question": q}).json()


def test_days_and_last_tuesday():
    base = date(2027, 1, 1)

    def qualified(*days):
        return qualifying_days([base + timedelta(days=n) for n in days])

    assert not qualified(0, 0, 1)
    assert len(qualified(0, 1, 29)) == 3
    assert not qualified(0, 1, 30)
    event = SimpleNamespace(
        captured_at=datetime(2027, 1, 5, 18, 45, tzinfo=timezone.utc), offset_minutes=330
    )
    assert resolve("last Tuesday", event) == "2027-01-05"
    event.offset_minutes = 0
    assert resolve("last Tuesday and tomorrow", event) == "2026-12-29 and 2027-01-06"


@pytest.mark.review
def test_recall_scoped_and_citations_live(client, paired, capture):
    p, h = paired()
    other, b = paired()
    items = [
        capture("1", "I decided to visit Sam. I will call Sam tomorrow."),
        capture("2", "unrelated"),
    ]
    assert client.post(p + "/events", headers=h, json={"events": items}).status_code == 200
    before = ask(client, h, "What did I decide about Sam?")
    assert len(before["citations"]) == 1
    assert (
        client.post(
            other + "/events", headers=b, json={"events": [capture("1", "I decided to pay Sam.")]}
        ).status_code
        == 200
    )
    assert ask(client, h, "What did I decide about Sam?") == before
    assert not ask(client, h, "What did I decide about coffee?")["citations"]
    assert "tomorrow" not in ask(client, h, "What will I do?")["answer"]
    source = before["citations"][0]["sources"][0]
    assert source["event_id"] == "1"
    assert client.delete("/api/events/" + source["id"], headers=b).status_code == 404
    assert client.delete("/api/events/" + source["id"], headers=h).status_code == 204
    assert not ask(client, h, "What did I decide?")["citations"]
    assert not ask(client, h, "What will I do?")["citations"]
    assert "pay" in ask(client, b, "What did I decide?")["answer"]


def test_recompute_after_source_removal(client, paired, capture):
    p, h = paired()
    items = [
        capture(str(i), "Walk in Pune." if i % 2 else " WALK  in pune!", days=d)
        for i, d in enumerate([1, 1, 2, 3, 4])
    ]

    def matches():
        return ask(client, h, "What did I repeat?")["citations"]

    client.post(p + "/events", headers=h, json={"events": items[:3]}).raise_for_status()
    assert not matches()
    client.post(p + "/events", headers=h, json={"events": items[3:]}).raise_for_status()
    initial = matches()[0]
    assert len(initial["sources"]) == 5
    for index, remaining in [(0, 4), (-1, 3), (0, 0)]:
        pk = matches()[0]["sources"][index]["id"]
        client.delete("/api/events/" + pk, headers=h).raise_for_status()
        if remaining:
            updated = matches()[0]
            assert len(updated["sources"]) == remaining
            assert initial["memory_id"] == updated["memory_id"]
            assert pk not in str(updated)
        else:
            assert not matches()

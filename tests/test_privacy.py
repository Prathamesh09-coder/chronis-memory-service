import pytest


@pytest.mark.review
def test_invalid_request_does_not_echo_secrets(client, caplog, capsys):
    markers = ["pw-Q19", "unknown-field-M313", "session-J417"]
    reply = client.post(
        "/api/signup",
        json={"email": "a@x.test", "password": markers[0], "unexpected": markers[1]},
        headers={"Authorization": "Bearer " + markers[2]},
    )
    assert reply.status_code == 422
    captured = capsys.readouterr()
    for marker in markers:
        assert marker not in reply.text + caplog.text + captured.out + captured.err


@pytest.mark.review
def test_tokens_secrets_and_transcripts_stay_out_of_errors_and_logs(
    client, paired, capture, caplog, capsys
):
    path, h = paired()
    marker = "example-transcript-1345"
    ok = client.post(path + "/events", headers=h, json={"events": [capture(text=marker)]})
    invalid = client.post(
        path + "/events", headers=h, json={"events": [dict(capture(text=marker), sequence=False)]}
    )
    conflict = client.post(
        path + "/events", headers=h, json={"events": [capture(text=marker + "-new")]}
    )
    assert [ok.status_code, invalid.status_code, conflict.status_code] == [200, 422, 409]
    captured = capsys.readouterr()
    output = caplog.text + captured.out + captured.err + ok.text + invalid.text + conflict.text
    for secret in (h["Authorization"].split()[1], h["X-Device-Secret"], marker):
        assert secret not in output


@pytest.mark.review
def test_bystander_mentions_remain_literal_and_private(client, paired, capture):
    path, h = paired()
    other, b = paired()

    def lookup():
        return client.post(
            "/api/recall", headers=h, json={"question": "What do I remember about Sam?"}
        ).json()

    before = lookup()
    assert not before["citations"]
    batch = {"events": [capture(str(i), "Sam visited Pune.", days=i) for i in [1, 3, 5]]}
    client.post(other + "/events", headers=b, json=batch).raise_for_status()
    assert lookup() == before
    assert not client.get("/api/events", headers=h).json()
    assert not any(
        "person" in p or "entities" in p for p in client.get("/openapi.json").json()["paths"]
    )


@pytest.mark.review
def test_shared_word_response_comparison(client, paired, capture):
    # Diagnostic only. No timing threshold can prove absence of side channels.
    from statistics import median
    from time import perf_counter

    path, h = paired()
    remote, b = paired()
    client.post(
        path + "/events", headers=h, json={"events": [capture(text="I will call Sam.")]}
    ).raise_for_status()

    def samples():
        durations = []
        answers = []
        for _ in range(12):
            start = perf_counter()
            response = client.post(
                "/api/recall", headers=h, json={"question": "What will I do about Sam?"}
            )
            response.raise_for_status()
            durations.append((perf_counter() - start) * 1000)
            answers.append(response.json())
        return answers, median(durations)

    before, baseline = samples()
    client.post(
        remote + "/events", headers=b, json={"events": [capture(text="I will pay Sam.")]}
    ).raise_for_status()
    after, changed = samples()
    assert before == after and before[0]["citations"]
    print(f"Local recall medians in ms. Before {baseline:.2f}, after {changed:.2f}.")


@pytest.mark.review
def test_db_error_details_suppressed_in_pg_and_http(client, account):
    from uuid import uuid4

    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    from app.database import SessionLocal
    from app.main import database_error

    with SessionLocal() as db:
        assert db.scalar(text("SHOW log_error_verbosity")) == "terse"
        marker = "PRIVATE-DB-LOG-MARKER-" + uuid4().hex
        with pytest.raises(IntegrityError):
            with db.begin_nested():
                db.execute(
                    text(
                        "INSERT INTO events(id, device_id, event_id, captured_at, offset_minutes, "
                        "text, sequence) VALUES (:id, gen_random_uuid(), 'x', now(), 0, :t, 1)"
                    ),
                    {"id": str(uuid4()), "t": marker + ("a" * 4200)},
                )

    import asyncio

    resp = asyncio.run(database_error(None, RuntimeError(marker)))
    assert resp.status_code == 503
    assert marker not in resp.body.decode("utf-8")

import pytest


@pytest.mark.review
def test_invalid_request_does_not_echo_secrets(client, caplog, capsys):
    markers = ["pw-Q19", "unknown-field-M313", "session-J417"]
    reply = client.post("/api/signup", json={"email":"a@x.test", "password":markers[0],
        "unexpected": markers[1]}, headers={"Authorization":"Bearer "+markers[2]})
    assert reply.status_code == 422
    captured = capsys.readouterr()
    for marker in markers:
        assert marker not in reply.text + caplog.text + captured.out + captured.err

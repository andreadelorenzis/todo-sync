"""Web Push: VAPID keys, subscriptions, sending, notification after the scheduled plan."""
from datetime import datetime
from unittest import mock

import pytest

pywebpush = pytest.importorskip("pywebpush")

from planner import config, push, scheduler, store, todofile  # noqa: E402

SUB = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "k", "auth": "a"}}


def test_keys_are_generated_once():
    k = push.keys()
    assert k == push.keys() and len(k["public"]) == 87          # 65 bytes, base64url
    assert store.load("vapid.json") == k


def test_subscribe_validates_and_replaces():
    with pytest.raises(ValueError):
        push.subscribe({"endpoint": "http://insecure"})
    assert push.subscribe(SUB) == 1
    assert push.subscribe({**SUB, "keys": {"p256dh": "k2", "auth": "a"}}) == 1   # same device
    assert push.subscriptions()[0]["keys"]["p256dh"] == "k2"


def test_notify_drops_devices_that_are_gone():
    push.subscribe(SUB)
    push.subscribe({**SUB, "endpoint": "https://push.example/gone"})
    gone = pywebpush.WebPushException("gone", response=mock.Mock(status_code=410))

    def fake(sub, data, **kw):
        assert '"title": "x"' in data and kw["vapid_claims"]["sub"].startswith("https://")
        if sub["endpoint"].endswith("gone"):
            raise gone
    with mock.patch("pywebpush.webpush", fake):
        assert push.notify("x", "y") == 1
    assert [s["endpoint"] for s in push.subscriptions()] == [SUB["endpoint"]]


def test_scheduled_day_plan_notifies(monkeypatch):
    monkeypatch.setattr(config, "now", lambda: datetime(2026, 12, 12, 9, 0, tzinfo=config.LOCAL_TZ))
    todofile.change(lambda _: ["- [ ] CV in inglese", "- [ ] Corso AWS"])
    sent = []
    monkeypatch.setattr(push, "notify", lambda *a: sent.append(a) or 1)
    scheduler._day_job()
    title, body, url, tag = sent[0]
    assert title == "il piano di oggi" and "[!] CV in inglese" in body and tag == "day"


def test_vapid_claims_are_accepted_by_the_signer():
    from py_vapid import Vapid
    token = Vapid.from_string(push.keys()["private"]).sign({"sub": config.VAPID_SUBJECT,
                                                            "aud": "https://fcm.googleapis.com"})
    assert token["Authorization"].startswith("vapid t=")

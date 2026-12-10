"""Web Push notifications (VAPID) to the devices that subscribed in the PWA.

Push needs HTTPS: the PWA is reached through `tailscale serve` (a valid *.ts.net certificate), also away from home.
The keys come from .env (VAPID_PRIVATE_KEY / VAPID_PUBLIC_KEY) or are generated once into the state folder.
Subscriptions that the push service reports as gone (404/410) are dropped.
"""
import base64
import json

from . import config, store


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def keys() -> dict:
    if config.VAPID_PRIVATE_KEY and config.VAPID_PUBLIC_KEY:
        return {"private": config.VAPID_PRIVATE_KEY, "public": config.VAPID_PUBLIC_KEY}
    k = store.load("vapid.json")
    if k.get("private") and k.get("public"):
        return k
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    pk = ec.generate_private_key(ec.SECP256R1())
    k = {"private": _b64(pk.private_numbers().private_value.to_bytes(32, "big")),
         "public": _b64(pk.public_key().public_bytes(serialization.Encoding.X962,
                                                      serialization.PublicFormat.UncompressedPoint))}
    store.save(k, "vapid.json")
    return k


def subscriptions() -> list[dict]:
    return store.load("push.json", default={"subs": []}).get("subs", [])


def subscribe(sub: dict) -> int:
    if not isinstance(sub, dict) or not str(sub.get("endpoint", "")).startswith("https://") \
            or not isinstance(sub.get("keys"), dict):
        raise ValueError("iscrizione non valida")
    clean = {"endpoint": sub["endpoint"], "keys": {"p256dh": sub["keys"].get("p256dh", ""),
                                                   "auth": sub["keys"].get("auth", "")}}
    data = store.update(lambda d: {"subs": [s for s in d.get("subs", []) if s["endpoint"] != clean["endpoint"]]
                                   + [clean]}, "push.json", default={"subs": []})
    return len(data["subs"])


def unsubscribe(endpoint: str) -> None:
    store.update(lambda d: {"subs": [s for s in d.get("subs", []) if s["endpoint"] != endpoint]},
                 "push.json", default={"subs": []})


def notify(title: str, body: str, url: str = "/", tag: str = "planner") -> int:
    """Sends to every device; returns how many received it."""
    subs = subscriptions()
    if not subs:
        return 0
    from pywebpush import WebPushException, webpush
    k = keys()
    payload = json.dumps({"title": title, "body": body[:240], "url": url, "tag": tag}, ensure_ascii=False)
    sent, gone = 0, []
    for s in subs:
        try:
            webpush(s, payload, vapid_private_key=k["private"], vapid_claims={"sub": config.VAPID_SUBJECT},
                    ttl=6 * 3600, timeout=15)
            sent += 1
        except WebPushException as e:
            status = getattr(e.response, "status_code", None)
            if status in (404, 410):
                gone.append(s["endpoint"])
            print(f"[push] non inviata ({status}): {e}", flush=True)
        except Exception as e:   # network: the next notification retries
            print(f"[push] non inviata: {e!r}", flush=True)
    for ep in gone:
        unsubscribe(ep)
    return sent

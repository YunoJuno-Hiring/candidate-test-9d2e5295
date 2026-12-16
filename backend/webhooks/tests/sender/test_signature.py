import base64
import hashlib
import hmac

from webhooks import sender
from webhooks.models import generate_secret


def test_sign_matches_standard_webhooks_vector():
    # The test vector of the Standard Webhooks reference libraries, so any of
    # them can verify our signatures.
    signature = sender.sign(
        'whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw',
        'msg_p5jXN8AQM9LWM0D4loKWxJek',
        1614265330,
        b'{"test": 2432232314}',
    )

    assert signature == 'v1,g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE='


def test_sign_verifies_with_endpoint_secret():
    secret = generate_secret()
    body = b'{"id":"abc"}'

    signature = sender.sign(secret, 'evt_1', 1797413400, body)

    key = base64.b64decode(secret.removeprefix('whsec_'))
    expected = base64.b64encode(hmac.new(key, b'evt_1.1797413400.' + body, hashlib.sha256).digest()).decode()
    assert signature.startswith('v1,')
    assert hmac.compare_digest(signature.removeprefix('v1,'), expected)


def test_sign_changes_with_each_input():
    secret = generate_secret()
    signature = sender.sign(secret, 'evt_1', 1797413400, b'{"a":1}')

    assert sender.sign(secret, 'evt_2', 1797413400, b'{"a":1}') != signature
    assert sender.sign(secret, 'evt_1', 1797413401, b'{"a":1}') != signature
    assert sender.sign(secret, 'evt_1', 1797413400, b'{"a":2}') != signature
    assert sender.sign(generate_secret(), 'evt_1', 1797413400, b'{"a":1}') != signature


def test_serialize_payload_is_deterministic():
    # jsonb doesn't keep key order, so the same payload can come back ordered
    # differently; every attempt must still send identical bytes (D6).
    one = {'type': 't', 'data': {'b': 2, 'a': [1, {'y': 1, 'x': 2}]}, 'id': 'e'}
    two = {'id': 'e', 'data': {'a': [1, {'x': 2, 'y': 1}], 'b': 2}, 'type': 't'}

    assert sender.serialize_payload(one) == sender.serialize_payload(two)
    assert sender.serialize_payload(one) == b'{"data":{"a":[1,{"x":2,"y":1}],"b":2},"id":"e","type":"t"}'

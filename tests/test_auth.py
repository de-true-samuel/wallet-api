from datetime import timedelta

import jwt
import pytest

from tests.helpers import PASSWORD, count, rows, seed_user
from wallet.api.ratelimit import limiter
from wallet.core.config import get_settings
from wallet.core.security import create_access_token


def register(client, email="new@wallets.dev", password=PASSWORD):
    return client.post("/v1/auth/register", json={"email": email, "password": password})


def login(client, email, password=PASSWORD):
    return client.post("/v1/auth/login", json={"email": email, "password": password})


def test_register_then_login_and_use_token(client):
    created = register(client)
    assert created.status_code == 201
    assert created.json()["role"] == "user"
    assert "password" not in created.text and "hash" not in created.text
    tokens = login(client, "new@wallets.dev").json()
    assert tokens["token_type"] == "bearer" and tokens["expires_in"] == 15 * 60
    me = client.get("/v1/wallets", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert me.status_code == 200 and me.json() == []


def test_register_cannot_choose_a_role(client):
    response = client.post(
        "/v1/auth/register",
        json={"email": "evil@wallets.dev", "password": PASSWORD, "role": "admin"},
    )
    assert response.status_code == 422  # extra fields are forbidden


def test_duplicate_email_is_case_insensitive_409(client):
    register(client, "Dup@Wallets.dev")
    again = register(client, "dup@wallets.dev")
    assert again.status_code == 409 and again.json()["code"] == "EMAIL_ALREADY_REGISTERED"


def test_weak_password_is_rejected_without_echoing_it(client):
    response = register(client, password="weakpw1")
    assert response.status_code == 422 and "weakpw1" not in response.text


def test_passwords_are_stored_as_argon2id_hashes(client):
    register(client)
    (stored,) = rows("SELECT password_hash FROM users")[0]
    assert stored.startswith("$argon2id$") and PASSWORD not in stored


def test_login_errors_do_not_reveal_whether_an_email_exists(client):
    seed = seed_user("real")
    wrong_password = login(client, seed.email, "wrong-password")
    unknown_email = login(client, "ghost@wallets.dev")
    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json()["code"] == unknown_email.json()["code"] == "INVALID_CREDENTIALS"
    assert wrong_password.json()["detail"] == unknown_email.json()["detail"]


@pytest.mark.parametrize(
    "headers,code",
    [
        ({}, "NOT_AUTHENTICATED"),
        ({"Authorization": "Bearer"}, "NOT_AUTHENTICATED"),
        ({"Authorization": "Basic abc"}, "NOT_AUTHENTICATED"),
        ({"Authorization": "Bearer not-a-jwt"}, "INVALID_TOKEN"),
    ],
)
def test_missing_or_malformed_credentials_are_401(client, headers, code):
    response = client.get("/v1/wallets", headers=headers)
    assert response.status_code == 401 and response.json()["code"] == code
    assert response.headers["www-authenticate"] == "Bearer"


def test_expired_token_is_401(client):
    user = seed_user()
    token = create_access_token(user.actor.id, ttl=timedelta(seconds=-5))
    response = client.get("/v1/wallets", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401 and response.json()["code"] == "TOKEN_EXPIRED"


def test_tampered_signature_is_rejected(client):
    user = seed_user()
    token = user.headers["Authorization"].split()[1]
    forged = token[:-3] + ("AAA" if not token.endswith("AAA") else "BBB")
    response = client.get("/v1/wallets", headers={"Authorization": f"Bearer {forged}"})
    assert response.status_code == 401 and response.json()["code"] == "INVALID_TOKEN"


def test_unsigned_alg_none_token_is_rejected(client):
    user = seed_user()
    forged = jwt.encode(
        {"sub": str(user.actor.id), "typ": "access", "iat": 1, "exp": 4_000_000_000},
        None,
        algorithm="none",
    )
    response = client.get("/v1/wallets", headers={"Authorization": f"Bearer {forged}"})
    assert response.status_code == 401 and response.json()["code"] == "INVALID_TOKEN"


def test_token_signed_with_another_algorithm_is_rejected(client):
    user = seed_user()
    forged = jwt.encode(
        {"sub": str(user.actor.id), "typ": "access", "iat": 1, "exp": 4_000_000_000},
        get_settings().jwt_secret,
        algorithm="HS512",
    )
    response = client.get("/v1/wallets", headers={"Authorization": f"Bearer {forged}"})
    assert response.status_code == 401


def test_refresh_token_cannot_be_used_as_an_access_token(client):
    seed = seed_user()
    tokens = login(client, seed.email).json()
    response = client.get(
        "/v1/wallets", headers={"Authorization": f"Bearer {tokens['refresh_token']}"}
    )
    assert response.status_code == 401


def test_refresh_rotates_and_old_token_stops_working(client):
    seed = seed_user()
    first = login(client, seed.email).json()
    second = client.post("/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert second.status_code == 200
    new_pair = second.json()
    assert new_pair["refresh_token"] != first["refresh_token"]
    ok = client.get("/v1/wallets", headers={"Authorization": f"Bearer {new_pair['access_token']}"})
    assert ok.status_code == 200

    replay = client.post("/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert replay.status_code == 401 and replay.json()["code"] == "REFRESH_TOKEN_REUSED"


def test_reuse_of_a_rotated_token_revokes_the_whole_family(client):
    """The stolen-token scenario: thief replays an old token, the legit newer one dies too."""
    seed = seed_user()
    first = login(client, seed.email).json()
    newer = client.post("/v1/auth/refresh", json={"refresh_token": first["refresh_token"]}).json()
    client.post("/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})  # thief
    response = client.post("/v1/auth/refresh", json={"refresh_token": newer["refresh_token"]})
    assert response.status_code == 401


def test_unknown_refresh_token_is_401(client):
    response = client.post("/v1/auth/refresh", json={"refresh_token": "nope"})
    assert response.status_code == 401 and response.json()["code"] == "INVALID_REFRESH_TOKEN"


def test_refresh_tokens_are_stored_hashed(client):
    seed = seed_user()
    raw = login(client, seed.email).json()["refresh_token"]
    stored = [r[0] for r in rows("SELECT token_hash FROM refresh_tokens")]
    assert len(stored) == 1 and raw not in stored and len(stored[0]) == 64


def test_login_is_rate_limited(client):
    limiter.limit_override = 3
    for _ in range(3):
        assert login(client, "x@wallets.dev", "whatever1").status_code == 401
    blocked = login(client, "x@wallets.dev", "whatever1")
    assert blocked.status_code == 429 and "retry-after" in blocked.headers
    assert count("users") == 0

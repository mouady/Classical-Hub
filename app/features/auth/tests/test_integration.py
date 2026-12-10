"""HTTP integration tests for auth via the Flask test client."""

import time

import pyotp
import pytest

pytestmark = pytest.mark.integration


def test_login_page_renders(test_client):
    response = test_client.get("/login")
    assert response.status_code == 200


def test_signup_page_renders(test_client):
    response = test_client.get("/signup/")
    assert response.status_code == 200


def test_signup_then_login_round_trip(test_client):
    signup = test_client.post(
        "/signup/",
        data={
            "email": "carol@example.com",
            "password": "carolpass",
            "name": "Carol",
            "surname": "Smith",
        },
        follow_redirects=False,
    )
    assert signup.status_code in (302, 303)

    # Logout to clear the session, then log back in with the new credentials.
    test_client.get("/logout", follow_redirects=False)
    login = test_client.post(
        "/login",
        data={"email": "carol@example.com", "password": "carolpass"},
        follow_redirects=False,
    )
    assert login.status_code in (302, 303)


def test_login_with_invalid_credentials_keeps_form(test_client):
    response = test_client.post(
        "/login",
        data={"email": "nobody@example.com", "password": "wrong"},
        follow_redirects=False,
    )
    assert response.status_code == 200


def _signup_and_logout(test_client, email):
    test_client.post(
        "/signup/",
        data={"email": email, "password": "rememberpass", "name": "Remy", "surname": "Ember"},
        follow_redirects=False,
    )
    test_client.get("/logout", follow_redirects=False)


def _sets_remember_cookie(response):
    return any(header.startswith("remember_token=") for header in response.headers.getlist("Set-Cookie"))


def test_login_with_remember_me_sets_the_remember_cookie(test_client):
    _signup_and_logout(test_client, "remember@example.com")

    response = test_client.post(
        "/login",
        data={"email": "remember@example.com", "password": "rememberpass", "remember_me": "y"},
        follow_redirects=False,
    )

    assert response.status_code in (302, 303)
    assert _sets_remember_cookie(response)


def test_login_without_remember_me_does_not_set_the_remember_cookie(test_client):
    _signup_and_logout(test_client, "forget@example.com")

    response = test_client.post(
        "/login",
        data={"email": "forget@example.com", "password": "rememberpass"},
        follow_redirects=False,
    )

    assert response.status_code in (302, 303)
    assert not _sets_remember_cookie(response)


def _login(test_client, email, password, remember=False):
    data = {"email": email, "password": password}
    if remember:
        data["remember_me"] = "y"
    return test_client.post("/login", data=data, follow_redirects=False)


def _second_step(test_client, code):
    return test_client.post("/login/2fa", data={"code": code}, follow_redirects=False)


def _wrong_totp(secret):
    return "000000" if pyotp.TOTP(secret).now() != "000000" else "111111"


def _is_logged_in(test_client):
    return test_client.get("/profile/summary", follow_redirects=False).status_code == 200


def test_login_with_two_factor_asks_for_the_code(test_client, user_with_2fa):
    response = _login(test_client, user_with_2fa.email, user_with_2fa.password)

    assert response.status_code in (302, 303)
    assert response.headers["Location"].endswith("/login/2fa")
    assert not _is_logged_in(test_client)
    page = test_client.get("/login/2fa")
    assert page.status_code == 200
    assert "Authentication code or recovery code" in page.get_data(as_text=True)


def test_second_step_with_a_valid_code_logs_in(test_client, user_with_2fa):
    _login(test_client, user_with_2fa.email, user_with_2fa.password)

    response = _second_step(test_client, pyotp.TOTP(user_with_2fa.secret).now())

    assert response.status_code in (302, 303)
    assert "/login" not in response.headers["Location"]
    assert _is_logged_in(test_client)


def test_second_step_with_an_invalid_code_shows_an_error(test_client, user_with_2fa):
    _login(test_client, user_with_2fa.email, user_with_2fa.password)

    response = _second_step(test_client, _wrong_totp(user_with_2fa.secret))

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Invalid code" in body
    assert "4 attempts left" in body
    assert not _is_logged_in(test_client)


def test_second_step_locks_after_too_many_invalid_codes(test_client, user_with_2fa):
    _login(test_client, user_with_2fa.email, user_with_2fa.password)
    wrong = _wrong_totp(user_with_2fa.secret)

    for _ in range(4):
        _second_step(test_client, wrong)
    response = _second_step(test_client, wrong)

    assert response.status_code in (302, 303)
    assert response.headers["Location"].endswith("/login")
    assert _second_step(test_client, pyotp.TOTP(user_with_2fa.secret).now()).headers["Location"].endswith("/login")
    assert not _is_logged_in(test_client)


def test_recovery_code_logs_in_only_once(test_client, user_with_2fa):
    code = user_with_2fa.recovery_codes[0]
    _login(test_client, user_with_2fa.email, user_with_2fa.password)
    first = _second_step(test_client, code)
    assert first.status_code in (302, 303)
    assert _is_logged_in(test_client)

    test_client.get("/logout", follow_redirects=False)
    _login(test_client, user_with_2fa.email, user_with_2fa.password)
    second = _second_step(test_client, code)

    assert second.status_code == 200
    assert "Invalid code" in second.get_data(as_text=True)
    assert not _is_logged_in(test_client)


def test_second_step_without_a_pending_login_goes_back_to_login(test_client):
    response = test_client.get("/login/2fa", follow_redirects=False)

    assert response.status_code in (302, 303)
    assert response.headers["Location"].endswith("/login")


def test_expired_second_step_goes_back_to_login(test_client, user_with_2fa):
    _login(test_client, user_with_2fa.email, user_with_2fa.password)
    with test_client.session_transaction() as sess:
        pending = dict(sess["two_factor_pending"])
        pending["started_at"] = int(time.time()) - 301
        sess["two_factor_pending"] = pending

    response = test_client.get("/login/2fa", follow_redirects=True)

    assert response.request.path == "/login"
    assert "Your sign-in expired" in response.get_data(as_text=True)


@pytest.mark.parametrize("remember", [True, False])
def test_second_step_respects_remember_me(test_client, user_with_2fa, remember):
    first = _login(test_client, user_with_2fa.email, user_with_2fa.password, remember=remember)
    assert not _sets_remember_cookie(first)

    response = _second_step(test_client, pyotp.TOTP(user_with_2fa.secret).now())

    assert _sets_remember_cookie(response) is remember

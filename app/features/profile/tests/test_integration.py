"""HTTP integration tests for profile via the Flask test client."""

import re
from datetime import datetime, timedelta

import pyotp
import pytest

from app import db
from app.features.auth.repositories import RecoveryCodeRepository, UserRepository
from app.features.auth.services import TwoFactorService
from app.features.dataset.models import DataSet, DSMetaData, PublicationType
from app.features.profile.repositories import UserProfileRepository

pytestmark = pytest.mark.integration

BASE_TIME = datetime(2024, 1, 1, 12, 0, 0)


def signup(test_client, email="profile-user@example.com", name="Ada", surname="Lovelace"):
    """Register and log in a user, returning the response of the signup POST."""
    return test_client.post(
        "/signup/",
        data={"email": email, "password": "profilepass", "name": name, "surname": surname},
        follow_redirects=False,
    )


def make_dataset(user_id, title, created_at):
    meta = DSMetaData(
        title=title,
        description=f"Description for {title}",
        publication_type=PublicationType.NONE,
    )
    db.session.add(meta)
    db.session.flush()
    db.session.add(DataSet(user_id=user_id, ds_meta_data_id=meta.id, created_at=created_at))
    db.session.commit()


def test_summary_requires_login(test_client):
    response = test_client.get("/profile/summary", follow_redirects=False)
    assert response.status_code in (302, 303)
    assert "/login" in response.headers["Location"]


def test_edit_requires_login(test_client):
    response = test_client.get("/profile/edit", follow_redirects=False)
    assert response.status_code in (302, 303)
    assert "/login" in response.headers["Location"]


def test_summary_renders_profile_details(test_app, test_client):
    signup(test_client, email="summary@example.com", name="Ada", surname="Lovelace")

    response = test_client.get("/profile/summary")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Ada" in body
    assert "Lovelace" in body
    assert "summary@example.com" in body
    assert "0 datasets" in body


def test_summary_lists_owned_datasets_and_paginates(test_app, test_client):
    signup(test_client, email="datasets@example.com")
    with test_app.app_context():
        profile = UserProfileRepository().get_by_column("user_id", 1)[0]
        for index in range(7):
            make_dataset(profile.user_id, f"dataset-{index}", BASE_TIME + timedelta(minutes=index))

    first = test_client.get("/profile/summary")
    second = test_client.get("/profile/summary?page=2")

    first_body = first.get_data(as_text=True)
    second_body = second.get_data(as_text=True)
    assert "7 datasets" in first_body
    # Default page size is 5, newest first.
    assert "dataset-6" in first_body
    assert "dataset-0" not in first_body
    assert "dataset-0" in second_body
    assert "dataset-1" in second_body
    assert "dataset-6" not in second_body


def test_edit_page_renders_form_fields(test_client):
    signup(test_client, email="editpage@example.com")

    response = test_client.get("/profile/edit")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert 'name="name"' in body
    assert 'name="surname"' in body
    assert 'name="orcid"' in body


def test_edit_form_is_prefilled_with_stored_profile(test_app, test_client):
    signup(test_client, email="prefilled@example.com", name="Ada", surname="Lovelace")
    with test_app.app_context():
        repo = UserProfileRepository()
        profile = repo.get_by_column("user_id", 1)[0]
        repo.update(profile.id, orcid="0000-0001-2345-6789", affiliation="Analytical Engine Lab")

    response = test_client.get("/profile/edit")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert 'value="Ada"' in body
    assert 'value="Lovelace"' in body
    assert 'value="0000-0001-2345-6789"' in body
    assert 'value="Analytical Engine Lab"' in body


def test_edit_partial_post_preserves_fields_left_out_of_the_form(test_app, test_client):
    signup(test_client, email="partialedit@example.com", name="Ada", surname="Lovelace")
    with test_app.app_context():
        repo = UserProfileRepository()
        profile = repo.get_by_column("user_id", 1)[0]
        repo.update(profile.id, orcid="0000-0001-2345-6789", affiliation="Analytical Engine Lab")

    response = test_client.post(
        "/profile/edit",
        data={"name": "Augusta", "surname": "King"},
        follow_redirects=False,
    )

    assert response.status_code in (302, 303)
    with test_app.app_context():
        profile = UserProfileRepository().get_by_column("user_id", 1)[0]
        assert profile.name == "Augusta"
        assert profile.surname == "King"
        # Fields absent from the submitted data keep their stored values.
        assert profile.orcid == "0000-0001-2345-6789"
        assert profile.affiliation == "Analytical Engine Lab"


def test_edit_post_updates_profile_and_redirects(test_app, test_client):
    signup(test_client, email="editpost@example.com", name="Ada", surname="Lovelace")

    response = test_client.post(
        "/profile/edit",
        data={
            "name": "Augusta",
            "surname": "King",
            "orcid": "0000-0001-2345-6789",
            "affiliation": "Analytical Engine Lab",
        },
        follow_redirects=False,
    )

    assert response.status_code in (302, 303)
    assert "/profile/edit" in response.headers["Location"]
    with test_app.app_context():
        profile = UserProfileRepository().get_by_column("user_id", 1)[0]
        assert profile.name == "Augusta"
        assert profile.surname == "King"
        assert profile.orcid == "0000-0001-2345-6789"


def test_edit_post_with_invalid_orcid_rerenders_with_error(test_app, test_client):
    signup(test_client, email="editbad@example.com", name="Ada", surname="Lovelace")

    response = test_client.post(
        "/profile/edit",
        data={"name": "Augusta", "surname": "King", "orcid": "123"},
        follow_redirects=False,
    )

    assert response.status_code == 200
    assert "orcid" in response.get_data(as_text=True).lower()
    with test_app.app_context():
        profile = UserProfileRepository().get_by_column("user_id", 1)[0]
        assert profile.name == "Ada"
        assert profile.orcid is None


SETUP_URL = "/profile/2fa/setup"
SETUP_SESSION_KEY = "two_factor_setup_secret"


def pending_secret(test_client):
    with test_client.session_transaction() as sess:
        return sess.get(SETUP_SESSION_KEY)


def stored_user(test_app, email):
    with test_app.app_context():
        user = UserRepository().get_by_email(email)
        return user.two_factor_enabled, user.totp_secret, len(RecoveryCodeRepository().get_by_user(user.id))


def wrong_code(secret):
    return "000000" if pyotp.TOTP(secret).now() != "000000" else "111111"


def test_two_factor_setup_requires_login(test_client):
    response = test_client.get(SETUP_URL, follow_redirects=False)
    assert response.status_code in (302, 303)
    assert "/login" in response.headers["Location"]


def test_two_factor_setup_shows_qr_and_key_without_touching_the_database(test_app, test_client):
    signup(test_client, email="setup@example.com")

    response = test_client.get(SETUP_URL)

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    body = response.get_data(as_text=True)
    secret = pending_secret(test_client)
    assert secret
    assert 'src="data:image/svg+xml' in body
    assert TwoFactorService.format_secret(secret) in body
    assert stored_user(test_app, "setup@example.com") == (False, None, 0)


def test_two_factor_setup_keeps_the_same_secret_on_reload(test_client):
    signup(test_client, email="reload@example.com")

    test_client.get(SETUP_URL)
    first = pending_secret(test_client)
    test_client.get(SETUP_URL)

    assert pending_secret(test_client) == first


def test_two_factor_setup_with_a_valid_code_shows_recovery_codes(test_app, test_client):
    signup(test_client, email="valid2fa@example.com")
    test_client.get(SETUP_URL)
    secret = pending_secret(test_client)

    response = test_client.post(SETUP_URL, data={"code": pyotp.TOTP(secret).now()})

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    codes = re.findall(r'class="recovery-code[^"]*">([0-9a-f]{5}-[0-9a-f]{5})<', response.get_data(as_text=True))
    assert len(set(codes)) == 10
    assert pending_secret(test_client) is None
    assert stored_user(test_app, "valid2fa@example.com") == (True, secret, 10)


def test_two_factor_setup_with_an_invalid_code_does_not_enable(test_app, test_client):
    signup(test_client, email="invalid2fa@example.com")
    test_client.get(SETUP_URL)
    secret = pending_secret(test_client)

    response = test_client.post(SETUP_URL, data={"code": wrong_code(secret)})

    assert response.status_code == 200
    assert "Invalid code" in response.get_data(as_text=True)
    assert pending_secret(test_client) == secret
    assert stored_user(test_app, "invalid2fa@example.com") == (False, None, 0)


def test_two_factor_setup_post_without_a_pending_secret_starts_again(test_app, test_client):
    signup(test_client, email="nosecret@example.com")

    response = test_client.post(SETUP_URL, data={"code": "123456"}, follow_redirects=False)

    assert response.status_code in (302, 303)
    assert response.headers["Location"].endswith(SETUP_URL)
    assert stored_user(test_app, "nosecret@example.com") == (False, None, 0)


def test_two_factor_setup_redirects_when_already_enabled(test_app, test_client):
    signup(test_client, email="already@example.com")
    test_client.get(SETUP_URL)
    secret = pending_secret(test_client)
    test_client.post(SETUP_URL, data={"code": pyotp.TOTP(secret).now()})

    response = test_client.get(SETUP_URL, follow_redirects=False)

    assert response.status_code in (302, 303)
    assert "/profile/summary" in response.headers["Location"]
    assert pending_secret(test_client) is None
    assert stored_user(test_app, "already@example.com") == (True, secret, 10)


def test_summary_shows_the_two_factor_status(test_client):
    signup(test_client, email="status@example.com")

    before = test_client.get("/profile/summary").get_data(as_text=True)
    test_client.get(SETUP_URL)
    secret = pending_secret(test_client)
    test_client.post(SETUP_URL, data={"code": pyotp.TOTP(secret).now()})
    after = test_client.get("/profile/summary").get_data(as_text=True)

    assert '<span id="two-factor-status">Disabled</span>' in before
    assert 'id="enable-two-factor"' in before
    assert '<span id="two-factor-status">Enabled</span>' in after
    assert 'id="enable-two-factor"' not in after


DISABLE_URL = "/profile/2fa/disable"


def enable_two_factor(test_client):
    test_client.get(SETUP_URL)
    secret = pending_secret(test_client)
    response = test_client.post(SETUP_URL, data={"code": pyotp.TOTP(secret).now()})
    codes = re.findall(r'class="recovery-code[^"]*">([0-9a-f]{5}-[0-9a-f]{5})<', response.get_data(as_text=True))
    return secret, codes


def test_two_factor_disable_requires_login(test_client):
    response = test_client.get(DISABLE_URL, follow_redirects=False)
    assert response.status_code in (302, 303)
    assert "/login" in response.headers["Location"]


def test_two_factor_disable_is_not_offered_without_two_factor(test_client):
    signup(test_client, email="nodisable@example.com")

    response = test_client.get(DISABLE_URL, follow_redirects=False)
    summary = test_client.get("/profile/summary").get_data(as_text=True)

    assert response.status_code in (302, 303)
    assert "/profile/summary" in response.headers["Location"]
    assert 'id="disable-two-factor"' not in summary


def test_two_factor_disable_page_is_offered_with_two_factor(test_client):
    signup(test_client, email="offerdisable@example.com")
    enable_two_factor(test_client)

    summary = test_client.get("/profile/summary").get_data(as_text=True)
    page = test_client.get(DISABLE_URL)

    assert 'id="disable-two-factor"' in summary
    assert page.status_code == 200
    assert "Authentication code or recovery code" in page.get_data(as_text=True)


def test_two_factor_disable_with_a_valid_code(test_app, test_client):
    signup(test_client, email="disable@example.com")
    secret, _ = enable_two_factor(test_client)

    response = test_client.post(DISABLE_URL, data={"code": pyotp.TOTP(secret).now()}, follow_redirects=True)

    body = response.get_data(as_text=True)
    assert response.request.path == "/profile/summary"
    assert "Two-factor authentication has been disabled." in body
    assert '<span id="two-factor-status">Disabled</span>' in body
    assert 'id="enable-two-factor"' in body
    assert stored_user(test_app, "disable@example.com") == (False, None, 0)


def test_two_factor_disable_with_a_recovery_code(test_app, test_client):
    signup(test_client, email="disablerecovery@example.com")
    _, codes = enable_two_factor(test_client)

    test_client.post(DISABLE_URL, data={"code": codes[0]})

    assert stored_user(test_app, "disablerecovery@example.com") == (False, None, 0)


def test_two_factor_disable_with_an_invalid_code_keeps_it(test_app, test_client):
    signup(test_client, email="keep2fa@example.com")
    secret, _ = enable_two_factor(test_client)

    response = test_client.post(DISABLE_URL, data={"code": wrong_code(secret)})

    assert response.status_code == 200
    assert "Invalid code" in response.get_data(as_text=True)
    assert stored_user(test_app, "keep2fa@example.com") == (True, secret, 10)


def test_login_after_disabling_skips_the_second_step(test_client):
    signup(test_client, email="relogin@example.com")
    secret, _ = enable_two_factor(test_client)
    test_client.post(DISABLE_URL, data={"code": pyotp.TOTP(secret).now()})
    test_client.get("/logout")

    response = test_client.post(
        "/login", data={"email": "relogin@example.com", "password": "profilepass"}, follow_redirects=False
    )

    assert response.status_code in (302, 303)
    assert "/login" not in response.headers["Location"]
    assert test_client.get("/profile/summary", follow_redirects=False).status_code == 200


def test_enabling_again_after_disabling_uses_a_new_secret(test_client):
    signup(test_client, email="reenable@example.com")
    old_secret, _ = enable_two_factor(test_client)
    test_client.post(DISABLE_URL, data={"code": pyotp.TOTP(old_secret).now()})

    test_client.get(SETUP_URL)

    new_secret = pending_secret(test_client)
    assert new_secret
    assert new_secret != old_secret

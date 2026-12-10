"""Browser-driven end-to-end tests for auth.

Runs against the live app and the selenium grid started by
``docker compose -f docker/docker-compose.dev.yml up``, so it uses the
seeded development database rather than the test database. Run with::

    rosemary test auth --e2e
"""

import uuid

import pyotp
import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from tests.selenium_support import close_driver, get_host_for_selenium_testing, initialize_driver

pytestmark = pytest.mark.e2e

TWO_FACTOR_EMAIL = "user3@example.com"
TWO_FACTOR_PASSWORD = "tess-factor-2fa"
TWO_FACTOR_SECRET = "UFMNPKDJQX33TDR4GKGLFYGMCPPAMFDT"
NEW_USER_PASSWORD = "e2e-two-factor"


def test_login_with_seeded_user_reaches_the_dashboard():
    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()
        driver.get(f"{host}/login")

        driver.find_element(By.NAME, "email").send_keys("user1@example.com")
        driver.find_element(By.NAME, "password").send_keys("1234")
        driver.find_element(By.ID, "submit").click()

        # The logout control is an icon link, so match on its href rather than
        # on link text.
        WebDriverWait(driver, 15).until(EC.presence_of_element_located((By.CSS_SELECTOR, 'a[href="/logout"]')))
        assert driver.current_url.rstrip("/") == host.rstrip("/")
    finally:
        close_driver(driver)


def test_login_with_wrong_password_keeps_the_user_on_the_form():
    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()
        driver.get(f"{host}/login")

        driver.find_element(By.NAME, "email").send_keys("user1@example.com")
        driver.find_element(By.NAME, "password").send_keys("definitely-not-the-password")
        driver.find_element(By.ID, "submit").click()

        WebDriverWait(driver, 15).until(EC.presence_of_element_located((By.NAME, "password")))
        assert "/login" in driver.current_url
        assert not driver.find_elements(By.CSS_SELECTOR, 'a[href="/logout"]')
    finally:
        close_driver(driver)


def _wait_for(driver, by, value):
    return WebDriverWait(driver, 15).until(EC.presence_of_element_located((by, value)))


def _click_when_settled(driver, by, value):
    WebDriverWait(driver, 15).until(lambda d: d.execute_script("return document.readyState") == "complete")
    element = _wait_for(driver, by, value)
    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", element)
    element.click()


def _submit_when_settled(driver):
    _click_when_settled(driver, By.ID, "submit")


def _is_logged_in(driver):
    return bool(driver.find_elements(By.CSS_SELECTOR, 'a[href="/logout"]'))


def _wait_until_logged_in(driver):
    _wait_for(driver, By.CSS_SELECTOR, 'a[href="/logout"]')


def _sign_up(driver, host):
    email = f"e2e-2fa-{uuid.uuid4().hex[:12]}@example.com"
    driver.get(f"{host}/signup/")
    driver.find_element(By.NAME, "name").send_keys("Etoe")
    driver.find_element(By.NAME, "surname").send_keys("Factor")
    driver.find_element(By.NAME, "email").send_keys(email)
    driver.find_element(By.NAME, "password").send_keys(NEW_USER_PASSWORD)
    _submit_when_settled(driver)
    _wait_until_logged_in(driver)
    return email


def _log_in(driver, host, email, password):
    driver.get(f"{host}/login")
    driver.find_element(By.NAME, "email").send_keys(email)
    driver.find_element(By.NAME, "password").send_keys(password)
    _submit_when_settled(driver)


def _enter_code(driver, code):
    field = _wait_for(driver, By.NAME, "code")
    field.clear()
    field.send_keys(code)
    _submit_when_settled(driver)


def _wrong_code(secret):
    return "000000" if pyotp.TOTP(secret).now() != "000000" else "111111"


def _recovery_codes(driver):
    _wait_for(driver, By.ID, "recovery-codes")
    return [element.text for element in driver.find_elements(By.CSS_SELECTOR, "#recovery-codes .recovery-code")]


def _enable_two_factor(driver, host):
    driver.get(f"{host}/profile/summary")
    _click_when_settled(driver, By.ID, "enable-two-factor")
    secret = _wait_for(driver, By.ID, "two-factor-secret").text.replace(" ", "")
    _enter_code(driver, pyotp.TOTP(secret).now())
    return secret, _recovery_codes(driver)


def test_enable_two_factor_from_the_profile():
    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()
        _sign_up(driver, host)
        driver.get(f"{host}/profile/summary")
        _click_when_settled(driver, By.ID, "enable-two-factor")

        qr_code = _wait_for(driver, By.ID, "two-factor-qr")
        secret = driver.find_element(By.ID, "two-factor-secret").text.replace(" ", "")
        assert qr_code.get_attribute("src").startswith("data:image/svg+xml")
        assert len(secret) == 32

        _enter_code(driver, pyotp.TOTP(secret).now())
        assert len(_recovery_codes(driver)) == 10

        driver.get(f"{host}/profile/summary")
        assert _wait_for(driver, By.ID, "two-factor-status").text == "Enabled"
        assert driver.find_elements(By.ID, "disable-two-factor")
    finally:
        close_driver(driver)


def test_login_with_two_factor_asks_for_the_code():
    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()
        _log_in(driver, host, TWO_FACTOR_EMAIL, TWO_FACTOR_PASSWORD)

        WebDriverWait(driver, 15).until(EC.url_contains("/login/2fa"))
        assert not _is_logged_in(driver)

        _enter_code(driver, pyotp.TOTP(TWO_FACTOR_SECRET).now())
        _wait_until_logged_in(driver)
        assert driver.current_url.rstrip("/") == host.rstrip("/")
    finally:
        close_driver(driver)


def test_wrong_code_keeps_the_user_on_the_second_step():
    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()
        _log_in(driver, host, TWO_FACTOR_EMAIL, TWO_FACTOR_PASSWORD)
        WebDriverWait(driver, 15).until(EC.url_contains("/login/2fa"))

        _enter_code(driver, _wrong_code(TWO_FACTOR_SECRET))

        error = _wait_for(driver, By.ID, "two-factor-login-error")
        assert "Invalid code" in error.text
        assert "/login/2fa" in driver.current_url
        assert not _is_logged_in(driver)
    finally:
        close_driver(driver)


def test_login_with_a_recovery_code():
    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()
        email = _sign_up(driver, host)
        _, recovery_codes = _enable_two_factor(driver, host)
        driver.get(f"{host}/logout")

        _log_in(driver, host, email, NEW_USER_PASSWORD)
        WebDriverWait(driver, 15).until(EC.url_contains("/login/2fa"))
        _enter_code(driver, recovery_codes[0])

        _wait_until_logged_in(driver)
        assert "/login" not in driver.current_url
    finally:
        close_driver(driver)


def test_disable_two_factor_from_the_profile():
    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()
        email = _sign_up(driver, host)
        secret, _ = _enable_two_factor(driver, host)

        driver.get(f"{host}/profile/summary")
        _click_when_settled(driver, By.ID, "disable-two-factor")
        _enter_code(driver, pyotp.TOTP(secret).now())
        WebDriverWait(driver, 15).until(EC.text_to_be_present_in_element((By.ID, "two-factor-status"), "Disabled"))
        assert driver.find_elements(By.ID, "enable-two-factor")

        driver.get(f"{host}/logout")
        _log_in(driver, host, email, NEW_USER_PASSWORD)
        _wait_until_logged_in(driver)
        assert "/login" not in driver.current_url
    finally:
        close_driver(driver)

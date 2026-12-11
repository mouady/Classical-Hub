"""Browser-driven end-to-end tests for zenodo.

Runs against the live app and the selenium grid started by
``docker compose -f docker/docker-compose.dev.yml up``, so it uses the
seeded development database rather than the test database. Run with::

    rosemary test zenodo --e2e

The feature's own route, ``/zenodo``, renders a template whose content
block is empty, so there is nothing on it for a user to see. What is
browsable is the connection check behind ``/zenodo/test``, which the
dataset upload page calls on load, and the Zenodo record link that a
synchronized dataset shows. That is what these tests drive.

The runner and the live app need the same ``ZENODO_API_URL``. Point it at
the isolated Fakenodo API to exercise a successful connection check without
contacting Zenodo or leaving a temporary deposition behind.
"""

import os

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from tests.selenium_support import close_driver, get_host_for_selenium_testing, initialize_driver

pytestmark = pytest.mark.e2e

DEPOSITIONS_PATH = "/api/deposit/depositions"
SANDBOX_API = f"https://sandbox.zenodo.org{DEPOSITIONS_PATH}"

# Seeded datasets are all synchronized, and deposition ids mirror dataset ids.
SEEDED_RECORDS = {"10.1234/dataset1": "1", "10.1234/dataset2": "2"}

FETCH_CONNECTION_CHECK = """
const done = arguments[arguments.length - 1];
fetch('/zenodo/test')
    .then(response => response.json().then(body => done({status: response.status, body: body})))
    .catch(error => done({status: -1, body: String(error)}));
"""


def _connection_check(driver, host):
    """Ask ``/zenodo/test`` from the app origin, the way the upload page does."""
    driver.get(host)
    driver.set_script_timeout(120)
    return driver.execute_async_script(FETCH_CONNECTION_CHECK)


def _record_url(deposition_id):
    api_url = os.getenv("ZENODO_API_URL", SANDBOX_API).rstrip("/")
    return f"{api_url.removesuffix(DEPOSITIONS_PATH)}/records/{deposition_id}"


def test_connection_check_answers_anonymous_callers_with_a_success_flag():
    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()
        result = _connection_check(driver, host)

        # No session is established anywhere in this test.
        assert not driver.find_elements(By.CSS_SELECTOR, 'a[href="/logout"]')
        assert result["status"] == 200

        body = result["body"]
        assert isinstance(body, dict), body
        assert isinstance(body["success"], bool)
        assert "messages" in body
    finally:
        close_driver(driver)


def test_connection_check_failure_names_the_rejected_step_and_response_code():
    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()
        body = _connection_check(driver, host)["body"]

        if body["success"]:
            pytest.skip("Zenodo is reachable here, so there is no failure message to inspect")

        # messages is a list since the service stopped returning a bare
        # string on the creation-failure branch.
        assert isinstance(body["messages"], list)
        joined = " ".join(body["messages"])
        assert "Failed to create test deposition on Zenodo" in joined
        assert "Response code:" in joined
    finally:
        close_driver(driver)


def test_fakenodo_connection_check_leaves_no_temporary_deposition():
    api_url = os.getenv("ZENODO_API_URL", "").rstrip("/")
    if not api_url.endswith(f"/fakenodo{DEPOSITIONS_PATH}"):
        pytest.skip("This scenario requires a development server configured with Fakenodo")

    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()
        driver.get(host)
        result = driver.execute_async_script("""
            const done = arguments[arguments.length - 1];
            const deposits = '/fakenodo/api/deposit/depositions';
            async function getJson(path) {
                const response = await fetch(path);
                if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
                return response.json();
            }
            (async () => {
                const before = await getJson(deposits);
                const check = await getJson('/zenodo/test');
                const after = await getJson(deposits);
                done({before, check, after});
            })().catch(error => done({error: String(error)}));
            """)
        assert "error" not in result, result
        assert result["check"]["success"] is True, result["check"]
        assert result["after"] == result["before"]
    finally:
        close_driver(driver)


def test_synchronized_dataset_links_back_to_its_own_zenodo_record():
    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()

        for doi, deposition_id in SEEDED_RECORDS.items():
            driver.get(f"{host}/doi/{doi}/")

            expected = _record_url(deposition_id)
            link = WebDriverWait(driver, 15).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, f'a[href="{expected}"]')),
            )

            assert link.text.strip() == expected
            assert link.get_attribute("target") == "_blank"
            # The page must not advertise a record belonging to another dataset.
            for other_id in set(SEEDED_RECORDS.values()) - {deposition_id}:
                assert not driver.find_elements(By.CSS_SELECTOR, f'a[href="{_record_url(other_id)}"]')
    finally:
        close_driver(driver)


def test_dataset_page_labels_the_zenodo_record_row():
    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()
        doi, deposition_id = next(iter(SEEDED_RECORDS.items()))
        driver.get(f"{host}/doi/{doi}/")

        link = WebDriverWait(driver, 15).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, f'a[href="{_record_url(deposition_id)}"]')),
        )
        row = link.find_element(By.XPATH, "ancestor::div[contains(@class, 'row')][1]")

        assert "zenodo record" in row.text.casefold()
    finally:
        close_driver(driver)

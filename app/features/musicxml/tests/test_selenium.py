"""Browser-driven end-to-end tests for ClassicalHub MusicXML scores.

Runs against the live app and the selenium grid started by
``docker compose -f docker/docker-compose.dev.yml up``, using the seeded
classical MusicXML catalog. Run with::

    rosemary test musicxml --e2e
"""

from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait

from tests.seeded_datasets import MOZART_TITLE, MUSICXML_DATASETS
from tests.selenium_support import close_driver, get_host_for_selenium_testing, initialize_driver

pytestmark = pytest.mark.e2e

SEEDED_MUSICXML_TITLES = set(MUSICXML_DATASETS)
MOZART_DOI = MUSICXML_DATASETS[MOZART_TITLE]
MOZART_COMPOSER = "Wolfgang Amadeus Mozart"
MOZART_FILES = {
    "mozart_eine_kleine_nachtmusik_k525.musicxml",
    "mozart_twinkle_theme_k265.musicxml",
}


def test_homepage_displays_classical_musicxml_catalog():
    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()
        driver.get(f"{host}/")

        hero = WebDriverWait(driver, 15).until(EC.presence_of_element_located((By.CSS_SELECTOR, "h1.ch-hero-title")))
        assert "ClassicalHub" in hero.text

        cards = driver.find_elements(By.CSS_SELECTOR, ".ch-dataset-card")
        assert cards
        page_text = driver.find_element(By.TAG_NAME, "body").text
        assert "MusicXML" in page_text
        assert any(title in page_text for title in SEEDED_MUSICXML_TITLES)
    finally:
        close_driver(driver)


def test_explore_filters_catalog_by_musicxml_dataset_type():
    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()
        driver.get(f"{host}/explore")
        WebDriverWait(driver, 15).until(EC.presence_of_element_located((By.ID, "dataset_type")))

        Select(driver.find_element(By.ID, "dataset_type")).select_by_value("musicxml")

        WebDriverWait(driver, 20).until(
            EC.text_to_be_present_in_element((By.ID, "results_number"), f"{len(SEEDED_MUSICXML_TITLES)} datasets found")
        )
        cards = driver.find_elements(By.CSS_SELECTOR, "#results > div")
        titles = {card.find_element(By.CSS_SELECTOR, "h3 a").text.strip() for card in cards}
        assert titles == SEEDED_MUSICXML_TITLES
    finally:
        close_driver(driver)


def test_musicxml_dataset_page_displays_scores_metadata_and_preview():
    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()
        driver.get(f"{host}/doi/{MOZART_DOI}/")

        heading = WebDriverWait(driver, 15).until(EC.presence_of_element_located((By.CSS_SELECTOR, "h1")))
        assert heading.text.strip() == MOZART_TITLE

        body_text = driver.find_element(By.TAG_NAME, "body").text
        assert "MusicXML scores" in body_text
        assert MOZART_COMPOSER in body_text
        for filename in MOZART_FILES:
            assert filename in body_text

        WebDriverWait(driver, 15).until(EC.visibility_of_element_located((By.CSS_SELECTOR, "#osmd-container svg")))

        check_button = driver.find_element(By.XPATH, "//button[contains(normalize-space(), 'Check XSD')]")
        check_button.click()
        WebDriverWait(driver, 15).until(
            EC.text_to_be_present_in_element((By.CSS_SELECTOR, "[id^='check_score_']"), "Valid MusicXML 4.0")
        )

        view_button = driver.find_element(By.XPATH, "//button[contains(normalize-space(), 'View XML')]")
        view_button.click()
        WebDriverWait(driver, 15).until(EC.visibility_of_element_located((By.ID, "fileContent")))
        assert "<score-partwise" in driver.find_element(By.ID, "fileContent").text
    finally:
        close_driver(driver)


def test_musicxml_zip_import_reports_valid_invalid_and_ignored_files(tmp_path):
    score = Path(__file__).resolve().parents[1] / "musicxml_examples" / "bach_minuet_g_major.musicxml"
    valid_name = f"selenium-{uuid4().hex}.musicxml"
    archive_path = tmp_path / "scores.zip"
    with ZipFile(archive_path, "w") as archive:
        archive.write(score, valid_name)
        archive.writestr("invalid.musicxml", "<invalid/>")
        archive.writestr("notes.txt", "Example notes")

    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()
        wait = WebDriverWait(driver, 15)
        driver.get(f"{host}/login")
        driver.find_element(By.NAME, "email").send_keys("user1@example.com")
        driver.find_element(By.NAME, "password").send_keys("1234")
        driver.find_element(By.ID, "submit").click()
        wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, 'a[href="/logout"]')))

        driver.get(f"{host}/musicxml/upload")
        driver.find_element(By.ID, "import_zip_file").send_keys(str(archive_path))
        driver.find_element(By.ID, "import_zip_button").send_keys(Keys.ENTER)
        report = wait.until(EC.visibility_of_element_located((By.ID, "import_report")))
        entry = wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, "#file-list > li")))
        try:
            assert report.find_element(By.CSS_SELECTOR, ".text-success + ul").text == valid_name
            rejected = report.find_element(By.CSS_SELECTOR, ".text-danger + ul").text
            assert "invalid.musicxml:" in rejected
            assert "Unsupported root element" in rejected
            report.find_element(By.TAG_NAME, "summary").send_keys(Keys.ENTER)
            assert "notes.txt" in report.find_element(By.TAG_NAME, "details").text
            assert entry.find_element(By.TAG_NAME, "h4").text == valid_name
        finally:
            entry.find_element(By.CSS_SELECTOR, ".remove-button").send_keys(Keys.ENTER)
            wait.until(EC.staleness_of(entry))
    finally:
        close_driver(driver)


def test_musicxml_upload_route_redirects_and_configures_musicxml_dropzone():
    driver = initialize_driver()
    try:
        host = get_host_for_selenium_testing()
        driver.get(f"{host}/login")
        driver.find_element(By.NAME, "email").send_keys("user1@example.com")
        driver.find_element(By.NAME, "password").send_keys("1234")
        driver.find_element(By.ID, "submit").click()
        WebDriverWait(driver, 15).until(EC.presence_of_element_located((By.CSS_SELECTOR, 'a[href="/logout"]')))

        driver.get(f"{host}/musicxml/upload")
        WebDriverWait(driver, 15).until(EC.presence_of_element_located((By.NAME, "title")))
        assert "type=musicxml" in driver.current_url
        page_source = driver.page_source
        assert "MusicXML scores" in page_source
        assert ".musicxml" in page_source
    finally:
        close_driver(driver)

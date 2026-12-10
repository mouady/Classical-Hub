import random
import re

from locust import HttpUser, TaskSet, between, task
from splent_framework.environment.host import get_host_for_locust_testing

FALLBACK_MUSICXML_DOIS = [
    "10.5072/classical.bach.1",
    "10.5072/classical.mozart.2",
    "10.5072/classical.beethoven.3",
]
FALLBACK_SCORE_IDS = [1, 2, 3, 4]
MUSICXML_QUERIES = ["", "bach", "mozart", "beethoven", "classical", "piano"]
SCORE_ID_PATTERN = re.compile(r"/musicxml/score/(\d+)/download")


class MusicXMLBehavior(TaskSet):
    """Read-only load profile for the ClassicalHub MusicXML catalog and score endpoints."""

    def on_start(self):
        self.dois = list(FALLBACK_MUSICXML_DOIS)
        self.score_ids = list(FALLBACK_SCORE_IDS)
        self.discover_scores()

    def discover_scores(self):
        response = self.client.get(
            "/doi/10.5072/classical.mozart.2/",
            name="/doi/[musicxml-doi]/",
        )
        if response.status_code != 200:
            return
        found_ids = [int(match) for match in SCORE_ID_PATTERN.findall(response.text)]
        if found_ids:
            self.score_ids = sorted(set(found_ids))

    @task(4)
    def explore_musicxml_catalog(self):
        payload = {
            "query": random.choice(MUSICXML_QUERIES),
            "dataset_type": "musicxml",
            "sorting": "newest",
        }
        with self.client.post(
            "/explore", json=payload, name="/explore [POST] musicxml", catch_response=True
        ) as response:
            if response.status_code != 200:
                response.failure(f"MusicXML explore failed: {response.status_code}")

    @task(4)
    def view_musicxml_dataset(self):
        doi = random.choice(self.dois)
        with self.client.get(f"/doi/{doi}/", name="/doi/[musicxml-doi]/", catch_response=True) as response:
            if response.status_code != 200:
                response.failure(f"MusicXML dataset page failed: {response.status_code}")

    @task(3)
    def check_musicxml_score(self):
        score_id = random.choice(self.score_ids)
        with self.client.get(
            f"/musicxml/score/{score_id}/check", name="/musicxml/score/[id]/check", catch_response=True
        ) as response:
            if response.status_code != 200:
                response.failure(f"MusicXML score check failed: {response.status_code}")

    @task(3)
    def fetch_raw_musicxml_score(self):
        score_id = random.choice(self.score_ids)
        with self.client.get(
            f"/musicxml/score/{score_id}/raw", name="/musicxml/score/[id]/raw", catch_response=True
        ) as response:
            if response.status_code != 200 or "<score-partwise" not in response.text:
                response.failure(f"MusicXML raw score failed: {response.status_code}")


class MusicXMLUser(HttpUser):
    tasks = [MusicXMLBehavior]
    wait_time = between(1, 3)
    host = get_host_for_locust_testing()

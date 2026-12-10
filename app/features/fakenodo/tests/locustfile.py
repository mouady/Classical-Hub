from locust import HttpUser, between, task
from splent_framework.environment.host import get_host_for_locust_testing

DEPOSITIONS = "/fakenodo/api/deposit/depositions"


class FakenodoUser(HttpUser):
    """Exercise the local mock API with one temporary deposition per task."""

    host = get_host_for_locust_testing()
    wait_time = between(1, 3)

    @task
    def publish_and_read_record(self):
        with self.client.post(
            DEPOSITIONS, json={"metadata": {"title": "Locust test deposition"}}, catch_response=True, timeout=5
        ) as response:
            if response.status_code != 201:
                response.failure("Fakenodo did not create the deposition")
                return
            deposition_id = response.json()["id"]

        path = f"{DEPOSITIONS}/{deposition_id}"
        try:
            with self.client.post(
                f"{path}/files",
                files={"file": ("load.uvl", b"features\n\tRoot\n")},
                name=f"{DEPOSITIONS}/[id]/files",
                catch_response=True,
                timeout=5,
            ) as response:
                if response.status_code != 201:
                    response.failure("Fakenodo did not accept the model file")
                    return

            with self.client.post(
                f"{path}/actions/publish",
                name=f"{DEPOSITIONS}/[id]/actions/publish",
                catch_response=True,
                timeout=5,
            ) as response:
                if response.status_code != 202 or not response.json().get("doi"):
                    response.failure("Fakenodo did not publish the deposition with a DOI")
                    return
                doi = response.json()["doi"]

            with self.client.get(
                f"/fakenodo/records/{deposition_id}", name="/fakenodo/records/[id]", catch_response=True, timeout=5
            ) as response:
                if response.status_code != 200 or response.json().get("doi") != doi:
                    response.failure("Fakenodo did not return the published record")
        finally:
            with self.client.delete(path, name=f"{DEPOSITIONS}/[id]", catch_response=True, timeout=5) as response:
                if response.status_code != 204:
                    response.failure("Fakenodo did not delete the temporary deposition")

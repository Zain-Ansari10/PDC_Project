"""Locust load test: realistic customers browsing, holding and paying.

    locust -f simulator/locustfile.py --host http://127.0.0.1:8000
    # then open http://localhost:8089 and start e.g. 200 users

Every request carries its own request_id; a retried payment reuses the same one.
"""
from __future__ import annotations

import random
import uuid

from locust import HttpUser, between, task


class Customer(HttpUser):
    wait_time = between(0.5, 2.0)

    def on_start(self) -> None:
        self.customer_id = f"locust-{uuid.uuid4().hex[:8]}"

    @task(3)
    def browse(self) -> None:
        self.client.get("/api/shows")
        self.client.get(f"/api/shows/show-{random.randint(1, 3)}/seats", name="/api/shows/[id]/seats")

    @task(2)
    def hold_and_pay(self) -> None:
        show_id = f"show-{random.randint(1, 3)}"
        r = self.client.get(f"/api/shows/{show_id}/seats", name="/api/shows/[id]/seats")
        if r.status_code != 200:
            return
        free = [s["seat_id"] for s in r.json().get("seats", []) if s["state"] == "free"]
        if not free:
            return
        seats = random.sample(free, min(len(free), random.randint(1, 3)))
        r = self.client.post("/api/hold", json={"request_id": uuid.uuid4().hex, "customer_id": self.customer_id,
                                                "show_id": show_id, "seats": seats})
        data = r.json() if r.status_code == 200 else {}
        if not data.get("ok"):
            return
        pay_id = uuid.uuid4().hex
        for _ in range(2):  # a retry reuses the same request_id -> charged once
            r = self.client.post("/api/pay", json={"request_id": pay_id, "customer_id": self.customer_id,
                                                   "hold_id": data["hold_id"]})
            if r.status_code == 200:
                break

    @task(1)
    def abandon_hold(self) -> None:
        """Hold seats and walk away: hold expiry must free them later."""
        show_id = f"show-{random.randint(1, 3)}"
        r = self.client.get(f"/api/shows/{show_id}/seats", name="/api/shows/[id]/seats")
        if r.status_code != 200:
            return
        free = [s["seat_id"] for s in r.json().get("seats", []) if s["state"] == "free"]
        if free:
            self.client.post("/api/hold", json={"request_id": uuid.uuid4().hex, "customer_id": self.customer_id,
                                                "show_id": show_id, "seats": [random.choice(free)]})

"""Đọc kết quả từ API của sản phẩm. Lab không truy cập database trực tiếp."""

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from typing import Any

from cases import Observation, belongs


class ProductError(Exception):
    pass


class Product:
    def __init__(self, url: str, token: str, dataset: str) -> None:
        self.url, self.token, self.dataset = url, token, dataset

    def call(self, method: str, path: str, body: Any = None, **params: Any) -> Any:
        query = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        request = urllib.request.Request(  # noqa: S310
            f"{self.url}/api/v1{path}{'?' + query if query else ''}",
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=300) as response:  # noqa: S310
                return json.load(response)
        except urllib.error.HTTPError as error:
            detail = json.loads(error.read() or b"{}").get("message", "")
            raise ProductError(f"{method} {path}: {error.code} {detail}") from None
        except urllib.error.URLError as error:
            raise ProductError(f"Không kết nối được sản phẩm: {error.reason}") from None

    def pages(self, path: str, **params: Any) -> Iterator[dict[str, Any]]:
        cursor = None
        while True:
            page = self.call("GET", path, dataset=self.dataset, limit=100, cursor=cursor, **params)
            yield from page["items"]
            if not (cursor := page["next_cursor"]):
                return

    def mode(self) -> str | None:
        """Nguồn của dataset theo sản phẩm: aws_live, synthetic, imported..."""
        modes = {item["name"]: item["mode"] for item in self.call("GET", "/datasets")}
        return modes.get(self.dataset)

    def identity(self, arn: str) -> dict[str, Any]:
        found = [item for item in self.pages("/identities", q=arn) if item["arn"] == arn]
        if len(found) != 1:
            raise ProductError("Sản phẩm chưa thấy role của lab. Kiểm tra aws-worker")
        return found[0]

    def trigger_ids(self, alert_id: str) -> set[str]:
        found, offset = set(), 0
        while offset is not None:
            page = self.call("GET", f"/alerts/{alert_id}/events", limit=100, offset=offset)
            # Sự kiện gây cảnh báo luôn đứng trước các sự kiện cùng phiên.
            triggers = [e["event_id"] for e in page["items"] if e["relation"] == "trigger"]
            found.update(triggers)
            offset = page["next_offset"] if len(triggers) == len(page["items"]) else None
        return found

    def observe(self, case_id: str, role_arn: str, restricted: str) -> Observation:
        identity = self.identity(role_arn)["id"]
        role_events = list(self.pages("/events", identity_id=identity))
        events = [event for event in role_events if belongs(event, case_id)]
        ids = {event["event_id"] for event in events}
        rows = list(self.pages("/alerts", identity_id=identity))
        details = [self.call("GET", f"/alerts/{row['id']}") for row in rows]
        mine = [
            alert
            for alert in details
            if alert["event_count"] and ids & self.trigger_ids(alert["id"])
        ]
        return Observation(events, mine, details, role_events, restricted)

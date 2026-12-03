from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass

from .models import AnalysisRecord, ForwardReference


@dataclass(slots=True)
class ForwardLookup:
    reference: ForwardReference | None
    status: str


class ForwardMessageCache:
    """In-memory, group-scoped short-lived forward association cache."""

    def __init__(self, ttl_seconds: int = 180) -> None:
        self.ttl_seconds = max(10, int(ttl_seconds))
        self._items: dict[tuple[str, str], list[ForwardReference]] = defaultdict(list)
        self._expired_senders: dict[tuple[str, str, str], float] = {}

    def set_ttl(self, ttl_seconds: int) -> None:
        self.ttl_seconds = max(10, int(ttl_seconds))
        self.cleanup()

    def add(self, reference: ForwardReference) -> None:
        self.cleanup(reference.received_at)
        key = (reference.platform_id, reference.group_id)
        bucket = self._items[key]
        bucket[:] = [
            item
            for item in bucket
            if not (item.message_id == reference.message_id and item.forward_id == reference.forward_id)
        ]
        bucket.append(reference)
        self._expired_senders.pop((reference.platform_id, reference.group_id, reference.forwarder_id), None)

    def lookup_latest(
        self,
        *,
        platform_id: str,
        group_id: str,
        forwarder_id: str,
        now: float | None = None,
    ) -> ForwardLookup:
        """Return the sender's latest record; never let another sender win."""
        current = time.time() if now is None else now
        key = (platform_id, group_id)
        matches = [item for item in self._items.get(key, []) if item.forwarder_id == forwarder_id]
        if matches:
            latest = max(matches, key=lambda item: item.received_at)
            if current - latest.received_at > self.ttl_seconds:
                self._expired_senders[(platform_id, group_id, forwarder_id)] = latest.received_at
                return ForwardLookup(latest, "expired")
            if latest.processed:
                return ForwardLookup(latest, "processed")
            if latest.processing:
                return ForwardLookup(latest, "processing")
            return ForwardLookup(latest, "ready")
        if (platform_id, group_id, forwarder_id) in self._expired_senders:
            return ForwardLookup(None, "expired")
        return ForwardLookup(None, "missing")

    def claim_latest(
        self,
        *,
        platform_id: str,
        group_id: str,
        forwarder_id: str,
        now: float | None = None,
    ) -> ForwardLookup:
        lookup = self.lookup_latest(
            platform_id=platform_id,
            group_id=group_id,
            forwarder_id=forwarder_id,
            now=now,
        )
        if lookup.status == "ready" and lookup.reference is not None:
            lookup.reference.processing = True
        return lookup

    @staticmethod
    def mark_processed(reference: ForwardReference) -> None:
        reference.processing = False
        reference.processed = True

    @staticmethod
    def mark_failed(reference: ForwardReference) -> None:
        reference.processing = False

    def candidates(
        self,
        *,
        platform_id: str,
        group_id: str,
        forwarder_id: str,
        now: float | None = None,
    ) -> list[ForwardReference]:
        current = time.time() if now is None else now
        self.cleanup(current)
        return [
            item for item in reversed(self._items.get((platform_id, group_id), [])) if item.forwarder_id == forwarder_id
        ]

    def cleanup(self, now: float | None = None) -> None:
        current = time.time() if now is None else now
        cutoff = current - self.ttl_seconds
        empty: list[tuple[str, str]] = []
        for key, bucket in self._items.items():
            retained: list[ForwardReference] = []
            for item in bucket:
                if item.received_at >= cutoff:
                    retained.append(item)
                else:
                    self._expired_senders[(item.platform_id, item.group_id, item.forwarder_id)] = item.received_at
            bucket[:] = retained
            if not bucket:
                empty.append(key)
        for key in empty:
            self._items.pop(key, None)
        tombstone_cutoff = current - max(self.ttl_seconds * 2, 600)
        self._expired_senders = {
            key: received_at for key, received_at in self._expired_senders.items() if received_at >= tombstone_cutoff
        }


class LastAnalysisCache:
    def __init__(self, ttl_seconds: int = 1800) -> None:
        self.ttl_seconds = ttl_seconds
        self._items: dict[tuple[str, str, str], AnalysisRecord] = {}

    def put(self, platform_id: str, group_id: str, user_id: str, record: AnalysisRecord) -> None:
        self._items[(platform_id, group_id, user_id)] = record

    def get(
        self,
        platform_id: str,
        group_id: str,
        user_id: str,
        now: float | None = None,
    ) -> AnalysisRecord | None:
        record = self._items.get((platform_id, group_id, user_id))
        if record is None:
            return None
        current = time.time() if now is None else now
        if current - record.created_at > self.ttl_seconds:
            self._items.pop((platform_id, group_id, user_id), None)
            return None
        return record

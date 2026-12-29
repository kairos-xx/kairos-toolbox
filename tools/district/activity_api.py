# Copyright (c) 2026 Project contributors.
"""Authenticated HTTP query handlers for District Activity."""

from __future__ import annotations

from typing import Final

from fastapi import HTTPException, Request

from .activity_model import ActivityMetric, ActivityQuery
from .activity_store import ActivityRetention, ActivityStore


class ActivityRoutes:
    """Expose bounded Activity sensor queries.

    Attributes:
        interval_ms: Sampling interval in milliseconds.

    """

    interval_ms: Final[int] = 2_000

    def __init__(self, *, store: ActivityStore) -> None:
        """Bind API routes to the durable sensor store.

        Args:
            store: Durable Activity store shared by the routes.

        """
        self._store: ActivityStore = store

    def capabilities(self) -> dict[str, bool | int | dict[str, int]]:
        """Return explicit platform-neutral sensor capabilities.

        Returns:
            Capability flags and the retention window in milliseconds.

        """
        return {
            "network": False,
            "ioOps": True,
            "nettop": False,
            "intervalMs": self.interval_ms,
            "retention": {
                "sampleMs": ActivityRetention.sample_ms,
                "historyMs": ActivityRetention.history_ms,
            },
        }

    def tree(
        self,
        request: Request,
    ) -> dict[
        str,
        int | tuple[dict[str, str | int | list[str] | list[int]], ...],
    ]:
        """Return current processes observed inside the requested window.

        Args:
            request: Incoming HTTP request with tree query parameters.

        Returns:
            Query window and the matching process rows.

        """
        query: ActivityQuery = self._query(request=request)
        return {
            "from": query.from_ms,
            "to": query.to_ms,
            "processes": self._store.tree(
                query=query,
                text=request.query_params.get("q", ""),
            ),
        }

    def series(
        self,
        request: Request,
    ) -> dict[str, str | tuple[dict[str, int], ...]]:
        """Return one bounded process metric series.

        Args:
            request: Incoming HTTP request with series query parameters.

        Returns:
            Series tier, unit, and bounded data points.

        Raises:
            HTTPException: If the key is missing or the metric is unknown.

        """
        key: str = request.query_params.get("key", "")
        if not key:
            raise HTTPException(status_code=400, detail="key is required")
        try:
            metric: ActivityMetric = ActivityMetric(
                request.query_params.get("metric", "memory"),
            )
        except ValueError as error:
            raise HTTPException(
                status_code=400,
                detail="unknown metric",
            ) from error
        return {
            "tier": "sample",
            "unit": self._unit(metric=metric),
            "points": self._store.series(
                key=key,
                metric=metric,
                query=self._query(request=request),
            ),
        }

    def io(
        self,
        session: str,
        request: Request,
    ) -> dict[str, int | tuple[dict[str, str | int], ...]]:
        """Return one owner's paginated timestamped shell output.

        Args:
            session: Owning session identifier.
            request: Incoming HTTP request with paging query parameters.

        Returns:
            Timestamped output rows and the next paging cursor.

        Raises:
            HTTPException: If the paging parameters are not integers.

        """
        try:
            after: int = int(request.query_params.get("after", 0))
            limit: int = int(request.query_params.get("limit", 500))
        except ValueError as error:
            raise HTTPException(
                status_code=400,
                detail="invalid I/O page",
            ) from error
        rows: tuple[dict[str, str | int], ...] = self._store.io(
            session_id=session,
            query=self._query(request=request),
            after=max(0, after),
            limit=max(1, min(limit, 1_000)),
        )
        return {
            "rows": rows,
            "next": int(rows[-1]["seq"]) if rows else max(0, after),
        }

    @staticmethod
    def _unit(*, metric: ActivityMetric) -> str:
        """Return the public unit for a metric.

        Args:
            metric: Metric whose display unit is needed.

        Returns:
            Unit label for the metric.

        """
        return {
            ActivityMetric.cpu: "permille",
            ActivityMetric.memory: "bytes",
            ActivityMetric.disk: "bytes",
            ActivityMetric.network: "unavailable",
        }[metric]

    def _query(self, *, request: Request) -> ActivityQuery:
        """Parse and clamp untrusted query parameters.

        Args:
            request: Incoming HTTP request with range query parameters.

        Returns:
            Bounded query clamped to the retention window.

        Raises:
            HTTPException: If the range is malformed or exceeds retention.

        """
        now: int = self._store.now_ms()
        try:
            from_ms: int = int(
                request.query_params.get(
                    "from",
                    now - ActivityRetention.sample_ms,
                ),
            )
            to_ms: int = int(request.query_params.get("to", now))
            max_points: int = int(request.query_params.get("maxPoints", 600))
        except ValueError as error:
            raise HTTPException(
                status_code=400,
                detail="invalid activity range",
            ) from error
        lower: int = now - ActivityRetention.history_ms
        selected_from: int = max(lower, min(from_ms, now))
        selected_to: int = max(selected_from, min(to_ms, now))
        if selected_to - selected_from > ActivityRetention.history_ms:
            raise HTTPException(
                status_code=400,
                detail="activity range exceeds retention",
            )
        return ActivityQuery(
            from_ms=selected_from,
            to_ms=selected_to,
            max_points=max(1, min(max_points, ActivityRetention.max_points)),
        )

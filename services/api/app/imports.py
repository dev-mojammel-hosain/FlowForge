"""Private import submission boundary (B09).

This is the rule boundary, not an uploader. A submission carries metadata only:
an explicit affirmative decision, a declared size and a supported content type.
No bytes, slices or thumbnails can enter through it, so a preview that stays on
the device cannot leak media here. Receipts land in an in-process development
sink; nothing durable exists until B10/B11 wire storage and parts.

Inference is never implied. A submission records `inference_state` as
"not_requested", and no inference route exists in this service yet.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

ALLOWED_CONTENT_TYPES = frozenset({"video/mp4", "video/webm", "video/quicktime"})
MAX_DECLARED_BYTES = 262_144_000  # 250 MiB ceiling for one sanitized recording.
BUILDER_ROLES = frozenset({"owner", "admin", "builder"})


class SubmissionRejected(Exception):
    """A refused submission with a stable code the UI can show."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


@dataclass(frozen=True)
class SubmissionReceipt:
    id: uuid.UUID
    workspace_id: uuid.UUID
    user_id: uuid.UUID
    filename: str
    size_bytes: int
    duration_ms: int | None
    content_type: str
    received_at: datetime
    inference_state: str = "not_requested"


@dataclass
class DevSink:
    """In-process receipt sink. Metadata only, process-scoped, never durable."""

    _items: list[SubmissionReceipt] = field(default_factory=list)

    def record(
        self,
        *,
        workspace_id: uuid.UUID,
        user_id: uuid.UUID,
        filename: str,
        size_bytes: int,
        duration_ms: int | None,
        content_type: str,
    ) -> SubmissionReceipt:
        receipt = SubmissionReceipt(
            id=uuid.uuid4(),
            workspace_id=workspace_id,
            user_id=user_id,
            filename=filename,
            size_bytes=size_bytes,
            duration_ms=duration_ms,
            content_type=content_type,
            received_at=datetime.now(timezone.utc),
        )
        self._items.append(receipt)
        return receipt

    def items(self) -> tuple[SubmissionReceipt, ...]:
        return tuple(self._items)

    def clear(self) -> None:
        self._items.clear()

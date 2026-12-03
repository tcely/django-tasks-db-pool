from typing import TypedDict
from uuid import UUID

from .tags import UUIDTag, WireType, wire_tag


class UUIDPayload(TypedDict):
    type: UUIDTag
    value: str


def pack(value: UUID) -> UUIDPayload:
    return {
        'type': wire_tag(WireType.UUID),
        'value': str(value),
    }


def unpack(payload: UUIDPayload) -> UUID:
    if payload['type'] != wire_tag(WireType.UUID):
        raise ValueError(f'Unsupported UUID payload type: {payload["type"]!r}')

    return UUID(payload['value'])

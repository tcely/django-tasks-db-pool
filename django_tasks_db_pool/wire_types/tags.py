from __future__ import annotations

from enum import StrEnum
from typing import Literal, cast


class WireType(StrEnum):
    DATETIME_ISO_ZONE = 'datetime-iso-zone'
    MAP = 'map'
    TIMEDELTA_F64_RATIO = 'timedelta-f64-ratio'
    TUPLE = 'tuple'
    UUID = 'uuid'


type DatetimeTag = Literal[WireType.DATETIME_ISO_ZONE]
type MapTag = Literal[WireType.MAP]
type TimedeltaTag = Literal[WireType.TIMEDELTA_F64_RATIO]
type TupleTag = Literal[WireType.TUPLE]
type UUIDTag = Literal[WireType.UUID]

type WireTag = DatetimeTag | MapTag | TimedeltaTag | TupleTag | UUIDTag


def wire_tag[TagT: WireTag](tag: TagT) -> TagT:
    return cast(TagT, tag.value)

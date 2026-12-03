from __future__ import annotations

from datetime import datetime, timedelta
from enum import Enum
from math import isfinite
from typing import cast
from uuid import UUID

from .datetime import DatetimePayload
from .datetime import pack as pack_datetime
from .datetime import unpack as unpack_datetime
from .tags import WireType, wire_tag
from .timedelta import TimedeltaPayload
from .timedelta import pack as pack_timedelta
from .timedelta import unpack as unpack_timedelta
from .uuid import UUIDPayload
from .uuid import pack as pack_uuid
from .uuid import unpack as unpack_uuid

type WireScalar = bool | int | float | str | None
type WireValue = WireScalar | list[WireValue] | dict[str, WireValue]


def pack_value(value: object) -> WireValue:
    if isinstance(value, Enum):
        return pack_value(value.value)

    if value is None or isinstance(value, (bool, int, str)):
        return value

    if isinstance(value, float):
        if not isfinite(value):
            raise TypeError('NaN and infinity are not supported in wire values')
        return value

    if isinstance(value, UUID):
        return cast(WireValue, pack_uuid(value))

    # Check datetime before other date/time types if those codecs are added.
    if isinstance(value, datetime):
        return cast(WireValue, pack_datetime(value))

    if isinstance(value, timedelta):
        return cast(WireValue, pack_timedelta(value))

    if isinstance(value, list):
        return [pack_value(item) for item in value]

    if isinstance(value, tuple):
        return {
            'type': wire_tag(WireType.TUPLE),
            'items': [pack_value(item) for item in value],
        }

    if isinstance(value, dict):
        items: list[WireValue] = []
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError(f'Wire mapping keys must be strings, got {type(key).__name__}')
            pair: list[WireValue] = [key, pack_value(item)]
            items.append(pair)

        return {
            'type': wire_tag(WireType.MAP),
            'items': items,
        }

    raise TypeError(f'Unsupported wire value type: {type(value).__qualname__}')


def unpack_value(value: WireValue) -> object:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value

    if isinstance(value, list):
        return [unpack_value(item) for item in value]

    tag = value.get('type')

    if tag == wire_tag(WireType.UUID):
        return unpack_uuid(cast(UUIDPayload, value))

    if tag == wire_tag(WireType.DATETIME_ISO_ZONE):
        return unpack_datetime(cast(DatetimePayload, value))

    if tag == wire_tag(WireType.TIMEDELTA_F64_RATIO):
        return unpack_timedelta(cast(TimedeltaPayload, value))

    if tag == wire_tag(WireType.MAP):
        items = value.get('items')
        if not isinstance(items, list):
            raise ValueError('Map payload must contain an items list')

        result: dict[str, object] = {}
        for pair in items:
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError('Each map item must be a two-element list')

            key, item = pair
            if not isinstance(key, str):
                raise TypeError('Wire mapping keys must be strings')

            result[key] = unpack_value(item)

        return result

    if tag == wire_tag(WireType.TUPLE):
        items = value.get('items')
        if not isinstance(items, list):
            raise ValueError('Tuple payload must contain an items list')
        return tuple(unpack_value(item) for item in items)

    raise ValueError(f'Unknown wire type: {tag!r}')

from datetime import datetime
from typing import TypedDict
from zoneinfo import ZoneInfo

from .tags import DatetimeTag, WireType, wire_tag


class DatetimePayload(TypedDict):
    type: DatetimeTag
    value: str
    zone_key: str
    fold: int


def pack(value: datetime) -> DatetimePayload:
    zone_key = ''
    if isinstance(value.tzinfo, ZoneInfo):
        zone_key = value.tzinfo.key

    return {
        'type': wire_tag(WireType.DATETIME_ISO_ZONE),
        'value': value.isoformat(),
        'zone_key': zone_key,
        'fold': value.fold,
    }


def unpack(payload: DatetimePayload) -> datetime:
    if payload['type'] != wire_tag(WireType.DATETIME_ISO_ZONE):
        raise ValueError(f'Unsupported datetime payload type: {payload["type"]!r}')

    fold = payload['fold']
    if fold not in (0, 1):
        raise ValueError(f'Invalid datetime fold value: {fold}')

    value = datetime.fromisoformat(payload['value'])
    if payload['zone_key']:
        value = value.replace(
            tzinfo=ZoneInfo(payload['zone_key']),
            fold=fold,
        )
    else:
        value = value.replace(fold=fold)

    return value

from datetime import timedelta
from typing import TypedDict

from .tags import TimedeltaTag, WireType, wire_tag


class TimedeltaPayload(TypedDict):
    type: TimedeltaTag
    whole_seconds: str
    fraction_numerator: str
    fraction_denominator: str


def pack(value: timedelta) -> TimedeltaPayload:
    total_seconds = value.total_seconds()
    whole_seconds = int(total_seconds)
    fractional_seconds = total_seconds - whole_seconds
    numerator, denominator = fractional_seconds.as_integer_ratio()

    return {
        'type': wire_tag(WireType.TIMEDELTA_F64_RATIO),
        'whole_seconds': str(whole_seconds),
        'fraction_numerator': str(numerator),
        'fraction_denominator': str(denominator),
    }


def unpack(payload: TimedeltaPayload) -> timedelta:
    if payload['type'] != wire_tag(WireType.TIMEDELTA_F64_RATIO):
        raise ValueError(f'Unsupported timedelta payload type: {payload["type"]!r}')

    whole_seconds, numerator, denominator = map(
        int,
        (
            payload['whole_seconds'],
            payload['fraction_numerator'],
            payload['fraction_denominator'],
        ),
    )

    if denominator == 0:
        raise ValueError('Fraction denominator cannot be zero')

    return timedelta(seconds=whole_seconds + (numerator / denominator))

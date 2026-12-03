from datetime import UTC, datetime, timedelta
from enum import Enum, StrEnum
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest

from django_tasks_db_pool.wire_types import (
    WireType,
    pack_datetime,
    pack_timedelta,
    pack_uuid,
    pack_value,
    unpack_datetime,
    unpack_timedelta,
    unpack_uuid,
    unpack_value,
    wire_tag,
)


class TaskStatus(Enum):
    READY = 'ready'


class StatusKey(StrEnum):
    READY = 'ready'


def assert_plain_wire_value(value: object) -> None:
    assert not isinstance(value, Enum)

    if value is None or value.__class__ in (bool, int, float, str):
        return

    if isinstance(value, list):
        assert value.__class__ is list
        for item in value:
            assert_plain_wire_value(item)
        return

    if isinstance(value, dict):
        assert value.__class__ is dict
        for key, item in value.items():
            assert key.__class__ is str
            assert_plain_wire_value(item)
        return

    raise AssertionError(f'Non-plain wire value: {type(value).__qualname__}')


def test_wire_tag_returns_builtin_string() -> None:
    tag = WireType.UUID.value

    assert tag == 'uuid'
    assert tag.__class__ is str


def test_uuid_round_trip() -> None:
    value = UUID('12345678-1234-5678-1234-567812345678')

    payload = pack_uuid(value)

    assert payload['type'] == wire_tag(WireType.UUID)
    assert payload['type'].__class__ is str
    assert payload['value'] == str(value)
    assert unpack_uuid(payload) == value


def test_datetime_round_trip_with_zoneinfo_fold() -> None:
    try:
        zone = ZoneInfo('America/New_York')
    except ZoneInfoNotFoundError:
        pytest.skip('America/New_York timezone data is unavailable')

    value = datetime(2024, 11, 3, 1, 30, tzinfo=zone, fold=1)

    payload = pack_datetime(value)
    restored = unpack_datetime(payload)

    assert payload['type'] == wire_tag(WireType.DATETIME_ISO_ZONE)
    assert payload['type'].__class__ is str
    assert payload['zone_key'] == 'America/New_York'
    assert payload['fold'] == 1
    assert restored.isoformat() == value.isoformat()
    assert restored.fold == 1
    assert restored.utcoffset() == value.utcoffset()
    assert isinstance(restored.tzinfo, ZoneInfo)
    assert restored.tzinfo.key == 'America/New_York'


def test_naive_datetime_round_trip_preserves_fold() -> None:
    value = datetime(2024, 1, 2, 3, 4, 5, fold=1)

    payload = pack_datetime(value)
    restored = unpack_datetime(payload)

    assert payload['zone_key'] == ''
    assert restored == value
    assert restored.tzinfo is None
    assert restored.fold == 1


def test_datetime_unpack_rejects_invalid_fold() -> None:
    payload = pack_datetime(datetime(2024, 1, 2))
    payload['fold'] = 2

    with pytest.raises(ValueError, match='Invalid datetime fold'):
        unpack_datetime(payload)


@pytest.mark.parametrize(
    'value',
    [
        timedelta(0),
        timedelta(days=3, seconds=12, microseconds=345678),
        timedelta(days=-2, seconds=3, microseconds=4),
        timedelta(microseconds=-1),
    ],
)  # type: ignore[untyped-decorator]
def test_timedelta_round_trip(value: timedelta) -> None:
    payload = pack_timedelta(value)

    assert payload['type'] == wire_tag(WireType.TIMEDELTA_F64_RATIO)
    assert payload['type'].__class__ is str
    assert all(
        isinstance(payload[key], str)
        for key in (
            'whole_seconds',
            'fraction_numerator',
            'fraction_denominator',
        )
    )
    assert unpack_timedelta(payload) == value


def test_timedelta_unpack_rejects_zero_denominator() -> None:
    payload = pack_timedelta(timedelta(seconds=1))
    payload['fraction_denominator'] = '0'

    with pytest.raises(ValueError, match='denominator'):
        unpack_timedelta(payload)


def test_nested_values_round_trip_as_plain_wire_data() -> None:
    task_id = UUID('12345678-1234-5678-1234-567812345678')
    timestamp = datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC)
    duration = timedelta(days=-2, seconds=3, microseconds=4)
    value = {
        'status': TaskStatus.READY,
        'items': [
            task_id,
            (timestamp, duration),
            {'enabled': True, 'count': 3},
        ],
    }

    packed = pack_value(value)

    assert_plain_wire_value(packed)
    assert unpack_value(packed) == {
        'status': 'ready',
        'items': [
            task_id,
            (timestamp, duration),
            {'enabled': True, 'count': 3},
        ],
    }


@pytest.mark.parametrize('value', [float('nan'), float('inf'), -float('inf')])  # type: ignore[untyped-decorator]
def test_pack_value_rejects_non_finite_floats(value: float) -> None:
    with pytest.raises(TypeError, match='NaN and infinity'):
        pack_value(value)


def test_pack_value_rejects_non_string_mapping_keys() -> None:
    with pytest.raises(TypeError, match='mapping keys must be strings'):
        pack_value({1: 'value'})


def test_pack_value_rejects_str_enum_mapping_keys() -> None:
    with pytest.raises(TypeError, match='mapping keys must be strings'):
        pack_value({StatusKey.READY: 'value'})


def test_pack_value_rejects_unsupported_objects() -> None:
    with pytest.raises(TypeError, match='Unsupported wire value type'):
        pack_value(object())

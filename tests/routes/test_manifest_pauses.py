"""
export_manifest.json "delays_seconds": extension versions up to 2.6.0 wrote milliseconds (5000 for 5 s).
RAT reads both and the methods record always says seconds.
"""
import io
import json
import zipfile

from app.utils.extension import collection_of_upload, describe_collection


def _zip(collection):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('export_manifest.json', json.dumps({'collection': collection}))
    return zipfile.ZipFile(buf)


def test_old_exports_in_milliseconds_are_read_as_seconds():
    c = collection_of_upload(_zip({'delays_seconds': {'min': 5000, 'max': 15000}, 'real_clicks': True}))
    assert c['delays_seconds'] == {'min': 5, 'max': 15}
    assert c['real_clicks'] is True


def test_new_exports_in_seconds_stay_as_they_are():
    c = collection_of_upload(_zip({'delays_seconds': {'min': 5, 'max': 15}}))
    assert c['delays_seconds'] == {'min': 5, 'max': 15}
    assert collection_of_upload(_zip({'delays_seconds': None}))['delays_seconds'] is None


def test_methods_record_says_seconds():
    assert 'pauses of 5-15 s between result pages' in describe_collection({'delays_seconds': {'min': 5, 'max': 15}})
    # settings saved before the fix
    assert 'pauses of 5-15 s between result pages' in describe_collection({'delays_seconds': {'min': 5000, 'max': 15000}})
    assert 'pauses of 2.5-10 s' in describe_collection({'delays_seconds': {'min': 2.5, 'max': 10}})


def test_repeat_runs_say_when_they_started():
    """Extension 2.10.0: planned and actual start of a repeat run, and who started it, in the methods record."""
    from app.utils.extension import describe_collection
    run = {'number': 3, 'planned_start': '2026-12-09T08:00:00.000Z', 'started_at': '2026-12-09T09:05:00.000Z',
           'started_by': 'user'}
    text = describe_collection({'run': run})
    assert text.startswith('repeat run 3, started 2026-12-09 09:05 UTC (planned 08:00 UTC, 65 min late) by the researcher')
    on_time = describe_collection({'run': dict(run, started_at='2026-12-09T08:00:20.000Z', started_by='schedule')})
    assert 'started 2026-12-09 08:00 UTC (planned 08:00 UTC) by the schedule' in on_time
    assert 'repeat run' not in describe_collection({'run': None})

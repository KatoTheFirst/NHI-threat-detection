import copy
import logging
import threading
import uuid

import pytest
from sqlalchemy import delete, func, select

from app.db.models import CollectionJob, Dataset, DataStatus, JobStatus, RawEvent
from app.db.session import build_session_factory
from app.ingestion import ingest_raw_events
from app.repository import create_dataset

SOURCE = "synthetic_fixture"


def counts(job: CollectionJob) -> tuple[int, ...]:
    """(received, inserted, duplicate, conflict, rejected)"""
    return (
        job.received_count,
        job.inserted_count,
        job.duplicate_count,
        job.conflict_count,
        job.rejected_count,
    )


def stored(session, dataset) -> list[RawEvent]:
    query = select(RawEvent).where(RawEvent.dataset_id == dataset.id).order_by(RawEvent.occurred_at)
    return list(session.scalars(query))


def test_ingest_keeps_time_source_and_provenance(session, dataset, synthetic):
    job = ingest_raw_events(session, dataset, SOURCE, synthetic["events"])

    assert counts(job) == (2, 2, 0, 0, 0)
    assert job.status is JobStatus.SUCCEEDED
    event = stored(session, dataset)[0]
    assert event.source == SOURCE
    assert event.source_ref.endswith("#1")
    assert event.collection_job_id == job.id
    assert event.received_at > event.occurred_at


def test_replay_and_repeats_within_a_batch_are_not_stored_twice(session, dataset, synthetic):
    events = synthetic["events"]
    assert counts(ingest_raw_events(session, dataset, SOURCE, [*events, events[0]])) == (
        3,
        2,
        1,
        0,
        0,
    )

    replay = copy.deepcopy(events)
    replay[0]["source_ref"] = "another-file#1"  # nguồn giao lại cùng sự kiện ở tệp khác
    replay[0]["occurred_at"] = "2026-01-15T15:00:00+07:00"  # cùng thời điểm, khác múi giờ
    assert counts(ingest_raw_events(session, dataset, SOURCE, replay)) == (2, 0, 2, 0, 0)
    assert len(stored(session, dataset)) == 2


def test_same_event_id_is_allowed_in_another_account_or_dataset(session, dataset, synthetic):
    event = synthetic["events"][0]
    other_account = copy.deepcopy(event)
    other_account["account_id"] = "444455556666"
    other_account["payload"]["recipientAccountId"] = "444455556666"
    assert counts(ingest_raw_events(session, dataset, SOURCE, [event, other_account]))[1] == 2

    unknown = create_dataset(session, "unverified", DataStatus.UNKNOWN)
    assert counts(ingest_raw_events(session, unknown, SOURCE, [event]))[1] == 1


def test_same_key_with_different_content_is_reported_as_conflict(session, dataset, synthetic):
    event = synthetic["events"][0]
    changed = copy.deepcopy(event)
    changed["payload"]["eventName"] = "PutObject"

    job = ingest_raw_events(session, dataset, SOURCE, [event, changed])

    assert counts(job) == (2, 1, 0, 1, 0)
    assert job.status is JobStatus.PARTIAL
    assert stored(session, dataset)[0].payload["eventName"] == "GetObject"


def bad(**changes):
    def apply(event):
        event.update(changes)
        return event

    return apply


def bad_payload(**changes):
    def apply(event):
        event["payload"].update(changes)
        return event

    return apply


@pytest.mark.parametrize(
    "corrupt",
    [
        bad(account_id="123"),
        bad(account_id="111122223333\n"),
        bad(event_id="not-a-guid"),
        bad(occurred_at="2026-01-15T08:00:00"),  # thiếu múi giờ
        bad(occurred_at="invalid"),
        bad(source_ref="  "),
        bad(source_ref="a\x00b"),
        bad(payload=["not", "an", "object"]),
        bad(unexpected="field"),
        bad_payload(eventID="00000000-0000-4000-8000-0000000000ff"),
        bad_payload(recipientAccountId="444455556666"),
        bad_payload(note="a\x00b"),
        bad_payload(note=float("nan")),
        bad_payload(note="\ud800"),
        bad_payload(note="x" * (1024 * 1024)),
        lambda event: {key: value for key, value in event.items() if key != "event_id"},
        lambda event: None,
    ],
)
def test_invalid_record_is_counted_and_does_not_block_the_batch(
    session, dataset, synthetic, corrupt
):
    good, other = synthetic["events"]
    job = ingest_raw_events(session, dataset, SOURCE, [corrupt(other), good])
    assert counts(job) == (2, 1, 0, 0, 1)
    assert job.status is JobStatus.PARTIAL


def test_literal_backslash_u0000_text_is_accepted(session, dataset, synthetic):
    event = bad_payload(note="\\u0000")(synthetic["events"][0])
    assert counts(ingest_raw_events(session, dataset, SOURCE, [event])) == (1, 1, 0, 0, 0)


def test_rejected_values_are_not_logged(session, dataset, synthetic, caplog):
    event = bad(account_id="SENSITIVE-VALUE", **{"SENSITIVE-KEY": 1})(synthetic["events"][0])
    with caplog.at_level(logging.INFO):
        ingest_raw_events(session, dataset, SOURCE, [event])
    assert "raw event rejected" in caplog.text
    assert "SENSITIVE" not in "".join(str(vars(record)) for record in caplog.records)


def test_concurrent_ingestion_stores_one_copy(engine, synthetic):
    """Hai transaction thật cùng ghi một lô. Dữ liệu được commit rồi dọn."""
    factory = build_session_factory(engine)
    with factory.begin() as session:
        dataset = create_dataset(session, f"concurrent-{uuid.uuid4()}", DataStatus.SYNTHETIC)
    barrier = threading.Barrier(2)
    results, errors = [], []

    def worker():
        try:
            with factory.begin() as session:
                barrier.wait(timeout=10)
                results.append(
                    counts(ingest_raw_events(session, dataset, SOURCE, synthetic["events"]))
                )
        except Exception as error:
            errors.append(error)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
        assert errors == []
        assert sorted(results) == [(2, 0, 2, 0, 0), (2, 2, 0, 0, 0)]
        with factory() as session:
            assert (
                session.scalar(select(func.count()).where(RawEvent.dataset_id == dataset.id)) == 2
            )
    finally:
        with factory.begin() as session:
            for model in (RawEvent, CollectionJob):
                session.execute(delete(model).where(model.dataset_id == dataset.id))
            session.execute(delete(Dataset).where(Dataset.id == dataset.id))

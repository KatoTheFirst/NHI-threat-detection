"""So sánh ba phương án trên cùng bộ kịch bản, dùng đúng pipeline của sản phẩm.

A: chỉ luật nghiệp vụ. B: chỉ hành vi. C: toàn bộ Detection Engine.
Cả ba nhận cùng sự kiện, cùng hồ sơ, cùng baseline và cùng cách gom cảnh báo; chỉ khác tập tín hiệu
được dùng. Nhãn đọc từ ground_truth.json, chỉ dùng để tính chỉ số sau khi đã có kết quả.
"""

import argparse
import hashlib
import json
import logging
import multiprocessing
import os
import sys
import tempfile
import time
import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from metrics import confusion, scores
from scenarios import FIRST_DAY, LEARNING_DAYS, Instance, build, policies, profile

HERE = Path(__file__).parent
TRUTH = HERE / "ground_truth.json"
SCOPE = {"ActionOutsideBusinessScope", "ResourceOutsideBusinessScope"}
BEHAVIOR = {"NewAPI", "NewResource", "NewSource", "NewClient", "UnusualRequestFrequency"}
VARIANTS = ("A", "B", "C")
NOT_ACTIVITY = {"insufficient_evidence", "configuration_exposure"}
ACTIONABLE = {"critical", "high", "medium"}


def evaluate_shard(job: tuple[int, list[tuple[str, int]]]) -> dict[str, Any]:
    """Một tiến trình, một database tạm, một nhóm thực thể."""
    from alembic import command
    from alembic.config import Config
    from app.analysis import baselines, profiles
    from app.analysis.baselines import LearningInput
    from app.analysis.profiles import ProfileInput
    from app.analysis.service import analyze_dataset
    from app.bootstrap import ensure_database
    from app.cloudtrail.collector import import_files
    from app.cloudtrail.normalizer import NORMALIZER_VERSION
    from app.core.config import Settings
    from app.db.models import CollectionJob, DataStatus, IamPolicySnapshot, Identity
    from app.db.session import build_engine, build_session_factory
    from app.detection.engine import DetectionEngine
    from app.main import ALEMBIC_INI
    from app.repository import DatasetRepository, create_dataset
    from app.schemas import sha256_json

    class Variant(DetectionEngine):
        """Engine của sản phẩm với một tập tín hiệu bị giới hạn."""

        rules: set[str] | None = None

        def _signals(self):
            found = super()._signals()
            return found if self.rules is None else [s for s in found if s.rule in self.rules]

        def _permission_changes(self):
            return super()._permission_changes() if self.rules is None else []

    number, members = job
    settings = Settings().model_copy(
        update={"app_mode": "live", "postgres_db": f"nhi_eval_{uuid.uuid4().hex}"}
    )
    ensure_database(settings)
    config = Config(ALEMBIC_INI)
    config.attributes["database_url"] = settings.database_url
    command.upgrade(config, "head")
    engine = build_engine(settings.database_url)
    items = [build(*member) for member in members]
    timing: dict[str, float] = {}
    try:
        with (
            build_session_factory(engine)() as session,
            tempfile.TemporaryDirectory() as folder,
        ):
            dataset = create_dataset(session, "evaluation", DataStatus.SYNTHETIC)
            session.commit()
            repository = DatasetRepository(session, dataset.id)

            def load(name: str, records: list[dict]) -> None:
                path = Path(folder) / f"{name}.json"
                path.write_text(json.dumps({"Records": records}), encoding="utf-8")
                result = import_files(session, dataset, [path])
                if result.inserted_count != len(records):
                    raise RuntimeError(f"{name}: {result.inserted_count}/{len(records)} inserted")

            # 1. Chỉ giai đoạn học. Dữ liệu kiểm thử chưa tồn tại khi baseline được dựng.
            load("training", [record for one in items for record in one.training])
            identities: dict[str, uuid.UUID] = {}
            # Một lần chụp cho mọi role, như inventory thật: sản phẩm chỉ xét lần chụp mới nhất.
            inventory = repository.add(CollectionJob(source="synthetic_inventory"))
            for one in items:
                identity = repository.get_or_create_identity(
                    one.arn.split(":")[4], one.arn, one.role_id, one.role
                )
                identities[one.role] = identity.id
                if data := profile(one):
                    draft = profiles.create_draft(
                        repository, identity, ProfileInput.model_validate(data)
                    )
                    if one.scenario != "I02":
                        profiles.approve(session, draft, 1, "evaluation")
                        draft.approved_at = one.start
                for kind, document in policies(one):
                    repository.add(
                        IamPolicySnapshot(
                            identity_id=identity.id,
                            collection_job_id=inventory.id,
                            policy_type=kind,
                            policy_name=f"evaluation-{kind}",
                            document=document,
                            document_sha256=sha256_json(document),
                            observed_at=FIRST_DAY,
                        )
                    )
            session.commit()
            analyze_dataset(session, dataset, NORMALIZER_VERSION)
            for one in items:
                if not one.training:
                    continue
                window = LearningInput(
                    window_start=one.start,
                    window_end=one.start + timedelta(days=LEARNING_DAYS),
                    coverage_confirmed=True,
                )
                identity = session.get_one(Identity, identities[one.role])
                for draft in baselines.build(repository, identity, window, NORMALIZER_VERSION):
                    baselines.approve(repository, draft, "evaluation", NORMALIZER_VERSION)
            session.commit()

            # 2. Ngày kiểm thử.
            tests = [record for one in items for record in one.test]
            load("test", tests)
            started = time.perf_counter()
            DetectionEngine(session, dataset).run()
            timing["detection_seconds"] = time.perf_counter() - started
            timing["events"] = sum(len(one.training) + len(one.test) for one in items)
            timing["test_events"] = len(tests)

            # 3. Ba phương án trên cùng tín hiệu đã lưu.
            predicted: dict[str, dict[str, list[dict[str, Any]]]] = {}
            for name, rules in (("A", SCOPE), ("B", BEHAVIOR), ("C", None)):
                variant = Variant(session, dataset)
                variant.rules = rules
                predicted[name] = _by_event(variant._correlate())
            full = DetectionEngine(session, dataset)._correlate()
            return {
                "shard": number,
                "timing": timing,
                "rows": [_row(one, predicted, identities[one.role], full) for one in items],
            }
    finally:
        engine.dispose()
        admin = build_engine(settings.maintenance_url).execution_options(
            isolation_level="AUTOCOMMIT"
        )
        with admin.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE "{settings.database_name}" WITH (FORCE)')
        admin.dispose()


def _by_event(drafts) -> dict[str, list[dict[str, Any]]]:
    """CloudTrail eventID -> các cảnh báo hoạt động do sự kiện đó gây ra."""
    found = defaultdict(list)
    for draft in drafts:
        kind = draft.classification.value
        if kind in NOT_ACTIVITY:
            continue
        for event in draft.events:
            found[str(event.cloudtrail_id)].append(
                {"key": draft.group_key, "classification": kind, "priority": draft.priority.value}
            )
    return found


def _row(one: Instance, predicted, identity_id, full) -> dict[str, Any]:
    row: dict[str, Any] = {"scenario": one.scenario, "seed": one.seed}
    ids = [record["eventID"] for record in one.test]
    for name in VARIANTS:
        alerts = {a["key"]: a for i in ids for a in predicted[name].get(i, [])}.values()
        row[name] = {
            "flagged": bool(alerts),
            "actionable": any(a["priority"] in ACTIONABLE for a in alerts),
            "classes": sorted({a["classification"] for a in alerts}),
        }
    mine = [d for d in full if d.identity_id == identity_id]
    kinds = {draft.classification.value for draft in mine}
    row["configuration_exposure"] = "configuration_exposure" in kinds
    # Không rõ role thì chỉ nhận tín hiệu trên sự kiện của chính ca này, không nhận của ca khác.
    # Cảnh báo thiếu dữ liệu không giữ danh sách sự kiện, eventID nằm trong từng tín hiệu.
    own = set(ids)
    unknown = any(
        d.identity_id is None
        and d.classification.value == "insufficient_evidence"
        and any(signal.evidence.get("event_id") in own for signal in d.signals)
        for d in full
    )
    row["insufficient_recorded"] = (
        unknown if one.scenario == "I03" else "insufficient_evidence" in kinds
    )
    return row


def report(rows: list[dict[str, Any]], truth: dict[str, dict[str, Any]]) -> dict[str, Any]:
    activity = [r for r in rows if truth[r["scenario"]]["suspicious"] is not None]
    result: dict[str, Any] = {"instances": len(rows), "activity_instances": len(activity)}
    for level in ("flagged", "actionable"):
        result[level] = {
            name: scores(
                confusion((truth[r["scenario"]]["suspicious"], r[name][level]) for r in activity)
            )
            for name in VARIANTS
        }
    by_scenario: dict[str, Any] = {}
    for scenario, info in truth.items():
        mine = [r for r in rows if r["scenario"] == scenario]
        entry: dict[str, Any] = {"instances": len(mine), "label": info["label"]}
        if not scenario.startswith("C"):
            for name in VARIANTS:
                entry[name] = {
                    "flagged": sum(r[name]["flagged"] for r in mine),
                    "actionable": sum(r[name]["actionable"] for r in mine),
                    "classes": dict(Counter(c for r in mine for c in r[name]["classes"])),
                }
        entry["configuration_exposure"] = sum(r["configuration_exposure"] for r in mine)
        entry["insufficient_recorded"] = sum(r["insufficient_recorded"] for r in mine)
        by_scenario[scenario] = entry
    result["by_scenario"] = by_scenario
    config = [r for r in rows if "exposed" in truth[r["scenario"]]]
    result["configuration"] = scores(
        confusion((truth[r["scenario"]]["exposed"], r["configuration_exposure"]) for r in config)
    )
    unsure = [r for r in rows if truth[r["scenario"]]["label"] == "insufficient_evidence"]
    result["insufficient"] = {
        "instances": len(unsure),
        "recorded_as_insufficient": sum(r["insufficient_recorded"] for r in unsure),
        "with_unsupported_claim": {
            name: sum(r[name]["flagged"] for r in unsure) for name in VARIANTS
        },
    }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, default=5)
    parser.add_argument("--shards", type=int, default=6)
    parser.add_argument("--output", type=Path, default=HERE / "results" / "comparison.json")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    text = TRUTH.read_bytes()
    truth = {item["id"]: item for item in json.loads(text)["scenarios"]}
    members = [(scenario, seed) for seed in range(args.seeds) for scenario in truth]
    jobs = [(n, members[n :: args.shards]) for n in range(args.shards)]
    with multiprocessing.get_context("spawn").Pool(args.shards) as pool:
        shards = pool.map(evaluate_shard, jobs, chunksize=1)
    rows = sorted((r for s in shards for r in s["rows"]), key=lambda r: (r["scenario"], r["seed"]))
    data = {
        "data_status": "synthetic",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": os.environ.get("EVAL_COMMIT", "unknown"),
        "ground_truth_sha256": hashlib.sha256(text).hexdigest(),
        "seeds": args.seeds,
        "timing": [s["timing"] for s in shards],
        **report(rows, truth),
        "rows": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for level in ("flagged", "actionable"):
        print(level)
        for name in VARIANTS:
            print(" ", name, data[level][name])
    print("configuration", data["configuration"])
    print("insufficient", data["insufficient"])
    return 0


if __name__ == "__main__":
    sys.exit(main())

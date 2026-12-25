import json
import logging
from pathlib import Path

import pytest
from sqlalchemy import select

from app.cli import main
from app.db.models import Dataset, DataStatus
from tests.aws_fakes import log_file

EXAMPLE = Path(__file__).parent / "fixtures" / "synthetic_profile.yaml"


@pytest.fixture
def cli(settings, capsys):
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level

    def run(*argv):
        code = main(list(argv), settings)
        output = capsys.readouterr()
        return code, output.out, output.err

    yield run
    root.handlers, root.level = handlers, level


def test_import_then_status(cli, trail_records, tmp_path, session):
    path = tmp_path / "log.json.gz"
    path.write_bytes(log_file(*trail_records))
    code, out, err = cli(
        "cloudtrail-file", str(path), "--dataset", "cli-synthetic", "--data-status", "synthetic"
    )
    assert code == 0
    assert json.loads(out)["events"]["inserted"] == 2  # stdout là JSON thuần, log ở stderr
    assert "cloudtrail collection finished" in err
    dataset = session.scalar(select(Dataset).where(Dataset.name == "cli-synthetic"))
    assert dataset.data_status is DataStatus.SYNTHETIC

    code, out, _ = cli("status", "--dataset", "cli-synthetic")
    assert code == 0
    assert json.loads(out)["jobs"][0]["status"] == "succeeded"

    # Không trộn dữ liệu chưa xác minh vào dataset synthetic.
    code, _, err = cli("cloudtrail-file", str(path), "--dataset", "cli-synthetic")
    assert (code, "expected unknown" in err) == (2, True)


def test_profile_import_analyze_and_signals(cli, trail_records, tmp_path):
    log, profile = tmp_path / "log.json", tmp_path / "profile.yaml"
    log.write_bytes(log_file(trail_records[0], compress=False))
    profile.write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    dataset = ("--dataset", "cli-analysis")
    cli("cloudtrail-file", str(log), *dataset, "--data-status", "synthetic")

    code, out, err = cli("profile-import", str(profile), *dataset)
    assert (code, json.loads(out)["status"]) == (0, "draft"), err
    code, out, _ = cli("analyze", *dataset)
    assert json.loads(out)["InsufficientContext:insufficient_evidence"] == 1
    code, out, _ = cli("signals", *dataset, "--type", "InsufficientContext")
    [signal] = json.loads(out)["signals"]
    assert [item["code"] for item in signal["reasons"]] == ["only_unapproved_profile"]

    code, out, _ = cli("detect", *dataset)
    assert (code, json.loads(out)["alerts.insufficient_evidence"]) == (0, 1)
    code, out, _ = cli("alerts", *dataset)
    [alert] = json.loads(out)["alerts"]
    assert (alert["classification"], alert["priority"]) == ("insufficient_evidence", "info")

    assert cli("profile-import", str(tmp_path / "missing"), *dataset)[0] == 2
    assert cli("analyze", "--dataset", "missing")[0] == 2


@pytest.mark.parametrize("command", ["inventory", "cloudtrail-s3"])
def test_aws_commands_are_off_by_default(cli, command):
    code, _, err = cli(command, "--dataset", "x")
    assert code == 2
    assert err.startswith("configuration_error")


def test_verified_cannot_be_claimed_on_import(cli):
    with pytest.raises(SystemExit):
        cli("cloudtrail-file", "x", "--dataset", "x", "--data-status", "verified")

"""Ghi các bảng trong docs từ tệp kết quả: python evaluation/tables.py [--check]

Chỉ thay phần giữa hai dấu <!-- generated:TÊN --> và <!-- /generated -->.
"""

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "evaluation" / "results"
VARIANTS = {"A": "A. Luật nghiệp vụ", "B": "B. Hành vi", "C": "C. Kết hợp"}
LABELS = {
    "normal": "Normal activity",
    "business_violation": "Business violation",
    "behavioral_anomaly": "Behavioral anomaly",
    "context_mismatch": "Context mismatch",
    "insufficient_evidence": "Insufficient evidence",
    "configuration_exposure": "Configuration exposure",
}


def read(name: str) -> dict[str, Any]:
    return json.loads((RESULTS / name).read_text(encoding="utf-8"))


def table(head: list[str], rows: list[list[Any]]) -> str:
    lines = [head, ["---"] * len(head), *rows]
    return "\n".join("| " + " | ".join(map(str, line)) + " |" for line in lines)


def show(value: float | None) -> str:
    return "không xác định" if value is None else f"{value:.3f}".replace(".", ",")


def scores(level: str) -> str:
    data = read("comparison.json")[level]
    names = ("tp", "fp", "tn", "fn")
    rates = ("precision", "recall", "f1", "fpr")
    return table(
        ["Phương án", "TP", "FP", "TN", "FN", "Precision", "Recall", "F1", "FPR"],
        [
            [title, *(data[key][n] for n in names), *(show(data[key][r]) for r in rates)]
            for key, title in VARIANTS.items()
        ],
    )


def union() -> str:
    """C so với việc chỉ gộp cờ của A và B."""
    truth, rows = truths(), read("comparison.json")["rows"]
    rows = [r for r in rows if truth[r["scenario"]]["suspicious"] is not None]
    result = []
    for title, flagged in (
        ("A hoặc B gắn cờ", lambda r: r["A"]["flagged"] or r["B"]["flagged"]),
        ("C gắn cờ", lambda r: r["C"]["flagged"]),
    ):
        hits = [r for r in rows if flagged(r)]
        good = sum(truth[r["scenario"]]["suspicious"] for r in hits)
        result.append([title, good, len(hits) - good])
    return table(["Cách gộp", "TP", "FP"], result)


def truths() -> dict[str, dict[str, Any]]:
    text = (ROOT / "evaluation" / "ground_truth.json").read_text(encoding="utf-8")
    return {item["id"]: item for item in json.loads(text)["scenarios"]}


def outcome(scenario: str, info: dict[str, Any], found: dict[str, Any]) -> tuple[str, str, str]:
    """(kỳ vọng, quan sát, kết quả) của phương án C. Failed nghĩa là khác nhãn, kể cả một seed."""
    total = found["instances"]
    if "exposed" in info:
        seen = found["configuration_exposure"]
        want = total if info["exposed"] else 0
        expected = "Báo quyền dư thừa" if info["exposed"] else "Không báo quyền dư thừa"
        return expected, f"Báo {seen}/{total}", "Passed" if seen == want else "Failed"
    flagged = found["C"]["flagged"]
    classes = ", ".join(f"{k} {n}" for k, n in sorted(found["C"]["classes"].items()))
    observed = f"Gắn cờ {flagged}/{total}" + (f": {classes}" if classes else "")
    if info["suspicious"] is None:
        noted = found["insufficient_recorded"]
        ok = flagged == 0 and noted == total
        observed += f". Ghi nhận thiếu căn cứ {noted}/{total}"
        return "Không kết luận, ghi nhận thiếu căn cứ", observed, "Passed" if ok else "Failed"
    want = total if info["suspicious"] else 0
    expected = "Gắn cờ" if info["suspicious"] else "Không gắn cờ"
    return expected, observed, "Passed" if flagged == want else "Failed"


def scenarios() -> str:
    data, rows = read("comparison.json")["by_scenario"], []
    for scenario, info in truths().items():
        expected, observed, verdict = outcome(scenario, info, data[scenario])
        label = LABELS[info["label"]]
        evidence = f"`by_scenario.{scenario}`"
        rows.append(
            [scenario, info["title"], label, expected, observed, evidence, verdict, "Synthetic"]
        )
    head = ["Mã", "Dữ liệu đầu vào", "Ground Truth", "Kỳ vọng", "Thực tế (phương án C)"]
    return table([*head, "Evidence", "Kết quả", "Nguồn"], rows)


def by_variant() -> str:
    data, rows = read("comparison.json")["by_scenario"], []
    for scenario, info in truths().items():
        if info["suspicious"] is None:
            continue
        found = data[scenario]
        cells = [f"{found[v]['flagged']} / {found[v]['actionable']}" for v in VARIANTS]
        rows.append([scenario, info["title"], "Có" if info["suspicious"] else "Không", *cells])
    return table(["Mã", "Kịch bản", "Đáng ngờ", *VARIANTS], rows)


def tally() -> str:
    data = read("comparison.json")["by_scenario"]
    verdicts = [outcome(s, info, data[s])[2] for s, info in truths().items()]
    return (
        f"{verdicts.count('Passed')} kịch bản Passed, {verdicts.count('Failed')} kịch bản Failed "
        f"trên tổng số {len(verdicts)}."
    )


def security() -> str:
    rows = [
        [item["check"], "Passed" if item["passed"] else "Failed"]
        for item in read("system.json")["security"]
    ]
    return table(["Kiểm tra trên stack đang chạy", "Kết quả"], rows)


def latency() -> str:
    data, timing = read("system.json")["latency"], read("comparison.json")["timing"]
    seconds = [item["detection_seconds"] for item in timing]
    events = [item["events"] for item in timing]

    def two(value: float) -> str:
        return f"{value:.2f}".replace(".", ",")

    return table(
        ["Đại lượng", "Giá trị", "Cách đo"],
        [
            [
                "Từ lúc tệp log xuất hiện tới lúc cảnh báo đọc được qua API",
                f"trung vị {two(data['file_to_alert_median'])} s, "
                f"cao nhất {two(data['file_to_alert_max'])} s",
                f"{data['rounds']} vòng, worker quét mỗi {data['worker_interval_seconds']} s",
            ],
            [
                "Từ lúc tiếp nhận sự kiện tới lúc phát hiện xong",
                f"trung vị {two(data['ingest_to_detection_median'])} s",
                f"dataset {data['events_in_dataset']} sự kiện",
            ],
            [
                "Một lượt phát hiện trên dataset lớn",
                f"{two(min(seconds))} đến {two(max(seconds))} s",
                f"{min(events)} đến {max(events)} sự kiện, {len(timing)} tiến trình song song",
            ],
            ["CloudTrail giao log tới S3", "Not Tested", "Cần lab AWS"],
        ],
    )


def meta() -> str:
    data = read("comparison.json")
    return table(
        ["Thông tin", "Giá trị"],
        [
            ["Loại dữ liệu", "Synthetic"],
            ["Thời điểm chạy", data["generated_at"]],
            ["Commit", f"`{data['commit']}`"],
            ["SHA-256 của ground_truth.json", f"`{data['ground_truth_sha256']}`"],
            ["Kịch bản, số seed", f"{len(data['by_scenario'])}, {data['seeds']}"],
            ["Sự kiện đã xử lý", sum(item["events"] for item in data["timing"])],
        ],
    )


BLOCKS = {
    "meta": meta,
    "flagged": lambda: scores("flagged"),
    "actionable": lambda: scores("actionable"),
    "union": union,
    "by-variant": by_variant,
    "scenarios": scenarios,
    "tally": tally,
    "security": security,
    "latency": latency,
}
_BLOCK = re.compile(r"(<!-- generated:([\w-]+) -->\n).*?(<!-- /generated -->)", re.DOTALL)


def fill(text: str) -> str:
    return _BLOCK.sub(lambda m: f"{m[1]}{BLOCKS[m[2]]()}\n{m[3]}", text)


def main() -> int:
    stale = []
    for path in sorted((ROOT / "docs").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        new = fill(text)
        if new != text:
            stale.append(path.name)
            if "--check" not in sys.argv:
                path.write_text(new, encoding="utf-8", newline="\n")
    print("stale:" if "--check" in sys.argv else "updated:", stale or "none")
    return 1 if stale and "--check" in sys.argv else 0


if __name__ == "__main__":
    sys.exit(main())

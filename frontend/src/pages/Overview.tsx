import { type ReactNode, useEffect } from "react";
import { Link } from "react-router";

import type { AlertStatus, Collection, Overview } from "../api";
import { query } from "../api";
import { EventHistory } from "../charts";
import { CLASSIFICATIONS, COVERAGE, JOB_SOURCES, JOB_STATUS, STATUSES, WORKER_STATES, WORKERS } from "../labels";
import {
  Facts,
  IdentityLink,
  Load,
  number,
  PageTitle,
  Panel,
  PriorityTag,
  TableBox,
  Tag,
  Time,
  useApi,
  useDataset,
  useLink,
} from "../ui";

export function OverviewPage() {
  const dataset = useDataset();
  const overview = useApi<Overview>(`/overview${query({ dataset })}`);
  const { reload } = overview;
  useEffect(() => {
    const timer = setInterval(() => document.visibilityState === "visible" && reload(), 60_000);
    return () => clearInterval(timer);
  }, [reload]);
  return (
    <>
      <PageTitle title="Tổng quan">
        <span className="note">
          Cập nhật dữ liệu: <Time value={overview.data?.last_updated_at} />
        </span>
        <button type="button" onClick={reload} disabled={overview.loading}>
          Làm mới
        </button>
      </PageTitle>
      <Load from={overview}>{(data) => <Content data={data} />}</Load>
    </>
  );
}

function Content({ data }: { data: Overview }) {
  const link = useLink();
  const toReview = data.alerts_by_status.open + data.alerts_by_status.reviewing;
  const uncertain = data.open_alerts_by_class.insufficient_evidence ?? 0;
  const urgent = data.open_alerts_by_priority.critical + data.open_alerts_by_priority.high;
  return (
    <>
      <div className="tiles">
        <Tile
          label="Danh tính được giám sát"
          value={data.identities}
          note={
            data.service_linked_identities > 0
              ? `Không tính ${data.service_linked_identities} role của dịch vụ AWS`
              : "IAM role"
          }
        />
        <Tile
          label="Workload đã liên kết"
          value={data.workloads_linked}
          note={`Trên ${data.workloads} instance đã biết`}
        />
        <Tile
          label="Cảnh báo cần xem"
          value={toReview - uncertain}
          note={`${urgent} khẩn cấp hoặc cao. Thêm ${uncertain} mục chưa đủ dữ liệu`}
          to={link("alerts")}
        />
        <Tile label="Sự kiện đã nhận" value={data.events} note="CloudTrail, sau khi bỏ trùng" />
      </div>
      <div className="split wide-left">
        <Panel
          title="Lịch sử sự kiện"
          note="Mỗi cột là một ngày UTC, kết thúc ở ngày có sự kiện mới nhất. Ngày trống có thể do thiếu log."
        >
          {data.event_days.length > 0 ? (
            <EventHistory days={data.event_days} />
          ) : (
            <div className="state empty">
              <strong>Chưa có sự kiện nào</strong>
              <span>Import tệp CloudTrail hoặc thu thập từ S3 để xem lịch sử.</span>
            </div>
          )}
        </Panel>
        <Panel title="Danh tính có cảnh báo">
          {data.identities_with_alerts.length > 0 ? (
            <ul className="ranked">
              {data.identities_with_alerts.map((row) => (
                <li key={row.identity_id}>
                  <IdentityLink id={row.identity_id} name={row.name} />
                  <PriorityTag value={row.highest_priority} />
                  <span className="num">{row.open_alerts} cảnh báo</span>
                </li>
              ))}
            </ul>
          ) : (
            <div className="state empty">
              <strong>Không có cảnh báo đang mở</strong>
              <span>Điều này không chứng minh hệ thống an toàn. Xem phần chưa đủ dữ liệu bên dưới.</span>
            </div>
          )}
        </Panel>
      </div>
      <div className="split">
        <Panel title="Cảnh báo theo loại" note="Đang mở hoặc đang xem xét.">
          <Bars
            rows={Object.entries(CLASSIFICATIONS).map(([code, label]) => ({
              key: code,
              label,
              value: data.open_alerts_by_class[code] ?? 0,
              to: link(`alerts?classification=${code}`),
            }))}
          />
        </Panel>
        <Panel title="Cảnh báo theo trạng thái">
          <Bars
            rows={(Object.keys(STATUSES) as AlertStatus[]).map((status) => ({
              key: status,
              label: STATUSES[status],
              value: data.alerts_by_status[status],
              to: link(`alerts?status=${status}`),
            }))}
          />
        </Panel>
      </div>
      <CollectionPanel collection={data.collection} />
    </>
  );
}

function Tile({ label, value, note, to }: { label: string; value: number; note: string; to?: string }) {
  const body = (
    <>
      <span className="tile-label">{label}</span>
      <strong>{number(value)}</strong>
      <span className="note">{note}</span>
    </>
  );
  return to ? (
    <Link className="tile" to={to}>
      {body}
    </Link>
  ) : (
    <div className="tile">{body}</div>
  );
}

function Bars({ rows }: { rows: { key: string; label: string; value: number; to: string }[] }) {
  const max = Math.max(1, ...rows.map((row) => row.value));
  return (
    <ul className="bars">
      {rows.map((row) => (
        <li key={row.key}>
          <Link to={row.to}>{row.label}</Link>
          <span className="track" aria-hidden>
            {row.value > 0 && <i style={{ width: `${(row.value / max) * 100}%` }} />}
          </span>
          <b className="num">{number(row.value)}</b>
        </li>
      ))}
    </ul>
  );
}

export function CollectionPanel({ collection }: { collection: Collection }) {
  return (
    <Panel title="Thu thập và xử lý">
      <AwsNotice collection={collection} />
      <Processing data={collection.processing} />
      {collection.jobs.length === 0 ? (
        <div className="state empty">
          <strong>Chưa có lần thu thập nào</strong>
        </div>
      ) : (
        <TableBox label="Các lần thu thập gần nhất">
          <thead>
            <tr>
              <th>Nguồn</th>
              <th>Kết quả</th>
              <th>Độ phủ</th>
              <th className="num">Sự kiện mới</th>
              <th className="num">Trùng</th>
              <th className="num">Bị loại</th>
              <th>Kết thúc</th>
            </tr>
          </thead>
          <tbody>
            {collection.jobs.map((job) => (
              <tr key={job.id}>
                <td>{JOB_SOURCES[job.source] ?? job.source}</td>
                <td>
                  <Tag tone={{ succeeded: "good", partial: "warn", failed: "bad" }[job.status]}>
                    {JOB_STATUS[job.status] ?? job.status}
                  </Tag>
                  {job.error_code && <code> {job.error_code}</code>}
                </td>
                <td>{COVERAGE[job.coverage] ?? job.coverage}</td>
                <td className="num">{number(job.inserted_count)}</td>
                <td className="num">{number(job.duplicate_count)}</td>
                <td className="num">{number(job.rejected_count + job.conflict_count)}</td>
                <td>
                  <Time value={job.finished_at} />
                </td>
              </tr>
            ))}
          </tbody>
        </TableBox>
      )}
    </Panel>
  );
}

function Processing({ data }: { data: Collection["processing"] }) {
  const processor = data.workers.find((worker) => worker.name === "processor");
  return (
    <>
      {!processor?.alive && (
        <p className="notice warn">
          <strong>Dịch vụ xử lý nền không phản hồi.</strong> Dữ liệu mới sẽ chưa được phân tích. Kiểm tra
          bằng lệnh docker compose ps.
        </p>
      )}
      <Facts
        items={[
          ...data.workers.map(
            (worker) =>
              [
                WORKERS[worker.name] ?? worker.name,
                <>
                  <Tag tone={!worker.alive || worker.state === "error" ? "bad" : "good"}>
                    {worker.alive ? (WORKER_STATES[worker.state] ?? worker.state) : "Không phản hồi"}
                  </Tag>{" "}
                  <span className="note">
                    nhịp gần nhất <Time value={worker.beat_at} />
                  </span>
                </>,
              ] as [string, ReactNode],
          ),
          [
            "Lần phát hiện gần nhất",
            data.last_run ? (
              <>
                {JOB_STATUS[data.last_run.status]} <Time value={data.last_run.finished_at} />
                {data.pending && " Có dữ liệu mới đang chờ xử lý."}
              </>
            ) : (
              "Chưa chạy"
            ),
          ],
        ]}
      />
    </>
  );
}

function AwsNotice({ collection }: { collection: Collection }) {
  if (collection.app_mode === "demo") {
    return (
      <p className="notice">
        <strong>Demo Mode.</strong> Chỉ có dữ liệu Synthetic, nằm trong database riêng. Không kết nối AWS.
      </p>
    );
  }
  if (collection.aws_connected_at) {
    return (
      <p className="notice">
        Lần đọc AWS thành công gần nhất: <Time value={collection.aws_connected_at} />.{" "}
        {!collection.aws_active && "Thu thập từ AWS hiện đang tắt."}
      </p>
    );
  }
  return (
    <p className="notice warn">
      <strong>Dataset này chưa kết nối AWS.</strong>{" "}
      {collection.aws_enabled_in_env
        ? "Thu thập đã được bật nhưng chưa có lần đọc thành công nào."
        : "Thu thập từ AWS đang tắt trong .env của máy chủ. Xem docs/AWS_SETUP.md."}
    </p>
  );
}

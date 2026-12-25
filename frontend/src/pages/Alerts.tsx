import { type FormEvent, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";

import {
  type AlertDetail,
  type AlertRow,
  type AlertStatus,
  api,
  type EventItem,
  type HistoryItem,
  type IdentityRow,
  type Page,
  type Priority,
  query,
  type Resolution,
} from "../api";
import {
  CLASSIFICATIONS,
  CONFIDENCE,
  note,
  OUTCOMES,
  PRIORITIES,
  RESOLUTIONS,
  STATUSES,
} from "../labels";
import {
  Arn,
  ErrorBox,
  Facts,
  IdentityLink,
  Load,
  number,
  PageTitle,
  Pager,
  Panel,
  PriorityTag,
  TableBox,
  Tag,
  Time,
  Unknown,
  useAction,
  useApi,
  useDataset,
  useLink,
  usePager,
} from "../ui";
import { EventTable } from "./Event";

const STATUS_TONE: Record<AlertStatus, string> = { open: "bad", reviewing: "warn", closed: "" };

function Select({
  name,
  label,
  options,
}: {
  name: string;
  label: string;
  options: Record<string, string>;
}) {
  const [params, setParams] = useSearchParams();
  return (
    <label>
      {label}
      <select
        value={params.get(name) ?? ""}
        onChange={(event) =>
          setParams((old) => {
            if (event.target.value) old.set(name, event.target.value);
            else old.delete(name);
            return old;
          })
        }
      >
        <option value="">Tất cả</option>
        {Object.entries(options).map(([value, text]) => (
          <option key={value} value={value}>
            {text}
          </option>
        ))}
      </select>
    </label>
  );
}

export function AlertsPage() {
  const dataset = useDataset();
  const link = useLink();
  const [params, setParams] = useSearchParams();
  const filters = Object.fromEntries(
    ["status", "classification", "priority", "identity_id"].map((name) => [name, params.get(name)]),
  );
  const order = params.get("order") ?? "priority";
  const pager = usePager(JSON.stringify({ dataset, order, ...filters }));
  const alerts = useApi<Page<AlertRow>>(
    `/alerts${query({ dataset, ...filters, order, cursor: pager.cursor })}`,
  );
  const identities = useApi<Page<IdentityRow>>(`/identities${query({ dataset, limit: 100 })}`);
  const names = new Map(identities.data?.items.map((item) => [item.id, item.name]));
  const filtered = Object.values(filters).some(Boolean);
  return (
    <>
      <PageTitle title="Cảnh báo" />
      <p className="note">
        Mức ưu tiên là thứ tự nên xem xét, không phải xác suất bị tấn công.
      </p>
      <div className="filters">
        <Select name="status" label="Trạng thái" options={STATUSES} />
        <Select name="classification" label="Loại" options={CLASSIFICATIONS} />
        <Select name="priority" label="Ưu tiên" options={PRIORITIES} />
        <Select name="identity_id" label="Danh tính" options={Object.fromEntries(names)} />
        <label>
          Sắp xếp
          <select
            value={order}
            onChange={(event) =>
              setParams((old) => {
                old.set("order", event.target.value);
                return old;
              })
            }
          >
            <option value="priority">Ưu tiên cao trước</option>
            <option value="time">Mới nhất trước</option>
          </select>
        </label>
        {filtered && (
          <button type="button" className="quiet" onClick={() => setParams({})}>
            Bỏ lọc
          </button>
        )}
      </div>
      <Load
        from={alerts}
        isEmpty={(page) => page.items.length === 0}
        empty={
          filtered ? (
            <strong>Không có cảnh báo khớp bộ lọc</strong>
          ) : (
            <>
              <strong>Chưa có cảnh báo</strong>
              <span>Nếu vừa thu thập dữ liệu, hãy chạy lệnh phát hiện:</span>
              <code className="command">
                docker compose run --rm collector detect --dataset {dataset}
              </code>
            </>
          )
        }
      >
        {(page) => (
          <>
            <TableBox label="Danh sách cảnh báo">
              <thead>
                <tr>
                  <th>Ưu tiên</th>
                  <th>Loại cảnh báo</th>
                  <th>Danh tính</th>
                  <th className="num">Sự kiện</th>
                  <th>Chắc chắn</th>
                  <th>Trạng thái</th>
                  <th>Gần nhất</th>
                </tr>
              </thead>
              <tbody>
                {page.items.map((row) => (
                  <tr key={row.id}>
                    <td>
                      <PriorityTag value={row.priority} />
                    </td>
                    <td className="main">
                      <Link to={link(`alerts/${row.id}`)}>{CLASSIFICATIONS[row.classification]}</Link>
                    </td>
                    <td>
                      <IdentityLink
                        id={row.identity_id}
                        name={
                          row.identity_id ? (names.get(row.identity_id) ?? "Xem role") : "Chưa xác định"
                        }
                      />
                    </td>
                    <td className="num">{number(row.event_count)}</td>
                    <td>{row.confidence ? CONFIDENCE[row.confidence] : <Unknown text="Không áp dụng" />}</td>
                    <td>
                      <Tag tone={STATUS_TONE[row.status]}>{STATUSES[row.status]}</Tag>
                    </td>
                    <td>
                      <Time value={row.last_event_at} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </TableBox>
            <Pager pager={pager} next={page.next_cursor} />
          </>
        )}
      </Load>
    </>
  );
}

export function AlertDetailPage() {
  const { id = "" } = useParams();
  const alert = useApi<AlertDetail>(`/alerts/${id}`);
  return (
    <Load from={alert}>
      {(data) => (
        <>
          <PageTitle title={data.title}>
            <PriorityTag value={data.priority} />
            <Tag tone={STATUS_TONE[data.status]}>{STATUSES[data.status]}</Tag>
          </PageTitle>
          {!data.is_current && (
            <p className="notice warn">
              <strong>Dữ liệu mới không còn ủng hộ cảnh báo này.</strong> Bản ghi được giữ để tra cứu.
            </p>
          )}
          <Why alert={data} />
          <Compare alert={data} />
          <Signals alert={data} />
          <div className="split">
            <Panel title="Giới hạn của kết luận">
              {data.limitations.length > 0 ? (
                <ul>
                  {data.limitations.map((item) => (
                    <li key={item.code}>{item.detail}</li>
                  ))}
                </ul>
              ) : (
                <p>Không có giới hạn nào được ghi.</p>
              )}
            </Panel>
            <Panel title="Khuyến nghị" note="Dành cho người xử lý. Hệ thống không tự thay đổi IAM.">
              <ol>
                {data.recommendations.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ol>
            </Panel>
          </div>
          {data.event_count > 0 && <RelatedEvents alert={data} />}
          <Handling alert={data} reload={alert.reload} />
        </>
      )}
    </Load>
  );
}

function Why({ alert }: { alert: AlertDetail }) {
  const { evidence } = alert;
  const missing = evidence.missing ?? [];
  return (
    <Panel title="Vì sao có cảnh báo này" className="why">
      <p className="lead">{evidence.classification_reason.detail}</p>
      {missing.length > 0 && (
        <ul>
          {missing.map((code) => (
            <li key={code}>{alert.reason_details[code] ?? note(code)}</li>
          ))}
        </ul>
      )}
      <Facts
        items={[
          ["Phân loại", CLASSIFICATIONS[alert.classification]],
          ["Lý do ưu tiên", evidence.priority_reason.detail],
          ["Mức chắc chắn", alert.confidence ? CONFIDENCE[alert.confidence] : "Không áp dụng"],
          [
            "Danh tính",
            evidence.identity && (
              <>
                <IdentityLink id={evidence.identity.id} name={evidence.identity.name} />
                <Arn value={evidence.identity.arn} />
              </>
            ),
          ],
          ...(alert.event_count > 0
            ? ([
                ["Từ", <Time key="from" value={alert.first_event_at} />],
                ["Đến", <Time key="to" value={alert.last_event_at} />],
              ] as [string, React.ReactNode][])
            : []),
          [
            "Nguồn dữ liệu",
            `${evidence.dataset.name} (${evidence.dataset.data_status})` +
              (evidence.actual.data_sources.length ? `, ${evidence.actual.data_sources.join(", ")}` : ""),
          ],
        ]}
      />
    </Panel>
  );
}

const Counted = ({ items }: { items: { value: string; events: number }[] }) =>
  items.length > 0 ? (
    <ul className="plain">
      {items.slice(0, 6).map((item) => (
        <li key={item.value}>
          <span className="value">{item.value}</span> <span className="note">×{item.events}</span>
        </li>
      ))}
      {items.length > 6 && <li className="note">và {items.length - 6} giá trị khác</li>}
    </ul>
  ) : null;

function Compare({ alert }: { alert: AlertDetail }) {
  const { actual, expected, configuration } = alert.evidence;
  if (configuration?.excess) {
    return (
      <Panel title={`Quyền khai báo vượt phạm vi (${configuration.excess_count})`}>
        <TableBox label="Quyền dư thừa">
          <thead>
            <tr>
              <th>Action</th>
              <th>Tài nguyên khai báo</th>
              <th>Ghi chú</th>
            </tr>
          </thead>
          <tbody>
            {configuration.excess.map((item) => (
              <tr key={item.action + item.resource}>
                <td>{item.action}</td>
                <td className="long">
                  <code>{item.resource}</code>
                </td>
                <td>{item.certain ? "Chắc chắn" : item.notes.map(note).join(", ")}</td>
              </tr>
            ))}
          </tbody>
        </TableBox>
      </Panel>
    );
  }
  if (actual.events === 0) return null;
  return (
    <div className="split">
      <Panel title="Hành vi thực tế">
        <Facts
          items={[
            ["API", <Counted key="a" items={actual.apis} />],
            [
              "Kết quả",
              Object.entries(actual.outcomes)
                .map(([name, count]) => `${OUTCOMES[name as keyof typeof OUTCOMES]}: ${count}`)
                .join(", "),
            ],
            ["Tài nguyên", <Counted key="r" items={actual.resources} />],
            ["Nguồn mạng", <Counted key="s" items={actual.sources} />],
            ["Công cụ", <Counted key="c" items={actual.clients} />],
          ]}
        />
      </Panel>
      <Panel title="Phạm vi được kỳ vọng">
        {expected.business_profiles.length + expected.baselines.length === 0 && (
          <Unknown text="Không có hồ sơ hoặc baseline đã duyệt để đối chiếu" />
        )}
        {expected.business_profiles.map((profile) => (
          <div key={profile.id}>
            <h3>Hồ sơ nghiệp vụ, phiên bản {profile.version}</h3>
            <p>{profile.purpose}</p>
            <ul className="plain">
              {profile.scopes.map((scope) => (
                <li key={scope.action + scope.bucket + scope.prefix}>
                  {scope.action} trên <code>{`${scope.bucket}/${scope.prefix}`}</code>
                </li>
              ))}
            </ul>
            {profile.approved_cidrs.length > 0 && <p>Mạng: {profile.approved_cidrs.join(", ")}</p>}
          </div>
        ))}
        {expected.baselines.map((item) => (
          <div key={item.id}>
            <h3>Baseline, phiên bản {item.version}</h3>
            <p>API đã học: {item.apis.join(", ")}</p>
          </div>
        ))}
      </Panel>
    </div>
  );
}

function Signals({ alert }: { alert: AlertDetail }) {
  const { signals, correlation } = alert.evidence;
  const rows = [
    ...signals.map((item) => ({ ...item, from: "Sự kiện của cảnh báo" })),
    ...correlation.signals.map((item) => ({ ...item, from: "Sự kiện khác cùng phiên" })),
  ];
  return (
    <Panel title="Tín hiệu và tương quan">
      {rows.length > 0 && (
        <TableBox label="Tín hiệu">
          <thead>
            <tr>
              <th>Tín hiệu</th>
              <th>Lý do</th>
              <th>Chắc chắn</th>
              <th className="num">Số lần</th>
              <th>Thuộc về</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((item, index) => (
              <tr key={index}>
                <td>{item.type}</td>
                <td>{item.reasons.map((code) => alert.reason_details[code] ?? code).join(" ")}</td>
                <td>{item.confidence ? CONFIDENCE[item.confidence] : <Unknown text="Không áp dụng" />}</td>
                <td className="num">{item.count}</td>
                <td>{item.from}</td>
              </tr>
            ))}
          </tbody>
        </TableBox>
      )}
      {correlation.permission_changes.length > 0 && (
        <>
          <h3>Quyền của role bị đổi trong 24 giờ trước đó</h3>
          <ul className="plain">
            {correlation.permission_changes.map((item) => (
              <li key={item.event_id}>
                {item.api} lúc <Time value={item.occurred_at} />
              </li>
            ))}
          </ul>
        </>
      )}
      {alert.event_count > 0 && !correlation.session_known && (
        <p className="note">Không xác định được một phiên duy nhất nên phần tương quan bị giới hạn.</p>
      )}
    </Panel>
  );
}

function RelatedEvents({ alert }: { alert: AlertDetail }) {
  const [offset, setOffset] = useState(0);
  const events = useApi<{ items: EventItem[]; total: number; next_offset: number | null }>(
    `/alerts/${alert.id}/events${query({ limit: 10, offset })}`,
    [alert.revision],
  );
  return (
    <Panel title="Sự kiện liên quan">
      <Load from={events}>
        {(page) => (
          <>
            <EventTable items={page.items} />
            {page.total > 10 && (
              <nav className="pager" aria-label="Phân trang sự kiện">
                <button type="button" disabled={offset === 0} onClick={() => setOffset(offset - 10)}>
                  Trang trước
                </button>
                <span>
                  {offset + 1}–{Math.min(offset + 10, page.total)} trên {number(page.total)}
                </span>
                <button
                  type="button"
                  disabled={page.next_offset === null}
                  onClick={() => setOffset(offset + 10)}
                >
                  Trang sau
                </button>
              </nav>
            )}
          </>
        )}
      </Load>
    </Panel>
  );
}

const NEXT: Record<AlertStatus, [AlertStatus, string][]> = {
  open: [
    ["reviewing", "Bắt đầu xem xét"],
    ["closed", "Đóng"],
  ],
  reviewing: [
    ["closed", "Đóng"],
    ["open", "Trả về mới"],
  ],
  closed: [["open", "Mở lại"]],
};
const REASONS: Record<string, string> = {
  created: "Hệ thống tạo cảnh báo",
  evidence_changed: "Bằng chứng được cập nhật",
  reopened_by_new_evidence: "Mở lại vì có bằng chứng mới",
  no_longer_supported: "Dữ liệu mới không còn ủng hộ",
};

function Handling({ alert, reload }: { alert: AlertDetail; reload: () => void }) {
  const options = NEXT[alert.status];
  const [chosen, setChosen] = useState<AlertStatus | null>(null);
  const status = options.some(([value]) => value === chosen) ? chosen! : options[0]![0];
  const [resolution, setResolution] = useState<Resolution | "">("");
  const [reason, setReason] = useState("");
  const { busy, error, run } = useAction();
  const history = useApi<HistoryItem[]>(`/alerts/${alert.id}/history`, [alert.revision]);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      await api(`/alerts/${alert.id}`, {
        method: "PATCH",
        body: {
          status,
          reason,
          revision: alert.revision,
          resolution: status === "closed" ? resolution : null,
        },
      });
      setReason("");
      setResolution("");
      reload();
    });
  };
  return (
    <div className="split">
      <Panel title="Xử lý">
        <form onSubmit={submit} className="form">
          <label>
            Hành động
            <select value={status} onChange={(event) => setChosen(event.target.value as AlertStatus)}>
              {options.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          {status === "closed" && (
            <label>
              Kết luận
              <select
                value={resolution}
                required
                onChange={(event) => setResolution(event.target.value as Resolution)}
              >
                <option value="">Chọn kết luận</option>
                {Object.entries(RESOLUTIONS).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label>
            Lý do
            <textarea
              value={reason}
              required
              maxLength={4000}
              rows={3}
              onChange={(event) => setReason(event.target.value)}
            />
          </label>
          {error != null && <ErrorBox error={error} retry={reload} />}
          <button type="submit" className="primary" disabled={busy || !reason.trim()}>
            Lưu trạng thái
          </button>
        </form>
      </Panel>
      <Panel title="Lịch sử xử lý">
        <Load from={history}>
          {(items) => (
            <ol className="timeline">
              {[...items].reverse().map((item) => (
                <li key={item.revision}>
                  <Time value={item.occurred_at} />
                  <strong>{item.kind === "status" ? STATUSES[item.snapshot.status] : REASONS[item.reason]}</strong>
                  {item.snapshot.resolution && item.kind === "status" && (
                    <span>Kết luận: {RESOLUTIONS[item.snapshot.resolution]}</span>
                  )}
                  {item.kind === "status" ? (
                    <span>
                      {item.actor_ref}: {item.reason}
                    </span>
                  ) : (
                    <span className="note">
                      {CLASSIFICATIONS[item.snapshot.classification]}, ưu tiên{" "}
                      {PRIORITIES[item.snapshot.priority as Priority].toLowerCase()}
                    </span>
                  )}
                </li>
              ))}
            </ol>
          )}
        </Load>
      </Panel>
    </div>
  );
}

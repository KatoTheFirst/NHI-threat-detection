import { type FormEvent, useState } from "react";
import { Link, useParams } from "react-router";

import { api, type Baseline, type Behavior, type IdentityDetail, type ValueCount } from "../api";
import { HourChart } from "../charts";
import { note, OUTCOMES, PROFILE_STATUS } from "../labels";
import {
  Arn,
  day,
  ErrorBox,
  Facts,
  Load,
  number,
  PageTitle,
  Pager,
  Panel,
  TableBox,
  Tag,
  Time,
  Unknown,
  useAction,
  useApi,
  useLink,
} from "../ui";
import { IdentityFilters, NO_IDENTITY, useIdentities } from "./Identities";

export function BehaviorPage() {
  const { id } = useParams();
  return id ? <BehaviorDetail key={id} id={id} /> : <Choose />;
}

function Choose() {
  const { list, pager } = useIdentities();
  const link = useLink();
  return (
    <>
      <PageTitle title="Hồ sơ hành vi" />
      <p className="note">Chọn một danh tính để so hành vi hiện tại với baseline.</p>
      <IdentityFilters />
      <Load from={list} isEmpty={(page) => page.items.length === 0} empty={NO_IDENTITY}>
        {(page) => (
          <>
            <TableBox label="Baseline theo danh tính">
              <thead>
                <tr>
                  <th>Role</th>
                  <th>Baseline</th>
                  <th>Hoạt động gần nhất</th>
                </tr>
              </thead>
              <tbody>
                {page.items.map((row) => (
                  <tr key={row.id}>
                    <td className="main">
                      <Link to={link(`behavior/${row.id}`)}>{row.name}</Link>
                      <Arn value={row.arn} />
                    </td>
                    <td>{row.has_baseline ? <Tag tone="good">Đã duyệt</Tag> : <Unknown text="Chưa có" />}</td>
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

function BehaviorDetail({ id }: { id: string }) {
  const link = useLink();
  const [days, setDays] = useState(14);
  const identity = useApi<IdentityDetail>(`/identities/${id}`);
  const behavior = useApi<Behavior[]>(`/identities/${id}/behavior?days=${days}`);
  const versions = useApi<Baseline[]>(`/identities/${id}/baselines`);
  const refresh = () => {
    behavior.reload();
    versions.reload();
  };
  return (
    <Load from={identity}>
      {(detail) => (
        <>
          <PageTitle title={`Hồ sơ hành vi: ${detail.identity.name}`}>
            <Link className="button" to={link(`identities/${id}`)}>
              Xem danh tính
            </Link>
          </PageTitle>
          <div className="filters">
            <label>
              Hành vi hiện tại
              <select value={days} onChange={(event) => setDays(Number(event.target.value))}>
                {[7, 14, 30, 90].map((value) => (
                  <option key={value} value={value}>
                    {value} ngày gần nhất có dữ liệu
                  </option>
                ))}
              </select>
            </label>
          </div>
          <Load
            from={behavior}
            isEmpty={(items) => items.length === 0}
            empty={
              <>
                <strong>Chưa có hoạt động nào</strong>
                <span>Cần sự kiện CloudTrail của role này để xem hành vi.</span>
              </>
            }
          >
            {(items) => items.map((item) => <Segment key={item.segment} data={item} />)}
          </Load>
          <Baselines id={id} versions={versions} refresh={refresh} />
        </>
      )}
    </Load>
  );
}

const FEATURES = [
  ["apis", "API"],
  ["resources", "Tài nguyên"],
  ["sources", "Nguồn mạng"],
  ["clients", "Công cụ"],
] as const;

function Segment({ data }: { data: Behavior }) {
  const [api, setApi] = useState(data.hours[0]?.api ?? "");
  const row = data.hours.find((item) => item.api === api) ?? data.hours[0];
  const learned = data.baseline !== null;
  const outcomes = (counts: Behavior["outcomes"] | null) =>
    counts &&
    (Object.entries(counts)
      .map(([name, value]) => `${OUTCOMES[name as keyof typeof OUTCOMES]}: ${number(value)}`)
      .join(", ") ||
      "Không có sự kiện");
  return (
    <section className="segment">
      <h2>
        {data.workload_arn ? `Workload ${data.workload_arn.split("/")[1]}` : "Chưa rõ workload"}
      </h2>
      {!data.workload_arn && (
        <p className="note">Nhóm này có thể gồm nhiều máy dùng chung role vì log không cho biết workload.</p>
      )}
      {!learned && (
        <p className="notice warn">
          <strong>Chưa có baseline được duyệt.</strong> Chỉ hiển thị hoạt động đã quan sát, không kết luận
          được điều gì là mới hoặc bất thường.
        </p>
      )}
      <Panel title="Tổng quan">
        <Facts
          items={[
            [
              "Giai đoạn học",
              data.baseline &&
                `${day(data.baseline.window_start)} đến ${day(data.baseline.window_end)}, ${number(data.baseline.sample_count)} sự kiện, phiên bản ${data.baseline.version}`,
            ],
            ["Kết quả khi học", outcomes(data.baseline_outcomes)],
            [
              "Hành vi hiện tại",
              <>
                <Time value={data.since} /> đến <Time value={data.until} />, {number(data.events)} sự kiện
              </>,
            ],
            ["Kết quả hiện tại", outcomes(data.outcomes)],
          ]}
        />
      </Panel>
      {row && (
        <Panel
          title="Tần suất gọi API theo giờ"
          note="Số yêu cầu trong một giờ UTC. Cột hiện tại là giờ cao nhất trong khoảng đang xem."
          actions={
            <label className="inline">
              API
              <select value={row.api} onChange={(event) => setApi(event.target.value)}>
                {data.hours.map((item) => (
                  <option key={item.api}>{item.api}</option>
                ))}
              </select>
            </label>
          }
        >
          <HourChart row={row} learned={learned} />
        </Panel>
      )}
      <div className="split">
        {FEATURES.map(([key, label]) => (
          <Values
            key={key}
            title={label}
            rows={data.values[key]}
            problem={data.baseline_sufficiency?.[key]?.reason ?? null}
          />
        ))}
      </div>
    </section>
  );
}

function Values({ title, rows, problem }: { title: string; rows: ValueCount[]; problem: string | null }) {
  const [all, setAll] = useState(false);
  const shown = all ? rows : rows.slice(0, 6);
  return (
    <Panel title={title}>
      {problem && <p className="notice warn">Baseline chưa đủ dữ liệu cho mục này: {note(problem)}.</p>}
      {rows.length === 0 ? (
        <div className="state empty">Chưa có giá trị nào.</div>
      ) : (
        <TableBox label={title}>
          <thead>
            <tr>
              <th>Giá trị</th>
              <th className="num">Khi học</th>
              <th className="num">Hiện tại</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((row) => (
              <tr key={row.value}>
                <td className="long">
                  {row.value} {row.is_new && <Tag tone="warn">Mới</Tag>}
                </td>
                <td className="num">{row.is_new === null ? <Unknown text="–" /> : number(row.baseline)}</td>
                <td className="num">{number(row.current)}</td>
              </tr>
            ))}
          </tbody>
        </TableBox>
      )}
      {rows.length > 6 && (
        <button type="button" className="quiet" onClick={() => setAll(!all)}>
          {all ? "Thu gọn" : `Xem tất cả ${rows.length} giá trị`}
        </button>
      )}
    </Panel>
  );
}

function Baselines({
  id,
  versions,
  refresh,
}: {
  id: string;
  versions: ReturnType<typeof useApi<Baseline[]>>;
  refresh: () => void;
}) {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const { busy, error, run } = useAction();
  const build = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      await api(`/identities/${id}/baselines`, {
        method: "POST",
        body: {
          window_start: `${from}T00:00:00Z`,
          window_end: `${to}T00:00:00Z`,
          coverage_confirmed: confirmed,
        },
      });
      refresh();
    });
  };
  const approve = (baseline: Baseline, replace: boolean) =>
    run(async () => {
      await api(`/baselines/${baseline.id}/approve`, {
        method: "POST",
        body: { replace_current: replace },
      });
      refresh();
    });
  return (
    <Panel
      title="Phiên bản baseline"
      note="Sự kiện đang bị gắn tín hiệu được loại khỏi dữ liệu học. Baseline không tự cập nhật."
    >
      <Load from={versions} isEmpty={(items) => items.length === 0} empty="Chưa có baseline nào.">
        {(items) => (
          <TableBox label="Phiên bản baseline">
            <thead>
              <tr>
                <th>Phiên bản</th>
                <th>Workload</th>
                <th>Giai đoạn học</th>
                <th className="num">Sự kiện</th>
                <th className="num">Bị loại</th>
                <th>Trạng thái</th>
                <th>Thao tác</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => {
                const current = items.some((o) => o.segment === item.segment && o.status === "approved");
                return (
                  <tr key={item.id}>
                    <td>{item.version}</td>
                    <td>{item.segment === "unresolved" ? "Chưa rõ" : "Đã xác định"}</td>
                    <td>
                      {day(item.window_start)} – {day(item.window_end)}
                      {item.coverage !== "complete" && <Tag>Log chưa xác nhận đủ</Tag>}
                    </td>
                    <td className="num">{number(item.sample_count)}</td>
                    <td className="num">{number(item.excluded.events ?? 0)}</td>
                    <td>
                      <Tag tone={{ draft: "warn", approved: "good", retired: "" }[item.status]}>
                        {PROFILE_STATUS[item.status]}
                      </Tag>
                    </td>
                    <td>
                      {item.status === "draft" && (
                        <button type="button" disabled={busy} onClick={() => approve(item, current)}>
                          {current ? "Duyệt và thay bản đang dùng" : "Duyệt"}
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </TableBox>
        )}
      </Load>
      <form className="form row" onSubmit={build}>
        <label>
          Học từ ngày (UTC)
          <input type="date" required value={from} onChange={(event) => setFrom(event.target.value)} />
        </label>
        <label>
          Đến trước ngày (UTC)
          <input type="date" required value={to} onChange={(event) => setTo(event.target.value)} />
        </label>
        <label className="check">
          <input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />
          Tôi xác nhận log của giai đoạn này đầy đủ
        </label>
        <button type="submit" className="primary" disabled={busy}>
          {busy ? "Đang xử lý…" : "Dựng baseline nháp"}
        </button>
      </form>
      {error != null && <ErrorBox error={error} retry={refresh} />}
    </Panel>
  );
}

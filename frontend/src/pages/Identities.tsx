import { Link, useParams, useSearchParams } from "react-router";

import {
  type EventItem,
  type IdentityDetail,
  type IdentityRow,
  type Page,
  type Policy,
  query,
} from "../api";
import { CLASSIFICATIONS, note } from "../labels";
import {
  Arn,
  Facts,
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
  useApi,
  useDataset,
  useLink,
  usePager,
} from "../ui";
import { EventTable } from "./Event";

const FILTERS: Record<string, [string, Record<string, boolean>]> = {
  all: ["Tất cả role của người dùng", { include_service_linked: false }],
  alerts: ["Có cảnh báo đang mở", { include_service_linked: false, has_open_alerts: true }],
  "no-profile": ["Chưa có hồ sơ được duyệt", { include_service_linked: false, has_profile: false }],
  everything: ["Gồm cả role của dịch vụ AWS", {}],
};

export function IdentityFilters() {
  const [params, setParams] = useSearchParams();
  const change = (key: string, value: string) =>
    setParams(
      (old) => {
        if (value) old.set(key, value);
        else old.delete(key);
        return old;
      },
      { replace: true },
    );
  return (
    <div className="filters">
      <label>
        Tìm theo ARN hoặc tên
        <input
          type="search"
          value={params.get("q") ?? ""}
          maxLength={200}
          onChange={(event) => change("q", event.target.value)}
        />
      </label>
      <label>
        Lọc
        <select value={params.get("show") ?? "all"} onChange={(event) => change("show", event.target.value)}>
          {Object.entries(FILTERS).map(([key, [label]]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}

export function useIdentities() {
  const dataset = useDataset();
  const [params] = useSearchParams();
  const filter = (FILTERS[params.get("show") ?? "all"] ?? FILTERS.all)![1];
  const base = { dataset, q: params.get("q"), ...filter };
  const pager = usePager(JSON.stringify(base));
  const list = useApi<Page<IdentityRow>>(`/identities${query({ ...base, cursor: pager.cursor })}`);
  return { list, pager };
}

export const NO_IDENTITY = (
  <>
    <strong>Không có danh tính phù hợp</strong>
    <span>Đổi bộ lọc, hoặc thu thập cấu hình IAM và log để có danh tính.</span>
  </>
);

export function IdentitiesPage() {
  const { list, pager } = useIdentities();
  const link = useLink();
  return (
    <>
      <PageTitle title="Danh tính" />
      <IdentityFilters />
      <Load from={list} isEmpty={(page) => page.items.length === 0} empty={NO_IDENTITY}>
        {(page) => (
          <>
            <TableBox label="Danh sách danh tính">
              <thead>
                <tr>
                  <th>Role</th>
                  <th>Loại</th>
                  <th className="num">Workload</th>
                  <th>Hồ sơ nghiệp vụ</th>
                  <th>Hồ sơ hành vi</th>
                  <th>Cảnh báo mở</th>
                  <th>Hoạt động gần nhất</th>
                </tr>
              </thead>
              <tbody>
                {page.items.map((row) => (
                  <tr key={row.id}>
                    <td className="main">
                      <Link to={link(`identities/${row.id}`)}>{row.name}</Link>
                      <Arn value={row.arn} />
                    </td>
                    <td>
                      {row.identity_type}
                      {row.service_linked && <Tag>Dịch vụ AWS</Tag>}
                    </td>
                    <td className="num">{row.workloads}</td>
                    <td>
                      {row.has_profile ? (
                        <Tag tone="good">Đã duyệt</Tag>
                      ) : row.has_draft_profile ? (
                        <Tag tone="warn">Chờ duyệt</Tag>
                      ) : (
                        <Unknown text="Chưa có" />
                      )}
                    </td>
                    <td>
                      {row.has_baseline ? <Tag tone="good">Đã duyệt</Tag> : <Unknown text="Chưa có" />}
                    </td>
                    <td>
                      {row.highest_priority ? (
                        <>
                          <PriorityTag value={row.highest_priority} /> {row.open_alerts}
                        </>
                      ) : (
                        "0"
                      )}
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

const POLICY_TYPES: Record<string, string> = {
  trust: "Trust policy",
  inline: "Inline policy",
  managed: "Managed policy",
  permissions_boundary: "Permissions boundary",
};

export function IdentityPage() {
  const { id = "" } = useParams();
  const link = useLink();
  const detail = useApi<IdentityDetail>(`/identities/${id}`);
  const policies = useApi<Policy[]>(`/identities/${id}/policies`);
  return (
    <Load from={detail}>
      {(data) => (
        <>
          <PageTitle title={data.identity.name}>
            <Link className="button" to={link(`profiles/${id}`)}>
              Hồ sơ nghiệp vụ
            </Link>
            <Link className="button" to={link(`behavior/${id}`)}>
              Hồ sơ hành vi
            </Link>
          </PageTitle>
          {data.unknown_reasons.length > 0 && (
            <p className="notice warn">
              <strong>Thông tin còn thiếu:</strong> {data.unknown_reasons.map(note).join(". ")}.
            </p>
          )}
          <div className="split">
            <Panel title="Định danh">
              <Facts
                items={[
                  ["ARN", <Arn key="arn" value={data.identity.arn} />],
                  ["Loại", "IAM role"],
                  ["Unique ID", data.identity.aws_unique_id && <code>{data.identity.aws_unique_id}</code>],
                  ["Sự kiện đã nhận", number(data.events)],
                  ["Hoạt động đầu tiên", <Time key="first" value={data.first_event_at} />],
                  ["Hoạt động gần nhất", <Time key="last" value={data.last_event_at} />],
                ]}
              />
            </Panel>
            <Panel title="Trạng thái giám sát">
              <Facts
                items={[
                  [
                    "Hồ sơ nghiệp vụ",
                    data.active_profile && (
                      <Link key="p" to={link(`profiles/${id}`)}>
                        Phiên bản {data.active_profile.version}, duyệt bởi {data.active_profile.approver_ref}
                      </Link>
                    ),
                  ],
                  [
                    "Hồ sơ hành vi",
                    data.baselines.length > 0 && (
                      <Link key="b" to={link(`behavior/${id}`)}>
                        {data.baselines.length} baseline đang dùng
                      </Link>
                    ),
                  ].map((value) => value || null) as [string, React.ReactNode],
                  [
                    "Cảnh báo mở",
                    Object.keys(data.open_alerts).length > 0 ? (
                      <ul key="a" className="plain">
                        {Object.entries(data.open_alerts).map(([kind, count]) => (
                          <li key={kind}>
                            <Link to={link(`alerts?identity_id=${id}&classification=${kind}`)}>
                              {CLASSIFICATIONS[kind] ?? kind}
                            </Link>
                            : {count}
                          </li>
                        ))}
                      </ul>
                    ) : (
                      "Không có"
                    ),
                  ],
                ]}
              />
            </Panel>
          </div>
          <Panel
            title="Workload dùng role này"
            note="Theo lần chụp cấu hình gần nhất. Một role có thể được nhiều instance dùng chung."
          >
            {data.workloads.length === 0 ? (
              <div className="state empty">Chưa thấy instance nào dùng role này.</div>
            ) : (
              <ul className="plain">
                {data.workloads.map((item) => (
                  <li key={item.arn}>
                    <Arn value={item.arn} /> {item.state && <Tag>{item.state}</Tag>}
                  </li>
                ))}
              </ul>
            )}
          </Panel>
          <Panel title="IAM policy" note="Nội dung khai báo, không phải quyền hiệu lực.">
            <Load
              from={policies}
              isEmpty={(items) => items.length === 0}
              empty="Chưa chụp policy của role này."
            >
              {(items) => (
                <div className="stack">
                  {items.map((policy) => (
                    <details key={`${policy.policy_type}${policy.policy_arn}${policy.policy_name}`}>
                      <summary>
                        {POLICY_TYPES[policy.policy_type] ?? policy.policy_type}: {policy.policy_name}
                        {policy.policy_version && ` (${policy.policy_version})`}
                      </summary>
                      {policy.document ? (
                        <pre>{JSON.stringify(policy.document, null, 2)}</pre>
                      ) : (
                        <Unknown text="Không đọc được nội dung" />
                      )}
                      <p className="note">
                        Chụp lúc <Time value={policy.observed_at} />
                      </p>
                    </details>
                  ))}
                </div>
              )}
            </Load>
          </Panel>
          <History identity={id} />
        </>
      )}
    </Load>
  );
}

function History({ identity }: { identity: string }) {
  const dataset = useDataset();
  const pager = usePager(identity);
  const events = useApi<Page<EventItem>>(
    `/events${query({ dataset, identity_id: identity, cursor: pager.cursor, limit: 10 })}`,
  );
  return (
    <Panel title="Lịch sử hoạt động">
      <Load from={events} isEmpty={(page) => page.items.length === 0} empty="Chưa có sự kiện nào.">
        {(page) => (
          <>
            <EventTable items={page.items} />
            <Pager pager={pager} next={page.next_cursor} />
          </>
        )}
      </Load>
    </Panel>
  );
}

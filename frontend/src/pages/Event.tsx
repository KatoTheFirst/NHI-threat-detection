import { Link, useParams } from "react-router";

import { type EventItem, type Outcome, query } from "../api";
import { JOB_SOURCES, note, OUTCOMES } from "../labels";
import {
  Arn,
  Facts,
  IdentityLink,
  Load,
  PageTitle,
  Panel,
  TableBox,
  Tag,
  Time,
  Unknown,
  useApi,
  useDataset,
  useLink,
} from "../ui";

const TONES: Record<Outcome, string> = { succeeded: "", denied: "warn", failed: "warn", unknown: "" };

export const OutcomeTag = ({ value }: { value: Outcome }) => (
  <Tag tone={TONES[value]}>{OUTCOMES[value]}</Tag>
);

export function EventTable({ items }: { items: EventItem[] }) {
  const link = useLink();
  const related = items.some((item) => item.relation);
  return (
    <TableBox label="Sự kiện">
      <thead>
        <tr>
          <th>Thời điểm</th>
          {related && <th>Quan hệ</th>}
          <th>API</th>
          <th>Kết quả</th>
          <th>Tài nguyên</th>
          <th>Nguồn</th>
          <th>Log gốc</th>
        </tr>
      </thead>
      <tbody>
        {items.map((item) => (
          <tr key={item.event_id}>
            <td>
              <Time value={item.occurred_at} />
            </td>
            {related && (
              <td>{item.relation === "trigger" ? <Tag tone="bad">Gây cảnh báo</Tag> : "Cùng phiên"}</td>
            )}
            <td>{item.event_name ?? <Unknown />}</td>
            <td>
              <OutcomeTag value={item.outcome} />
            </td>
            <td className="long">{item.resource_name ?? <Unknown />}</td>
            <td>{item.vpc_endpoint_id ?? item.source_ip_address ?? <Unknown />}</td>
            <td>
              <Link to={link(`events/${item.event_id}`)}>Xem log</Link>
            </td>
          </tr>
        ))}
      </tbody>
    </TableBox>
  );
}

export function EventPage() {
  const { id = "" } = useParams();
  const dataset = useDataset();
  const event = useApi<EventItem>(`/events/${id}${query({ dataset })}`);
  return (
    <>
      <PageTitle title="Log gốc" />
      <Load from={event}>
        {(data) => (
          <>
            <Panel title="Trường đã chuẩn hóa">
              <Facts
                items={[
                  ["Event ID", <code key="id">{data.event_id}</code>],
                  [
                    "Danh tính",
                    <IdentityLink
                      key="identity"
                      id={data.identity_id}
                      name={data.identity_id ? "Xem role" : "Chưa rõ"}
                    />,
                  ],
                  ["Xảy ra lúc", <Time key="at" value={data.occurred_at} />],
                  ["Tiếp nhận lúc", <Time key="in" value={data.received_at} />],
                  ["API", `${data.event_source ?? "?"} / ${data.event_name ?? "?"}`],
                  ["IAM action", data.iam_actions.map((item) => item.action).join(", ") || null],
                  ["Kết quả", <OutcomeTag key="out" value={data.outcome} />],
                  ["Mã lỗi", data.error_code ?? "Không có"],
                  ["Tài nguyên", data.resource_name],
                  ["IP nguồn", data.source_ip_address],
                  ["VPC endpoint", data.vpc_endpoint_id],
                  ["User agent", data.user_agent],
                ]}
              />
              {Object.keys(data.unknown_fields).length > 0 && (
                <p className="note">
                  Trường chưa xác định:{" "}
                  {Object.entries(data.unknown_fields)
                    .map(([field, reason]) => `${field} (${note(reason)})`)
                    .join(", ")}
                  .
                </p>
              )}
            </Panel>
            <Panel
              title="Bản ghi CloudTrail đã lưu"
              note="Token đã bị xóa và access key đã được băm trước khi lưu. Phần còn lại giữ nguyên như đã nhận."
            >
              <Facts
                items={[
                  [
                    "Lần thu thập",
                    data.collection_job && (
                      <>
                        {JOB_SOURCES[data.collection_job.source] ?? data.collection_job.source},{" "}
                        <Time value={data.collection_job.started_at} />
                      </>
                    ),
                  ],
                  ["Phiên bản chuẩn hóa", data.normalizer_version],
                  ["Nguồn", <Arn key="ref" value={data.source_ref} />],
                  ["SHA-256", <Arn key="sha" value={data.payload_sha256} />],
                ]}
              />
              <pre>{JSON.stringify(data.payload, null, 2)}</pre>
            </Panel>
          </>
        )}
      </Load>
    </>
  );
}

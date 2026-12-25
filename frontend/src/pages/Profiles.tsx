import { type FormEvent, useState } from "react";
import { Link, useParams } from "react-router";

import {
  api,
  type IdentityDetail,
  type Permissions,
  type Profile,
  type ProfileInput,
  type Scope,
} from "../api";
import { note, PROFILE_STATUS } from "../labels";
import {
  Arn,
  ErrorBox,
  Load,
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

export function ProfilePage() {
  const { id } = useParams();
  return id ? <Profiles key={id} id={id} /> : <Choose />;
}

function Choose() {
  const { list, pager } = useIdentities();
  const link = useLink();
  return (
    <>
      <PageTitle title="Hồ sơ nghiệp vụ" />
      <p className="note">Chọn một danh tính để xem, tạo hoặc duyệt hồ sơ.</p>
      <IdentityFilters />
      <Load from={list} isEmpty={(page) => page.items.length === 0} empty={NO_IDENTITY}>
        {(page) => (
          <>
            <TableBox label="Hồ sơ theo danh tính">
              <thead>
                <tr>
                  <th>Role</th>
                  <th>Đang hiệu lực</th>
                  <th>Bản nháp</th>
                </tr>
              </thead>
              <tbody>
                {page.items.map((row) => (
                  <tr key={row.id}>
                    <td className="main">
                      <Link to={link(`profiles/${row.id}`)}>{row.name}</Link>
                      <Arn value={row.arn} />
                    </td>
                    <td>{row.has_profile ? <Tag tone="good">Đã duyệt</Tag> : <Unknown text="Chưa có" />}</td>
                    <td>{row.has_draft_profile ? <Tag tone="warn">Chờ duyệt</Tag> : "Không có"}</td>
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

const EMPTY: ProfileInput = {
  purpose: "",
  scopes: [],
  expected_workloads: [],
  approved_cidrs: [],
  approved_vpc_endpoints: [],
  expected_user_agents: [],
  valid_from: null,
  valid_to: null,
};

function toInput(profile: Profile): ProfileInput {
  return Object.fromEntries(
    Object.keys(EMPTY).map((key) => [key, profile[key as keyof ProfileInput]]),
  ) as unknown as ProfileInput;
}

type Editing = { profile: Profile | null; start: ProfileInput } | null;

function Profiles({ id }: { id: string }) {
  const link = useLink();
  const identity = useApi<IdentityDetail>(`/identities/${id}`);
  const permissions = useApi<Permissions>(`/identities/${id}/permissions`);
  const versions = useApi<Profile[]>(`/identities/${id}/profiles`);
  const [editing, setEditing] = useState<Editing>(null);
  const suggestion = useAction();
  const refresh = () => {
    setEditing(null);
    versions.reload();
    identity.reload();
  };
  const suggest = () =>
    suggestion.run(async () => {
      await api(`/identities/${id}/profiles/suggest`, { method: "POST" });
      refresh();
    });
  return (
    <Load from={identity}>
      {(detail) => (
        <>
          <PageTitle title={`Hồ sơ nghiệp vụ: ${detail.identity.name}`}>
            <Link className="button" to={link(`identities/${id}`)}>
              Xem danh tính
            </Link>
            <button type="button" disabled={suggestion.busy} onClick={suggest}>
              Gợi ý từ dữ liệu quan sát
            </button>
            <button
              type="button"
              className="primary"
              onClick={() =>
                setEditing({
                  profile: null,
                  start: detail.active_profile
                    ? { ...toInput(detail.active_profile), valid_from: null, valid_to: null }
                    : EMPTY,
                })
              }
            >
              Tạo phiên bản mới
            </button>
          </PageTitle>
          {suggestion.error != null && <ErrorBox error={suggestion.error} />}
          {editing && (
            <Editor
              key={editing.profile?.id ?? "new"}
              identity={id}
              profile={editing.profile}
              start={editing.start}
              done={refresh}
              cancel={() => setEditing(null)}
            />
          )}
          <div className="split">
            <Panel
              title="Quyền theo nghiệp vụ"
              note="Expected: phạm vi con người đã xác nhận là cần cho công việc."
              className="expected"
            >
              {detail.active_profile ? (
                <>
                  <p>{detail.active_profile.purpose}</p>
                  <Scopes scopes={detail.active_profile.scopes} />
                </>
              ) : (
                <div className="state empty">Chưa có hồ sơ nào được duyệt.</div>
              )}
            </Panel>
            <Panel
              title="Quyền khai báo trong IAM"
              note="Declared: điều policy viết ra. Không phải quyền hiệu lực, cũng không phải quyền cần thiết."
              className="declared"
            >
              <Load
                from={permissions}
                isEmpty={(data) => data.declared.grants.length + data.declared.problems.length === 0}
                empty="Không khai báo quyền S3 nào trong phạm vi hỗ trợ."
              >
                {(data) => <Declared data={data} />}
              </Load>
            </Panel>
          </div>
          <Panel title="Lịch sử phiên bản">
            <Load
              from={versions}
              isEmpty={(items) => items.length === 0}
              empty="Chưa có phiên bản nào. Tạo mới hoặc dùng gợi ý từ dữ liệu quan sát."
            >
              {(items) => (
                <div className="stack">
                  {items.map((profile) => (
                    <Version
                      key={profile.id}
                      profile={profile}
                      hasCurrent={detail.active_profile !== null}
                      edit={() => setEditing({ profile, start: toInput(profile) })}
                      refresh={refresh}
                    />
                  ))}
                </div>
              )}
            </Load>
          </Panel>
        </>
      )}
    </Load>
  );
}

function Scopes({ scopes }: { scopes: Scope[] }) {
  if (scopes.length === 0) return <Unknown text="Chưa có phạm vi nào" />;
  return (
    <TableBox label="Phạm vi nghiệp vụ">
      <thead>
        <tr>
          <th>Action</th>
          <th>Bucket và prefix</th>
          <th>Điều kiện</th>
        </tr>
      </thead>
      <tbody>
        {scopes.map((scope, index) => (
          <tr key={index}>
            <td>{scope.action}</td>
            <td className="long">
              <code>{`${scope.bucket}/${scope.prefix}`}</code>
            </td>
            <td>
              {scope.utc_hour_start !== null && `${scope.utc_hour_start}–${scope.utc_hour_end} giờ UTC. `}
              {scope.workload_arn && `Chỉ ${scope.workload_arn.split("/")[1]}`}
              {scope.utc_hour_start === null && !scope.workload_arn && "Không"}
            </td>
          </tr>
        ))}
      </tbody>
    </TableBox>
  );
}

function Declared({ data }: { data: Permissions }) {
  const { declared } = data;
  return (
    <>
      {declared.problems.length > 0 && (
        <p className="notice warn">{declared.problems.map(note).join(". ")}.</p>
      )}
      {declared.grants.length > 0 && (
        <TableBox label="Quyền khai báo">
          <thead>
            <tr>
              <th>Action</th>
              <th>Tài nguyên</th>
              <th>Ghi chú</th>
            </tr>
          </thead>
          <tbody>
            {declared.grants.map((grant) => (
              <tr key={grant.action + grant.resource}>
                <td>{grant.action}</td>
                <td className="long">
                  <code>{grant.resource}</code>
                </td>
                <td>{grant.certain ? "" : grant.notes.map(note).join(", ")}</td>
              </tr>
            ))}
          </tbody>
        </TableBox>
      )}
      <p className="note">
        Chụp lúc <Time value={declared.observed_at} />. Chưa xét SCP, RCP, resource-based policy và
        session policy.
      </p>
    </>
  );
}

function Version({
  profile,
  hasCurrent,
  edit,
  refresh,
}: {
  profile: Profile;
  hasCurrent: boolean;
  edit: () => void;
  refresh: () => void;
}) {
  const { busy, error, run } = useAction();
  const [confirming, setConfirming] = useState(false);
  const send = (path: string, body?: unknown) =>
    run(async () => {
      await api(`/profiles/${profile.id}/${path}`, { method: "POST", body });
      refresh();
    });
  const ready = profile.purpose.trim() !== "" && profile.scopes.length > 0;
  const basis = profile.suggestion_basis;
  return (
    <details open={profile.status === "draft"}>
      <summary>
        Phiên bản {profile.version}{" "}
        <Tag tone={{ draft: "warn", approved: "good", retired: "" }[profile.status]}>
          {PROFILE_STATUS[profile.status]}
        </Tag>{" "}
        {profile.origin === "suggested" && <Tag>Do hệ thống gợi ý</Tag>}
      </summary>
      <p>{profile.purpose || <Unknown text="Chưa điền mục đích" />}</p>
      {profile.origin === "suggested" && basis.scopes && (
        <div className="notice">
          <strong>Căn cứ gợi ý, chưa phải phạm vi được xác nhận.</strong> {basis.warning}
          <ul className="plain">
            {basis.scopes.slice(0, 8).map((item) => (
              <li key={item.action + item.bucket + item.prefix}>
                {item.action} <code>{`${item.bucket}/${item.prefix}`}</code>:{" "}
                {item.source === "observed_events" ? `${item.events} sự kiện đã quan sát` : "từ policy"}
              </li>
            ))}
          </ul>
        </div>
      )}
      <Scopes scopes={profile.scopes} />
      <p className="note">
        {[
          `${profile.expected_workloads.length} workload`,
          profile.approved_cidrs.length > 0 && `mạng ${profile.approved_cidrs.join(", ")}`,
          profile.approved_vpc_endpoints.length > 0 &&
            `endpoint ${profile.approved_vpc_endpoints.join(", ")}`,
        ]
          .filter(Boolean)
          .join(" · ")}
      </p>
      {profile.approved_at && (
        <p className="note">
          Duyệt bởi {profile.approver_ref} lúc <Time value={profile.approved_at} />. Hiệu lực từ{" "}
          <Time value={profile.valid_from} />
          {profile.valid_to && (
            <>
              {" "}
              đến <Time value={profile.valid_to} />
            </>
          )}
        </p>
      )}
      {error != null && <ErrorBox error={error} retry={refresh} />}
      {profile.status === "draft" && (
        <div className="actions">
          <button type="button" onClick={edit}>
            Chỉnh sửa
          </button>
          {confirming ? (
            <>
              <span>
                {hasCurrent
                  ? "Hồ sơ đang hiệu lực sẽ kết thúc và được thay bằng bản này."
                  : "Bản này sẽ được dùng để đối chiếu sự kiện."}
              </span>
              <button
                type="button"
                className="primary"
                disabled={busy}
                onClick={() =>
                  send("approve", { revision: profile.revision, replace_current: hasCurrent })
                }
              >
                Xác nhận duyệt
              </button>
              <button type="button" className="quiet" onClick={() => setConfirming(false)}>
                Hủy
              </button>
            </>
          ) : (
            <button type="button" className="primary" disabled={!ready} onClick={() => setConfirming(true)}>
              Phê duyệt
            </button>
          )}
          {!ready && <span className="note">Cần mục đích và ít nhất một phạm vi.</span>}
        </div>
      )}
      {profile.status === "approved" && (
        <button type="button" disabled={busy} onClick={() => send("retire")}>
          Kết thúc hiệu lực
        </button>
      )}
    </details>
  );
}

const ACTIONS = [
  "s3:GetObject",
  "s3:GetObjectVersion",
  "s3:PutObject",
  "s3:DeleteObject",
  "s3:DeleteObjectVersion",
  "s3:ListBucket",
];
const NEW_SCOPE: Scope = {
  action: "s3:GetObject",
  bucket: "",
  prefix: "",
  workload_arn: null,
  utc_hour_start: null,
  utc_hour_end: null,
};
const LISTS = [
  ["expected_workloads", "Workload được dùng role (ARN của instance, mỗi dòng một giá trị)"],
  ["approved_cidrs", "Dải mạng đã duyệt (CIDR, mỗi dòng một giá trị)"],
  ["approved_vpc_endpoints", "VPC endpoint đã duyệt (mỗi dòng một giá trị)"],
  ["expected_user_agents", "User agent dự kiến, chỉ để tham khảo (mỗi dòng một mẫu)"],
] as const;

const toLocal = (value: string | null) => (value ? new Date(value).toISOString().slice(0, 16) : "");
const toUtc = (value: string) => (value ? `${value}:00Z` : null);
const lines = (text: string) => [...new Set(text.split("\n").map((s) => s.trim()).filter(Boolean))];
const hour = (value: string) => (value === "" ? null : Number(value));

function Editor({
  identity,
  profile,
  start,
  done,
  cancel,
}: {
  identity: string;
  profile: Profile | null;
  start: ProfileInput;
  done: () => void;
  cancel: () => void;
}) {
  const [purpose, setPurpose] = useState(start.purpose);
  const [scopes, setScopes] = useState<Scope[]>(start.scopes.length ? start.scopes : [NEW_SCOPE]);
  const [lists, setLists] = useState(
    () =>
      Object.fromEntries(LISTS.map(([key]) => [key, start[key].join("\n")])) as Record<
        (typeof LISTS)[number][0],
        string
      >,
  );
  const [from, setFrom] = useState(toLocal(start.valid_from));
  const [to, setTo] = useState(toLocal(start.valid_to));
  const { busy, error, run } = useAction();
  const change = (index: number, part: Partial<Scope>) =>
    setScopes((rows) => rows.map((row, i) => (i === index ? { ...row, ...part } : row)));
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      const body = {
        purpose,
        scopes: scopes.map((scope) => ({
          ...scope,
          prefix: scope.action === "s3:ListBucket" ? "" : scope.prefix,
        })),
        ...Object.fromEntries(LISTS.map(([key]) => [key, lines(lists[key])])),
        valid_from: toUtc(from),
        valid_to: toUtc(to),
      };
      if (profile) {
        await api(`/profiles/${profile.id}`, {
          method: "PUT",
          body: { ...body, revision: profile.revision },
        });
      } else {
        await api(`/identities/${identity}/profiles`, { method: "POST", body });
      }
      done();
    });
  };
  return (
    <Panel
      title={profile ? `Sửa bản nháp, phiên bản ${profile.version}` : "Phiên bản mới"}
      note="Lưu thành bản nháp. Chỉ hồ sơ được duyệt mới dùng để đối chiếu."
    >
      <form onSubmit={submit} className="form">
        <label>
          Mục đích nghiệp vụ
          <textarea rows={2} value={purpose} maxLength={4000} onChange={(e) => setPurpose(e.target.value)} />
        </label>
        <fieldset>
          <legend>Phạm vi được phép</legend>
          {scopes.map((scope, index) => (
            <div className="scope" key={index}>
              <label>
                Action
                <select value={scope.action} onChange={(e) => change(index, { action: e.target.value })}>
                  {ACTIONS.map((action) => (
                    <option key={action}>{action}</option>
                  ))}
                </select>
              </label>
              <label>
                Bucket
                <input value={scope.bucket} required onChange={(e) => change(index, { bucket: e.target.value })} />
              </label>
              <label>
                Prefix, có dấu / ở cuối
                <input
                  value={scope.prefix}
                  disabled={scope.action === "s3:ListBucket"}
                  onChange={(e) => change(index, { prefix: e.target.value })}
                />
              </label>
              <label className="short">
                Từ giờ UTC
                <input
                  type="number"
                  min={0}
                  max={23}
                  value={scope.utc_hour_start ?? ""}
                  required={scope.utc_hour_end !== null}
                  onChange={(e) => change(index, { utc_hour_start: hour(e.target.value) })}
                />
              </label>
              <label className="short">
                Đến giờ UTC
                <input
                  type="number"
                  min={1}
                  max={24}
                  value={scope.utc_hour_end ?? ""}
                  required={scope.utc_hour_start !== null}
                  onChange={(e) => change(index, { utc_hour_end: hour(e.target.value) })}
                />
              </label>
              <label>
                Chỉ cho workload
                <select
                  value={scope.workload_arn ?? ""}
                  onChange={(e) => change(index, { workload_arn: e.target.value || null })}
                >
                  <option value="">Mọi workload</option>
                  {[...new Set([...lines(lists.expected_workloads), scope.workload_arn ?? ""])]
                    .filter(Boolean)
                    .map((arn) => (
                      <option key={arn} value={arn}>
                        {arn.split("/")[1] ?? arn}
                      </option>
                    ))}
                </select>
              </label>
              <button
                type="button"
                className="quiet"
                onClick={() => setScopes((rows) => rows.filter((_, i) => i !== index))}
              >
                Xóa dòng
              </button>
            </div>
          ))}
          <button type="button" onClick={() => setScopes((rows) => [...rows, NEW_SCOPE])}>
            Thêm phạm vi
          </button>
        </fieldset>
        <div className="grid2">
          {LISTS.map(([key, label]) => (
            <label key={key}>
              {label}
              <textarea
                rows={3}
                className="mono"
                value={lists[key]}
                onChange={(e) => setLists((old) => ({ ...old, [key]: e.target.value }))}
              />
            </label>
          ))}
          <label>
            Hiệu lực từ (UTC). Bỏ trống: từ lúc duyệt
            <input type="datetime-local" value={from} onChange={(e) => setFrom(e.target.value)} />
          </label>
          <label>
            Hiệu lực đến (UTC). Bỏ trống: không giới hạn
            <input type="datetime-local" value={to} onChange={(e) => setTo(e.target.value)} />
          </label>
        </div>
        {error != null && <ErrorBox error={error} />}
        <div className="actions">
          <button type="submit" className="primary" disabled={busy}>
            Lưu bản nháp
          </button>
          <button type="button" className="quiet" onClick={cancel}>
            Hủy
          </button>
        </div>
      </form>
    </Panel>
  );
}

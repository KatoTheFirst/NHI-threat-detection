import { type FormEvent, useState } from "react";

import { api, type BaselineSettings, type Collection, query, type Settings } from "../api";
import { ErrorBox, Facts, Load, PageTitle, Panel, Time, useAction, useApi, useDataset } from "../ui";
import { APP_MODES } from "../labels";
import { CollectionPanel } from "./Overview";

const FIELDS: [keyof BaselineSettings, string, string, number, number][] = [
  ["min_events", "Số sự kiện tối thiểu", "Cho mỗi đặc trưng trước khi so tính mới", 10, 10000],
  ["min_active_days", "Số ngày hoạt động tối thiểu", "Trong giai đoạn học", 2, 60],
  ["min_slot_samples", "Số mẫu tối thiểu mỗi khung giờ", "Trước khi so tần suất", 3, 60],
  ["z_threshold", "Ngưỡng z", "Cao hơn thì ít tín hiệu tần suất hơn", 2, 10],
  ["min_excess", "Chênh lệch tối thiểu", "Số yêu cầu vượt trung vị", 1, 10000],
  ["stale_after_days", "Baseline cũ sau (ngày)", "Ghi giới hạn khi vượt quá", 7, 365],
];

export function SettingsPage() {
  const dataset = useDataset();
  const settings = useApi<Settings>("/settings");
  const collection = useApi<Collection>(`/collection${query({ dataset })}`, [settings.data?.revision]);
  return (
    <>
      <PageTitle title="Cài đặt" />
      <Load from={settings}>
        {(data) => (
          <div className="stack">
            <Problems data={data} />
            <Form key={data.revision} data={data} reload={settings.reload} />
          </div>
        )}
      </Load>
      <Load from={collection}>{(data) => <CollectionPanel collection={data} />}</Load>
      {collection.data && collection.data.checkpoints.length > 0 && (
        <Panel title="Checkpoint CloudTrail">
          <Facts
            items={collection.data.checkpoints.map((item) => [
              item.prefix,
              <>
                Đọc tiếp từ {item.resume_date}, cập nhật <Time value={item.updated_at} />
              </>,
            ])}
          />
        </Panel>
      )}
    </>
  );
}

function Problems({ data }: { data: Settings }) {
  return (
    <Panel title={`Đang chạy ở ${APP_MODES[data.app_mode]}`}>
      <p className="note">
        Mỗi chế độ dùng một database riêng nên số liệu không trộn lẫn. Đổi bằng APP_MODE trong .env rồi khởi
        động lại.
      </p>
      {data.problems.length > 0 && (
        <div className="notice warn">
          <strong>Cấu hình cần xem lại:</strong>
          <ul className="plain">
            {data.problems.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      )}
    </Panel>
  );
}

function Form({ data, reload }: { data: Settings; reload: () => void }) {
  const [mode, setMode] = useState(data.collection_mode);
  const [baseline, setBaseline] = useState(data.baseline);
  const { busy, error, run } = useAction();
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      await api("/settings", {
        method: "PUT",
        body: { collection_mode: mode, baseline, revision: data.revision },
      });
      reload();
    });
  };
  const { connection } = data;
  return (
    <form onSubmit={submit} className="form">
      <div className="split">
        <Panel title="Chế độ thu thập">
          <fieldset className="choices">
            <legend className="visually-hidden">Chế độ thu thập</legend>
            <label className="check">
              <input type="radio" name="mode" checked={mode === "aws"} onChange={() => setMode("aws")} />
              Cho phép đọc AWS khi máy chủ đã bật
            </label>
            <label className="check">
              <input type="radio" name="mode" checked={mode === "offline"} onChange={() => setMode("offline")} />
              Ngoại tuyến, chặn mọi lệnh đọc AWS
            </label>
          </fieldset>
          <p className={data.aws_active ? "notice" : "notice warn"}>
            <strong>{data.aws_active ? "Đang cho phép đọc AWS." : "Đang không đọc AWS."}</strong>{" "}
            {!data.aws_enabled_in_env &&
              "Máy chủ chưa bật AWS_COLLECTION_ENABLED trong .env, nên lựa chọn ở đây chưa có tác dụng."}
          </p>
        </Panel>
        <Panel
          title="Kết nối AWS"
          note="Chỉ xem. Credential nằm trong AWS profile trên máy chủ, không bao giờ được gửi tới trình duyệt."
        >
          <Facts
            items={[
              ["Account", connection.account ? <code>{connection.account}</code> : "Chưa cấu hình"],
              ["Region", connection.regions.join(", ") || "Chưa cấu hình"],
              ["Bucket CloudTrail", connection.cloudtrail_bucket_configured ? "Đã cấu hình" : "Chưa cấu hình"],
              ["Organization trail", connection.organization_trail ? "Có" : "Không"],
            ]}
          />
        </Panel>
      </div>
      <Panel
        title="Tham số baseline"
        note="Áp dụng cho baseline dựng sau khi lưu. Baseline đã có giữ tham số riêng. Các giá trị chưa được hiệu chỉnh trên dữ liệu thật."
      >
        <div className="grid3">
          {FIELDS.map(([key, label, help, min, max]) => (
            <label key={key}>
              {label}
              <input
                type="number"
                min={min}
                max={max}
                step={key === "z_threshold" ? 0.1 : 1}
                required
                value={Number.isNaN(baseline[key]) ? "" : baseline[key]}
                onChange={(event) => setBaseline({ ...baseline, [key]: event.target.valueAsNumber })}
              />
              <span className="note">
                {help}. Mặc định {data.baseline_defaults[key]}
              </span>
            </label>
          ))}
        </div>
        {error != null && <ErrorBox error={error} retry={reload} />}
        <div className="actions">
          <button type="submit" className="primary" disabled={busy}>
            Lưu cài đặt
          </button>
          <button type="button" onClick={() => setBaseline(data.baseline_defaults)}>
            Dùng mặc định
          </button>
          {data.updated_by && (
            <span className="note">
              Sửa gần nhất bởi {data.updated_by} lúc <Time value={data.updated_at} />
            </span>
          )}
        </div>
      </Panel>
    </form>
  );
}

import {
  type DependencyList,
  type ReactNode,
  useCallback,
  useEffect,
  useState,
} from "react";
import { Link, useParams } from "react-router";

import { api, type Priority } from "./api";
import { describeError, PRIORITIES } from "./labels";

// Dữ liệu

export interface Loaded<T> {
  data: T | undefined;
  error: unknown;
  loading: boolean;
  reload: () => void;
}

/** path là null thì chưa gọi. Dữ liệu cũ của path khác không bao giờ được hiển thị. */
export function useApi<T>(path: string | null, deps: DependencyList = []): Loaded<T> {
  const [state, setState] = useState<{ path: string | null; data?: T; error?: unknown }>({ path: null });
  const [version, setVersion] = useState(0);
  const [pending, setPending] = useState(true);
  useEffect(() => {
    if (path === null) return;
    const controller = new AbortController();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- đánh dấu đang tải cho lần gọi mới
    setPending(true);
    api<T>(path, { signal: controller.signal })
      .then((data) => setState({ path, data }))
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setState({ path, error });
      })
      .finally(() => {
        if (!controller.signal.aborted) setPending(false);
      });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- deps do nơi gọi quyết định
  }, [path, version, ...deps]);
  const reload = useCallback(() => setVersion((value) => value + 1), []);
  const fresh = state.path === path;
  return {
    data: fresh ? state.data : undefined,
    error: fresh ? state.error : undefined,
    loading: pending || !fresh,
    reload,
  };
}

/** Trạng thái tải, lỗi và rỗng dùng chung cho mọi vùng dữ liệu. */
export function Load<T>({
  from,
  empty,
  isEmpty,
  children,
}: {
  from: Loaded<T>;
  empty?: ReactNode;
  isEmpty?: (data: T) => boolean;
  children: (data: T) => ReactNode;
}) {
  if (from.error) return <ErrorBox error={from.error} retry={from.reload} />;
  if (from.data === undefined) {
    return (
      <div className="state" role="status">
        <span className="spinner" aria-hidden /> Đang tải…
      </div>
    );
  }
  if (isEmpty?.(from.data)) return <div className="state empty">{empty}</div>;
  return <>{children(from.data)}</>;
}

export function ErrorBox({ error, retry }: { error: unknown; retry?: () => void }) {
  const { title, detail } = describeError(error);
  return (
    <div className="state error" role="alert">
      <strong>{title}</strong>
      <span>{detail}</span>
      {retry && (
        <button type="button" onClick={retry}>
          Thử lại
        </button>
      )}
    </div>
  );
}

// Đường dẫn trong dataset

export function useDataset(): string {
  return useParams().dataset ?? "";
}

export function useLink(): (path: string) => string {
  const dataset = useDataset();
  return (path) => `/d/${encodeURIComponent(dataset)}/${path}`;
}

// Khối hiển thị

export function PageTitle({ title, children }: { title: string; children?: ReactNode }) {
  useEffect(() => {
    document.title = `${title} · NHI Threat Detection`;
  }, [title]);
  return (
    <header className="page-title">
      <h1>{title}</h1>
      {children && <div className="actions">{children}</div>}
    </header>
  );
}

export function Panel({
  title,
  note,
  actions,
  children,
  className = "",
}: {
  title: string;
  note?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`panel ${className}`}>
      <div className="panel-head">
        <h2>{title}</h2>
        {actions}
      </div>
      {note && <p className="note">{note}</p>}
      {children}
    </section>
  );
}

export function TableBox({ children, label }: { children: ReactNode; label: string }) {
  return (
    <div className="table-box" role="region" aria-label={label} tabIndex={0}>
      <table>{children}</table>
    </div>
  );
}

const PRIORITY_ICONS: Record<Priority, string> = {
  critical: "M8 1l7 13H1z",
  high: "M8 2l6 6-6 6-6-6z",
  medium: "M3 3h10v10H3z",
  low: "M8 3a5 5 0 100 10A5 5 0 008 3z",
  info: "M8 3a5 5 0 100 10A5 5 0 008 3zm0 2a3 3 0 110 6 3 3 0 010-6z",
};

/** Hình dạng và chữ mang ý nghĩa, màu chỉ hỗ trợ. */
export function PriorityTag({ value }: { value: Priority }) {
  return (
    <span className={`priority ${value}`}>
      <svg viewBox="0 0 16 16" aria-hidden>
        <path d={PRIORITY_ICONS[value]} fillRule="evenodd" />
      </svg>
      {PRIORITIES[value]}
    </span>
  );
}

export function Tag({ children, tone = "" }: { children: ReactNode; tone?: string }) {
  return <span className={`tag ${tone}`}>{children}</span>;
}

export function Arn({ value }: { value: string }) {
  return (
    <code className="arn" title={value}>
      {value}
    </code>
  );
}

export function Facts({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="facts">
      {items.map(([name, value]) => (
        <div key={name}>
          <dt>{name}</dt>
          <dd>{value ?? <Unknown />}</dd>
        </div>
      ))}
    </dl>
  );
}

export const Unknown = ({ text = "Chưa rõ" }: { text?: string }) => (
  <span className="unknown">{text}</span>
);

export function IdentityLink({ id, name }: { id: string | null; name: string }) {
  const link = useLink();
  return id ? <Link to={link(`identities/${id}`)}>{name}</Link> : <Unknown text={name} />;
}

const DATE = new Intl.DateTimeFormat("vi-VN", {
  dateStyle: "short",
  timeStyle: "medium",
  timeZone: "UTC",
});
const DAY = new Intl.DateTimeFormat("vi-VN", { dateStyle: "short", timeZone: "UTC" });

/** Mọi thời gian hiển thị theo UTC, trùng với CloudTrail và khung giờ trong hồ sơ. */
export function Time({ value }: { value: string | null | undefined }) {
  if (!value) return <Unknown text="Chưa có" />;
  return (
    <time dateTime={value} className="time">
      {DATE.format(new Date(value))} UTC
    </time>
  );
}
export const day = (value: string) => DAY.format(new Date(value));
export const number = (value: number) => value.toLocaleString("vi-VN");

// Danh sách theo cursor

export function usePager(key: string) {
  const [state, setState] = useState<{ key: string; stack: string[] }>({ key, stack: [] });
  const stack = state.key === key ? state.stack : []; // đổi bộ lọc thì về trang đầu
  return {
    cursor: stack.at(-1),
    page: stack.length + 1,
    next: (cursor: string) => setState({ key, stack: [...stack, cursor] }),
    back: () => setState({ key, stack: stack.slice(0, -1) }),
  };
}

export function Pager({
  pager,
  next,
}: {
  pager: ReturnType<typeof usePager>;
  next: string | null;
}) {
  if (pager.page === 1 && !next) return null;
  return (
    <nav className="pager" aria-label="Phân trang">
      <button type="button" disabled={pager.page === 1} onClick={pager.back}>
        Trang trước
      </button>
      <span>Trang {pager.page}</span>
      <button type="button" disabled={!next} onClick={() => next && pager.next(next)}>
        Trang sau
      </button>
    </nav>
  );
}

/** Chạy một thao tác ghi, giữ trạng thái bận và lỗi gần nhất. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const run = async (task: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await task();
    } catch (problem) {
      setError(problem);
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, run };
}

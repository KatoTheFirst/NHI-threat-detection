import { useCallback, useEffect, useState } from "react";
import {
  Navigate,
  NavLink,
  Outlet,
  Route,
  Routes,
  useLocation,
  useNavigate,
} from "react-router";

import { api, ApiError, type Dataset, SESSION_LOST, type Settings } from "./api";
import { APP_MODES, MODES } from "./labels";
import { AlertDetailPage, AlertsPage } from "./pages/Alerts";
import { BehaviorPage } from "./pages/Behavior";
import { EventPage } from "./pages/Event";
import { IdentitiesPage, IdentityPage } from "./pages/Identities";
import { Login } from "./pages/Login";
import { OverviewPage } from "./pages/Overview";
import { ProfilePage } from "./pages/Profiles";
import { SettingsPage } from "./pages/Settings";
import { ErrorBox, Load, useApi, useDataset } from "./ui";

type Session = { actor: string } | "none" | "loading" | { error: unknown };

export function App() {
  const [session, setSession] = useState<Session>("loading");
  const check = useCallback(() => {
    api<{ actor: string }>("/auth/session")
      .then(setSession)
      .catch((error: unknown) =>
        setSession(error instanceof ApiError && error.status === 401 ? "none" : { error }),
      );
  }, []);
  useEffect(() => {
    check();
    const lost = () => setSession("none");
    window.addEventListener(SESSION_LOST, lost);
    return () => window.removeEventListener(SESSION_LOST, lost);
  }, [check]);

  if (session === "loading") {
    return (
      <div className="state full" role="status">
        <span className="spinner" aria-hidden /> Đang tải…
      </div>
    );
  }
  if (session === "none") return <Login onDone={setSession} />;
  if ("error" in session) {
    return (
      <div className="full">
        <ErrorBox error={session.error} retry={check} />
      </div>
    );
  }
  const logout = async () => {
    await api("/auth/logout", { method: "POST" }).catch(() => undefined);
    setSession("none");
  };
  return (
    <Routes>
      <Route path="/" element={<Start />} />
      <Route path="/d/:dataset" element={<Shell actor={session.actor} logout={logout} />}>
        <Route index element={<Navigate to="overview" replace />} />
        <Route path="overview" element={<OverviewPage />} />
        <Route path="identities" element={<IdentitiesPage />} />
        <Route path="identities/:id" element={<IdentityPage />} />
        <Route path="alerts" element={<AlertsPage />} />
        <Route path="alerts/:id" element={<AlertDetailPage />} />
        <Route path="events/:id" element={<EventPage />} />
        <Route path="profiles/:id?" element={<ProfilePage />} />
        <Route path="behavior/:id?" element={<BehaviorPage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="overview" replace />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

function Start() {
  const datasets = useApi<Dataset[]>("/datasets");
  const settings = useApi<Settings>("/settings");
  return (
    <main className="full">
      <Load
        from={datasets}
        isEmpty={(items) => items.length === 0}
        empty={
          <>
            <strong>Chưa có dữ liệu</strong>
            {settings.data && <span>Đang chạy ở {APP_MODES[settings.data.app_mode]}.</span>}
            <span>
              Chép tệp CloudTrail (.json hoặc .json.gz) vào thư mục dưới đây. Dịch vụ nền sẽ tự nhập và phân
              tích trong khoảng nửa phút.
            </span>
            <code className="command">private/inbox/ten-dataset/</code>
            <span>
              Để đọc từ AWS, xem docs/AWS_SETUP.md. Để xem thử với dữ liệu Synthetic, đặt APP_MODE=demo
              trong .env rồi khởi động lại.
            </span>
            <button type="button" onClick={datasets.reload}>
              Tải lại
            </button>
          </>
        }
      >
        {(items) => <Navigate to={`/d/${encodeURIComponent(items[0]!.name)}/overview`} replace />}
      </Load>
    </main>
  );
}

const NAV = [
  ["overview", "Tổng quan", "M3 12h7V3H3zm0 9h7v-6H3zm11 0h7v-9h-7zm0-18v6h7V3z"],
  ["alerts", "Cảnh báo", "M12 3l10 18H2zm-1 7v5h2v-5zm0 6.5v2h2v-2z"],
  ["identities", "Danh tính", "M12 12a4 4 0 100-8 4 4 0 000 8zm-8 9a8 8 0 0116 0z"],
  ["profiles", "Hồ sơ nghiệp vụ", "M6 2h9l5 5v15H6zm3 9v2h8v-2zm0 4v2h8v-2z"],
  ["behavior", "Hồ sơ hành vi", "M3 13h4l3-8 4 14 3-6h4v2h-3l-4 8-4-14-2 6H3z"],
  ["settings", "Cài đặt", "M4 6h10v2H4zm13-1h3v4h-3zM4 11h3v4H4zm6 1h10v2H10zM4 18h10v2H4zm13-1h3v4h-3z"],
] as const;

const THEMES = { system: "Theo hệ thống", light: "Sáng", dark: "Tối" } as const;
type Theme = keyof typeof THEMES;

function useTheme(): [Theme, (theme: Theme) => void] {
  const [theme, setTheme] = useState<Theme>(() => {
    const saved = localStorage.getItem("nhi-theme");
    return saved === "light" || saved === "dark" ? saved : "system";
  });
  useEffect(() => {
    if (theme === "system") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = theme;
    localStorage.setItem("nhi-theme", theme);
  }, [theme]);
  return [theme, setTheme];
}

function Shell({ actor, logout }: { actor: string; logout: () => void }) {
  const dataset = useDataset();
  const datasets = useApi<Dataset[]>("/datasets");
  const settings = useApi<Settings>("/settings");
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const [theme, setTheme] = useTheme();
  const current = datasets.data?.find((item) => item.name === dataset);
  useEffect(() => {
    // Có ngoặc nhọn: trình duyệt mới trả Promise, React sẽ tưởng đó là hàm dọn dẹp.
    window.scrollTo(0, 0);
  }, [pathname]);
  return (
    <div className="shell">
      <a className="skip" href="#content">
        Tới nội dung
      </a>
      <aside className="rail">
        <div className="brand">
          <img src="/icon.svg" alt="" width="28" height="28" />
          <span>
            NHI Threat <br />
            Detection
          </span>
        </div>
        <nav aria-label="Chính">
          {NAV.map(([path, label, icon]) => (
            <NavLink key={path} to={`/d/${encodeURIComponent(dataset)}/${path}`}>
              <svg viewBox="0 0 24 24" aria-hidden>
                <path d={icon} fillRule="evenodd" />
              </svg>
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="rail-foot">
          <label>
            Giao diện
            <select value={theme} onChange={(event) => setTheme(event.target.value as Theme)}>
              {Object.entries(THEMES).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          {settings.data && <span>{APP_MODES[settings.data.app_mode]}</span>}
          <span>Đăng nhập: {actor}</span>
          <button type="button" onClick={logout}>
            Đăng xuất
          </button>
        </div>
      </aside>
      <div className="body">
        <div className={`source ${current?.mode ?? ""}`}>
          <label>
            <span>Dataset</span>
            <select
              value={dataset}
              onChange={(event) => navigate(`/d/${encodeURIComponent(event.target.value)}/overview`)}
            >
              {!current && <option value={dataset}>{dataset}</option>}
              {datasets.data?.map((item) => (
                <option key={item.name} value={item.name}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>
          {current && (
            <p>
              <strong>{MODES[current.mode].label}</strong> {MODES[current.mode].note}
            </p>
          )}
        </div>
        <main id="content">
          {datasets.data && !current ? (
            <ErrorBox error={new ApiError(404, "not_found", "")} />
          ) : (
            <Outlet />
          )}
        </main>
      </div>
    </div>
  );
}

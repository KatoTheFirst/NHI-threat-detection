import { type FormEvent, useState } from "react";

import { api, ApiError } from "../api";
import { ErrorBox, useAction } from "../ui";

export function Login({ onDone }: { onDone: (session: { actor: string }) => void }) {
  const [token, setToken] = useState("");
  const { busy, error, run } = useAction();
  const wrong = error instanceof ApiError && error.status === 401;
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      const session = await api<{ actor: string }>("/auth/login", { method: "POST", body: { token } });
      setToken("");
      onDone(session);
    });
  };
  return (
    <main className="full">
      <form className="login" onSubmit={submit}>
        <img src="/icon.svg" alt="" width="40" height="40" />
        <h1>NHI Threat Detection</h1>
        <label>
          Token quản trị
          <input
            type="password"
            value={token}
            onChange={(event) => setToken(event.target.value)}
            autoComplete="current-password"
            aria-invalid={wrong}
            aria-describedby="token-help"
            required
            autoFocus
          />
        </label>
        <p id="token-help" className="note">
          Là giá trị <code>API_ADMIN_TOKEN</code> trong tệp <code>.env</code> trên máy chủ. Không nhập
          khóa AWS ở đây.
        </p>
        {wrong ? (
          <p className="field-error" role="alert">
            Token không đúng.
          </p>
        ) : (
          error != null && <ErrorBox error={error} />
        )}
        <button type="submit" className="primary" disabled={busy || !token}>
          {busy ? "Đang kiểm tra…" : "Đăng nhập"}
        </button>
        <p className="note">Phiên bản này chỉ dành cho máy cục bộ, có một vai trò quản trị.</p>
      </form>
    </main>
  );
}

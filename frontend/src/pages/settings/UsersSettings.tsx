import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import {
  usersApi,
  type AdminUser,
  type AdminUserCreate,
  type UserLimits,
  type UserRole,
} from "@/api/users";
import { useToast } from "@/components/Toast";
import { Badge, ErrorState, Loading } from "@/components/ui";
import { useCurrentUser } from "@/hooks/useCurrentUser";
import { useModules } from "@/hooks/useModules";

const QK = ["admin-users"] as const;

function randomPassword(): string {
  const chars = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  let out = "";
  for (let i = 0; i < 12; i++) out += chars[Math.floor(Math.random() * chars.length)];
  return out;
}

const DEFAULT_LIMITS: Record<UserRole, UserLimits> = {
  admin: {},
  editor: { max_projects: 20, max_uploads_per_day: 100, max_renders_per_day: 150, max_publishes_per_day: 60, max_ai_rub_month: 3000 },
  user: { max_projects: 5, max_uploads_per_day: 20, max_renders_per_day: 30, max_publishes_per_day: 15, max_ai_rub_month: 500 },
};

export function UsersSettings() {
  const { isAdmin } = useCurrentUser();
  const { data: modulesData } = useModules();
  const qc = useQueryClient();
  const toast = useToast();

  const query = useQuery({
    queryKey: QK,
    queryFn: usersApi.list,
    enabled: isAdmin,
  });

  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<UserRole>("user");
  const [limits, setLimits] = useState<UserLimits>(DEFAULT_LIMITS.user);
  const [restrictModules, setRestrictModules] = useState(false);
  const [selectedModules, setSelectedModules] = useState<string[]>([
    "series",
    "ai_analysis",
    "ai_montage",
    "subtitles",
    "publishing",
  ]);
  const [notes, setNotes] = useState("");

  const [editing, setEditing] = useState<AdminUser | null>(null);
  const [resetTarget, setResetTarget] = useState<{ id: number; username: string } | null>(null);
  const [resetPw, setResetPw] = useState("");

  const allModules = modulesData?.modules ?? [];

  const create = useMutation({
    mutationFn: (body: AdminUserCreate) => usersApi.create(body),
    onSuccess: (u) => {
      toast.success(`Пользователь «${u.username}» создан`);
      setUsername("");
      setDisplayName("");
      setPassword("");
      setNotes("");
      qc.invalidateQueries({ queryKey: QK });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не удалось создать пользователя"),
  });

  const update = useMutation({
    mutationFn: ({ id, body }: { id: number; body: Parameters<typeof usersApi.update>[1] }) =>
      usersApi.update(id, body),
    onSuccess: (u) => {
      toast.success(`Права «${u.username}» обновлены`);
      setEditing(null);
      qc.invalidateQueries({ queryKey: QK });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не удалось обновить пользователя"),
  });

  const resetPassword = useMutation({
    mutationFn: ({ id, pw }: { id: number; pw: string }) => usersApi.resetPassword(id, pw, true),
    onSuccess: (u) => {
      toast.success(`Пароль «${u.username}» обновлён, старые сессии сброшены`);
      setResetTarget(null);
      setResetPw("");
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не удалось сменить пароль"),
  });

  const remove = useMutation({
    mutationFn: (id: number) => usersApi.remove(id),
    onSuccess: () => {
      toast.success("Пользователь удалён");
      qc.invalidateQueries({ queryKey: QK });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не удалось удалить"),
  });

  if (!isAdmin) {
    return (
      <div className="panel">
        <strong>Доступ ограничен</strong>
        <p className="muted" style={{ marginTop: 6 }}>
          Управление пользователями, ролями и лимитами доступно только администратору.
        </p>
      </div>
    );
  }

  const toggleMod = (id: string, list: string[], setter: (v: string[]) => void) => {
    setter(list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
  };

  const setNum = (key: keyof UserLimits, val: string, current: UserLimits, setter: (v: UserLimits) => void) => {
    const n = parseInt(val, 10);
    const next = { ...current };
    if (!val.trim() || Number.isNaN(n) || n <= 0) delete next[key];
    else next[key] = n;
    setter(next);
  };

  const users = query.data?.users ?? [];

  return (
    <div style={{ display: "grid", gap: 16 }}>
      <div className="panel" style={{ display: "grid", gap: 14 }}>
        <div>
          <h3 style={{ margin: 0 }}>Пользователи, роли и лимиты</h3>
          <p className="muted" style={{ margin: "4px 0 0", fontSize: 13 }}>
            У каждого пользователя — свой изолированный кабинет (проекты, видео, клипы, лента, аккаунты и профили браузера),
            дневные лимиты и доступные модули. Администратор видит всё и задаёт правила.
          </p>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!username.trim() || !password.trim()) return;
            create.mutate({
              username: username.trim(),
              display_name: displayName.trim() || username.trim(),
              password,
              role,
              limits: role === "admin" ? {} : limits,
              allowed_modules: restrictModules ? selectedModules : null,
              notes: notes.trim(),
            });
          }}
          style={{
            display: "grid",
            gap: 10,
            padding: 14,
            borderRadius: 10,
            background: "var(--surface-2, rgba(255,255,255,0.03))",
            border: "1px solid var(--border)",
          }}
        >
          <strong style={{ fontSize: 14 }}>Создать пользователя</strong>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: 8 }}>
            <label className="field">
              <span>Логин (латиница)</span>
              <input
                className="input"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="alex"
                required
              />
            </label>
            <label className="field">
              <span>Имя в кабинете</span>
              <input
                className="input"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="Алексей"
              />
            </label>
            <label className="field">
              <span>Пароль</span>
              <div style={{ display: "flex", gap: 4 }}>
                <input
                  className="input mono"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="мин. 4 символа"
                  required
                />
                <button
                  type="button"
                  className="btn ghost sm"
                  onClick={() => setPassword(randomPassword())}
                  title="Сгенерировать пароль"
                >
                  🎲
                </button>
              </div>
            </label>
            <label className="field">
              <span>Роль</span>
              <select
                className="input"
                value={role}
                onChange={(e) => {
                  const r = e.target.value as UserRole;
                  setRole(r);
                  setLimits(DEFAULT_LIMITS[r]);
                }}
              >
                <option value="user">Пользователь (свой кабинет)</option>
                <option value="editor">Монтажёр (расширенные лимиты)</option>
                <option value="admin">Администратор (полный доступ)</option>
              </select>
            </label>
          </div>

          {role !== "admin" ? (
            <>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))", gap: 8 }}>
                <label className="field">
                  <span>Макс. проектов</span>
                  <input
                    className="input"
                    type="number"
                    min={0}
                    value={limits.max_projects ?? ""}
                    placeholder="без лимита"
                    onChange={(e) => setNum("max_projects", e.target.value, limits, setLimits)}
                  />
                </label>
                <label className="field">
                  <span>Загрузок / день</span>
                  <input
                    className="input"
                    type="number"
                    min={0}
                    value={limits.max_uploads_per_day ?? ""}
                    placeholder="без лимита"
                    onChange={(e) => setNum("max_uploads_per_day", e.target.value, limits, setLimits)}
                  />
                </label>
                <label className="field">
                  <span>Рендеров / день</span>
                  <input
                    className="input"
                    type="number"
                    min={0}
                    value={limits.max_renders_per_day ?? ""}
                    placeholder="без лимита"
                    onChange={(e) => setNum("max_renders_per_day", e.target.value, limits, setLimits)}
                  />
                </label>
                <label className="field">
                  <span>Публикаций / день</span>
                  <input
                    className="input"
                    type="number"
                    min={0}
                    value={limits.max_publishes_per_day ?? ""}
                    placeholder="без лимита"
                    onChange={(e) => setNum("max_publishes_per_day", e.target.value, limits, setLimits)}
                  />
                </label>
                <label className="field">
                  <span>Лимит ИИ (₽/мес)</span>
                  <input
                    className="input"
                    type="number"
                    min={0}
                    value={limits.max_ai_rub_month ?? ""}
                    placeholder="без лимита"
                    onChange={(e) => setNum("max_ai_rub_month", e.target.value, limits, setLimits)}
                  />
                </label>
              </div>

              <div style={{ display: "grid", gap: 6 }}>
                <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}>
                  <input
                    type="checkbox"
                    checked={restrictModules}
                    onChange={(e) => setRestrictModules(e.target.checked)}
                  />
                  Ограничить доступные модули (если снято — доступны все включённые в сервисе)
                </label>
                {restrictModules && allModules.length > 0 ? (
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                    {allModules.map((m) => (
                      <label
                        key={m.id}
                        style={{
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 5,
                          fontSize: 12,
                          padding: "4px 8px",
                          borderRadius: 6,
                          border: "1px solid var(--border)",
                          background: selectedModules.includes(m.id) ? "rgba(123,108,255,0.16)" : "transparent",
                          cursor: "pointer",
                        }}
                      >
                        <input
                          type="checkbox"
                          checked={selectedModules.includes(m.id)}
                          onChange={() => toggleMod(m.id, selectedModules, setSelectedModules)}
                        />
                        {m.name}
                      </label>
                    ))}
                  </div>
                ) : null}
              </div>
            </>
          ) : null}

          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <input
              className="input"
              style={{ flex: 1, minWidth: 200 }}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Заметка для себя (необязательно)"
            />
            <button type="submit" className="btn primary" disabled={create.isPending || !username.trim() || !password.trim()}>
              {create.isPending ? "Создаю…" : "+ Создать пользователя"}
            </button>
          </div>
        </form>
      </div>

      {/* Список пользователей */}
      {query.isLoading ? (
        <Loading />
      ) : query.isError ? (
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      ) : users.length === 0 ? (
        <div className="panel muted" style={{ fontSize: 13 }}>
          Пользователей пока нет — работает только вход по токену владельца. Создайте первого выше.
        </div>
      ) : (
        <div style={{ display: "grid", gap: 10 }}>
          {users.map((u) => (
            <div key={u.id} className="panel" style={{ display: "grid", gap: 8 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <strong>{u.display_name}</strong>
                  <span className="mono muted" style={{ fontSize: 12 }}>@{u.username}</span>
                  <Badge status={u.is_active ? "ok" : "failed"}>
                    {u.is_active ? u.role_label : "заблокирован"}
                  </Badge>
                  {u.allowed_modules !== null ? (
                    <span className="muted" style={{ fontSize: 12 }}>модулей: {u.allowed_modules.length}</span>
                  ) : (
                    <span className="muted" style={{ fontSize: 12 }}>все модули</span>
                  )}
                </div>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <button type="button" className="btn sm" onClick={() => setEditing(u)}>
                    Права и лимиты
                  </button>
                  <button
                    type="button"
                    className="btn sm"
                    onClick={() => {
                      setResetTarget({ id: u.id, username: u.username });
                      setResetPw(randomPassword());
                    }}
                  >
                    Сменить пароль
                  </button>
                  <button
                    type="button"
                    className="btn ghost sm"
                    onClick={() => update.mutate({ id: u.id, body: { is_active: !u.is_active } })}
                  >
                    {u.is_active ? "Отключить" : "Включить"}
                  </button>
                  <button
                    type="button"
                    className="btn ghost sm"
                    onClick={() => {
                      if (window.confirm(`Удалить пользователя @${u.username}?`)) remove.mutate(u.id);
                    }}
                  >
                    Удалить
                  </button>
                </div>
              </div>

              <div className="muted" style={{ fontSize: 12.5, display: "flex", gap: 14, flexWrap: "wrap" }}>
                <span>Проекты: <b>{u.usage.projects ?? 0}</b>{u.limits.max_projects ? ` / ${u.limits.max_projects}` : ""}</span>
                <span>Загрузки сегодня: <b>{u.usage.uploads_today ?? 0}</b>{u.limits.max_uploads_per_day ? ` / ${u.limits.max_uploads_per_day}` : ""}</span>
                <span>Рендеры сегодня: <b>{u.usage.renders_today ?? 0}</b>{u.limits.max_renders_per_day ? ` / ${u.limits.max_renders_per_day}` : ""}</span>
                <span>Публикации сегодня: <b>{u.usage.publishes_today ?? 0}</b>{u.limits.max_publishes_per_day ? ` / ${u.limits.max_publishes_per_day}` : ""}</span>
                {u.limits.max_ai_rub_month ? <span>ИИ лимит: <b>{u.limits.max_ai_rub_month} ₽/мес</b></span> : null}
                <span>Аккаунты: <b>{u.usage.accounts ?? 0}</b></span>
                {u.last_login_at ? <span>Последний вход: {u.last_login_at}</span> : <span>Ещё не заходил</span>}
              </div>
              {u.notes ? <div className="muted" style={{ fontSize: 12 }}>Заметка: {u.notes}</div> : null}
            </div>
          ))}
        </div>
      )}

      {/* Инлайн-редактирование прав */}
      {editing ? (
        <div className="panel" style={{ display: "grid", gap: 10, borderColor: "var(--accent)" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <strong>Редактирование @{editing.username}</strong>
            <button type="button" className="btn ghost sm" onClick={() => setEditing(null)}>Закрыть</button>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 8 }}>
            <label className="field">
              <span>Имя</span>
              <input
                className="input"
                value={editing.display_name}
                onChange={(e) => setEditing({ ...editing, display_name: e.target.value })}
              />
            </label>
            <label className="field">
              <span>Роль</span>
              <select
                className="input"
                value={editing.role}
                onChange={(e) => setEditing({ ...editing, role: e.target.value as UserRole })}
              >
                <option value="user">Пользователь</option>
                <option value="editor">Монтажёр</option>
                <option value="admin">Администратор</option>
              </select>
            </label>
            <label className="field">
              <span>Макс. проектов</span>
              <input
                className="input"
                type="number"
                value={editing.limits.max_projects ?? ""}
                onChange={(e) =>
                  setNum("max_projects", e.target.value, editing.limits, (lim) => setEditing({ ...editing, limits: lim }))
                }
              />
            </label>
            <label className="field">
              <span>Загрузок / день</span>
              <input
                className="input"
                type="number"
                value={editing.limits.max_uploads_per_day ?? ""}
                onChange={(e) =>
                  setNum("max_uploads_per_day", e.target.value, editing.limits, (lim) => setEditing({ ...editing, limits: lim }))
                }
              />
            </label>
            <label className="field">
              <span>Рендеров / день</span>
              <input
                className="input"
                type="number"
                value={editing.limits.max_renders_per_day ?? ""}
                onChange={(e) =>
                  setNum("max_renders_per_day", e.target.value, editing.limits, (lim) => setEditing({ ...editing, limits: lim }))
                }
              />
            </label>
            <label className="field">
              <span>Публикаций / день</span>
              <input
                className="input"
                type="number"
                value={editing.limits.max_publishes_per_day ?? ""}
                onChange={(e) =>
                  setNum("max_publishes_per_day", e.target.value, editing.limits, (lim) => setEditing({ ...editing, limits: lim }))
                }
              />
            </label>
            <label className="field">
              <span>ИИ ₽/мес</span>
              <input
                className="input"
                type="number"
                value={editing.limits.max_ai_rub_month ?? ""}
                onChange={(e) =>
                  setNum("max_ai_rub_month", e.target.value, editing.limits, (lim) => setEditing({ ...editing, limits: lim }))
                }
              />
            </label>
          </div>
          <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}>
            <input
              type="checkbox"
              checked={editing.allowed_modules !== null}
              onChange={(e) =>
                setEditing({
                  ...editing,
                  allowed_modules: e.target.checked ? ["series", "ai_analysis", "ai_montage", "subtitles", "publishing"] : null,
                })
              }
            />
            Ограничить модули списком
          </label>
          {editing.allowed_modules !== null ? (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
              {allModules.map((m) => (
                <label
                  key={m.id}
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 5,
                    fontSize: 12,
                    padding: "4px 8px",
                    borderRadius: 6,
                    border: "1px solid var(--border)",
                    background: editing.allowed_modules?.includes(m.id) ? "rgba(123,108,255,0.16)" : "transparent",
                    cursor: "pointer",
                  }}
                >
                  <input
                    type="checkbox"
                    checked={Boolean(editing.allowed_modules?.includes(m.id))}
                    onChange={() =>
                      toggleMod(m.id, editing.allowed_modules ?? [], (next) =>
                        setEditing({ ...editing, allowed_modules: next }),
                      )
                    }
                  />
                  {m.name}
                </label>
              ))}
            </div>
          ) : null}
          <div style={{ display: "flex", gap: 8 }}>
            <button
              type="button"
              className="btn primary sm"
              disabled={update.isPending}
              onClick={() =>
                update.mutate({
                  id: editing.id,
                  body: {
                    display_name: editing.display_name,
                    role: editing.role,
                    limits: editing.limits,
                    allowed_modules: editing.allowed_modules,
                    clear_allowed_modules: editing.allowed_modules === null,
                    notes: editing.notes,
                  },
                })
              }
            >
              Сохранить изменения
            </button>
            <button type="button" className="btn ghost sm" onClick={() => setEditing(null)}>
              Отмена
            </button>
          </div>
        </div>
      ) : null}

      {/* Сброс пароля */}
      {resetTarget ? (
        <div className="panel" style={{ display: "grid", gap: 10, borderColor: "var(--accent)" }}>
          <strong>Новый пароль для @{resetTarget.username}</strong>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <input
              className="input mono"
              style={{ flex: 1, minWidth: 200 }}
              value={resetPw}
              onChange={(e) => setResetPw(e.target.value)}
            />
            <button
              type="button"
              className="btn primary sm"
              disabled={resetPassword.isPending || resetPw.length < 4}
              onClick={() => resetPassword.mutate({ id: resetTarget.id, pw: resetPw })}
            >
              Установить пароль
            </button>
            <button type="button" className="btn ghost sm" onClick={() => setResetTarget(null)}>
              Отмена
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}

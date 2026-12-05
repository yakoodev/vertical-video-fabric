import type { ReactNode } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { ApiError } from "@/api/client";
import { modulesApi, modulesKey } from "@/api/modules";
import { useToast } from "@/components/Toast";
import { EmptyState, Loading } from "@/components/ui";
import { useModules } from "@/hooks/useModules";
import { useWorkspacePrefs } from "@/lib/workspacePrefs";

/** Панель или кнопка модуля: выключен — не рендерится вовсе (и не шлёт запросов). */
export function ModuleOnly({ id, children }: { id: string; children: ReactNode }) {
  const { on } = useModules();
  return on(id) ? <>{children}</> : null;
}

/** Страница модуля: модуль выключен — подсказка или включение в один клик (FABRIC 2.0). */
export function RequireModule({ id, children }: { id: string; children: ReactNode }) {
  const { on, ready, data, isLoading } = useModules();
  const { uiV2 } = useWorkspacePrefs();
  const qc = useQueryClient();
  const toast = useToast();

  const mod = data?.modules.find((m) => m.id === id);
  const name = mod?.name ?? id;
  const locked = mod?.locked === "env";

  const enable = useMutation({
    mutationFn: () => modulesApi.set({ [id]: true }, true),
    onSuccess: (view) => {
      qc.setQueryData(modulesKey, view);
      void qc.invalidateQueries();
      toast.success(`Включено: ${name}`);
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не удалось включить"),
  });

  if (isLoading) return <Loading />; // одна короткая проверка, чтобы страница не дёргала выключенный модуль
  if (ready(id) || on(id)) return <>{children}</>;

  if (!uiV2) {
    return (
      <EmptyState
        icon="⏸"
        title={`Модуль «${name}» выключен`}
        hint="Включить можно в настройках — данные модуля сохранены."
        actions={
          <Link className="btn" to="/settings/modules">
            Настройки → Модули
          </Link>
        }
      />
    );
  }

  const depsOff = (mod?.blocked_by ?? []).map((depId) => data?.modules.find((m) => m.id === depId)?.name ?? depId);
  const hint = locked
    ? "Возможность зафиксирована переменной окружения (env) — включить можно только там."
    : depsOff.length
      ? `Данные сохранены. Вместе с ней включатся зависимости: ${depsOff.join(", ")}.`
      : "Данные сохранены. Включите возможность прямо здесь — раздел откроется сразу.";

  return (
    <EmptyState
      icon="⏸"
      title={`Возможность «${name}» выключена`}
      hint={hint}
      actions={
        <div className="req-mod-acts">
          {!locked ? (
            <button
              type="button"
              className="btn primary"
              disabled={enable.isPending}
              onClick={() => enable.mutate()}
            >
              {enable.isPending ? "Включаю…" : "Включить и открыть"}
            </button>
          ) : null}
          <Link className="btn ghost" to="/settings/modules">
            Все возможности
          </Link>
        </div>
      }
    />
  );
}

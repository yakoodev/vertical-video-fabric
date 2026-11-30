import { useQuery, useQueryClient } from "@tanstack/react-query";
import { agentGuardApi, EMPTY_GUARD, type AgentGuard } from "@/api/agentGuard";
import { ApiError } from "@/api/client";
import { useToast } from "@/components/Toast";
import { useClipRevision } from "@/pages/workspace/preview/MontagePlayer";

const guardKey = (planId: number | null | undefined) => ["agent-guard", planId ?? 0] as const;

/**
 * 🔒 Замки для агентов и закрепления человека открытого клипа (app/human_edits.py).
 * Закрепления сервер пишет сам при каждой правке владельца — `watch` перечитывает их по ревизии клипа
 * (включать в одном месте редактора: остальные берут тот же кэш).
 */
export function useAgentGuard(planId: number | null | undefined, { watch = false }: { watch?: boolean } = {}) {
  const qc = useQueryClient();
  const toast = useToast();
  const query = useQuery({
    queryKey: guardKey(planId),
    queryFn: () => agentGuardApi.get(planId as number),
    enabled: Boolean(planId),
    staleTime: 2000,
  });
  useClipRevision(planId ?? null, () => void qc.invalidateQueries({ queryKey: guardKey(planId) }), watch && Boolean(planId));
  const guard: AgentGuard = query.data ?? EMPTY_GUARD;

  const apply = (call: Promise<AgentGuard>, done?: string) =>
    call
      .then((next) => {
        qc.setQueryData(guardKey(planId), next);
        if (done) toast.success(done);
      })
      .catch((e) => toast.error(e instanceof ApiError ? e.message : "Не удалось сохранить замок"));

  return {
    guard,
    /** Запереть/отпереть слой или дорожку для агентов. */
    setLock: (target: { layer_id?: string; track?: string }, locked: boolean) =>
      planId ? apply(agentGuardApi.lock(planId, { ...target, locked })) : Promise.resolve(),
    /** Снять закрепление (все пути слоя, если `paths` нет): агент снова может их менять. */
    unpin: (layerId: string, paths?: string[]) =>
      planId ? apply(agentGuardApi.unpin(planId, layerId, paths)) : Promise.resolve(),
  };
}

import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { clipGroupsApi, type RenderFilter } from "@/api/clipGroups";
import { clipsApi } from "@/api/clips";
import { qk } from "@/api/keys";
import type { Clip } from "@/api/types";
import { ApiError } from "@/api/client";
import { useToast } from "@/components/Toast";
import { ClipCard } from "@/components/ClipCard";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { PublishDialog } from "@/components/PublishDialog";
import { UploadClipButton } from "@/components/UploadClipButton";
import { useModuleOn } from "@/hooks/useModules";
import { useWorkspacePrefs } from "@/lib/workspacePrefs";
import { EmptyState, ErrorState, Loading, PageHead } from "@/components/ui";

const PAGE = 60;

/** Все готовые ролики всех проектов страницами («Публикации и аккаунты → Готовые ролики»). Клипы одного проекта и видео — ClipGrid. */
export function ReadyClipsPage({ embedded }: { embedded?: boolean } = {}) {
  const qc = useQueryClient();
  const toast = useToast();
  const { uiV2 } = useWorkspacePrefs();
  const [filter, setFilter] = useState<RenderFilter>("all");
  const [showDuplicates, setShowDuplicates] = useState(false);
  const query = useInfiniteQuery({
    queryKey: [...qk.clips(), "pages", filter],
    queryFn: ({ pageParam }) => clipGroupsApi.renders(filter, pageParam, PAGE),
    initialPageParam: 0,
    getNextPageParam: (last) => (last.offset + last.items.length < last.total ? last.offset + last.items.length : undefined),
  });
  const [toDelete, setToDelete] = useState<Clip | null>(null);
  const [toPublish, setToPublish] = useState<Clip | null>(null);
  const publishingOn = useModuleOn("publishing"); // app/modules.py
  const rawItems = query.data?.pages.flatMap((p) => p.items) ?? [];
  const first = query.data?.pages[0];
  const { items, extraCountById } = useMemo(() => {
    if (!uiV2 || showDuplicates) return { items: rawItems, extraCountById: new Map<number, number>() };
    const seen = new Map<string, Clip>();
    const counts = new Map<number, number>();
    const out: Clip[] = [];
    for (const c of rawItems) {
      const key = c.clip_plan_id ? `plan:${c.clip_plan_id}` : `id:${c.id}`;
      const existing = seen.get(key);
      if (!existing) {
        seen.set(key, c);
        out.push(c);
      } else {
        counts.set(existing.id, (counts.get(existing.id) ?? 0) + 1);
      }
    }
    return { items: out, extraCountById: counts };
  }, [rawItems, uiV2, showDuplicates]);

  const del = useMutation({
    mutationFn: (id: number) => clipsApi.remove(id),
    onSuccess: () => {
      toast.success("Клип удалён");
      setToDelete(null);
      void qc.invalidateQueries({ queryKey: qk.clips() });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Не удалось удалить"),
  });

  // Отсюда клип без проекта; в проект — кнопкой на его вкладке «Клипы».
  const uploadButton = <UploadClipButton />;

  return (
    <>
      {uploadButton && embedded ? (
        <div className="page-acts">
          <p className="muted">Клипы одного проекта — на его вкладке «Клипы».</p>
          {uploadButton}
        </div>
      ) : null}
      {embedded ? null : <PageHead title="Клипы" sub="Отрендеренные и загруженные клипы" actions={uploadButton} />}
      {query.isLoading ? (
        <Loading />
      ) : query.isError ? (
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      ) : !first?.counts.all ? (
        <EmptyState
          icon="✂️"
          title="Клипов пока нет"
          hint="Отрендерите черновики видео или загрузите готовый клип"
          actions={
            <Link className="btn primary" to="/projects">
              Все видео
            </Link>
          }
        />
      ) : (
        <>
        <div className="proj-toolbar">
          {(
            [
              ["all", "Все"],
              ["vertical", "Вертикальные"],
              ["horizontal", "Горизонтальные"],
              ["ready", "Готово"],
              ["published", "Опубликованные"],
              ["error", "Ошибка"],
            ] as const
          ).map(([key, label]) => {
            const n = first.counts[key];
            return key === "all" || n ? (
              <button
                key={key}
                className={`schip schip--${key === "ready" ? "done" : key === "published" ? "all" : key}${filter === key ? " active" : ""}`}
                onClick={() => setFilter(key)}
              >
                {label} <span className="schip-n">{n}</span>
              </button>
            ) : null;
          })}
          {uiV2 && rawItems.length > items.length ? (
            <button
              type="button"
              className={`schip${showDuplicates ? " active" : ""}`}
              onClick={() => setShowDuplicates((v) => !v)}
              title="Повторы одного клипа свернуты в одну карточку"
            >
              {showDuplicates ? "Свернуть дубли версий" : `Показать все дубли (+${rawItems.length - items.length})`}
            </button>
          ) : null}
        </div>
        <div className="card-grid clip-grid">
          {items.map((clip) => {
            const extra = extraCountById.get(clip.id) ?? 0;
            return (
              <ClipCard
                key={clip.id}
                clip={clip}
                actions={
                  <>
                    {clip.status === "succeeded" ? (
                      <a
                        className="btn sm"
                        href={`/media/clips/${clip.id}`}
                        download={`${(clip.title || `clip-${clip.id}`).replace(/[\\/:*?"<>|]/g, "_")}.mp4`}
                      >
                        Скачать
                      </a>
                    ) : null}
                    {publishingOn ? (
                      <button
                        className="btn primary sm"
                        disabled={clip.status !== "succeeded"}
                        onClick={() => setToPublish(clip)}
                      >
                        Опубликовать
                      </button>
                    ) : null}
                    {extra > 0 && clip.clip_plan_id ? (
                      <Link className="btn ghost sm" to={`/clips/${clip.clip_plan_id}`} title="Открыть все версии этого клипа">
                        +{extra} верс.
                      </Link>
                    ) : null}
                    <button className="btn danger-outline sm" onClick={() => setToDelete(clip)}>
                      Удалить
                    </button>
                  </>
                }
              />
            );
          })}
        </div>
        {query.hasNextPage ? (
          <div className="show-more">
            <button type="button" className="btn sm" disabled={query.isFetchingNextPage} onClick={() => query.fetchNextPage()}>
              {query.isFetchingNextPage ? "Загрузка…" : `Показать ещё (${first.total - items.length})`}
            </button>
          </div>
        ) : null}
        </>
      )}

      <ConfirmDialog
        open={Boolean(toDelete)}
        title="Удалить клип?"
        body="Файл клипа будет удалён. История публикаций сохранится."
        busy={del.isPending}
        onCancel={() => setToDelete(null)}
        onConfirm={() => toDelete && del.mutate(toDelete.id)}
      />
      {toPublish ? <PublishDialog clip={toPublish} onClose={() => setToPublish(null)} /> : null}
    </>
  );
}

import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { browserProfilesApi, type BrowserProfile, type BrowserPublishBody, type BrowserPublishPlatform } from "@/api/browserProfiles";
import { ApiError, request } from "@/api/client";
import type { FeedPage, FeedWork } from "@/api/feed";
import { useToast } from "@/components/Toast";

export function BrowserPublishModal({
  profile,
  onClose,
  onStarted,
}: {
  profile: BrowserProfile;
  onClose: () => void;
  onStarted: () => void;
}) {
  const toast = useToast();
  const [platform, setPlatform] = useState<BrowserPublishPlatform>("youtube");
  const [sourceMode, setSourceMode] = useState<"feed" | "host">("feed");
  const [workId, setWorkId] = useState("");
  const [variantId, setVariantId] = useState("");
  const [hostPath, setHostPath] = useState("");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [visibility, setVisibility] = useState<"public" | "unlisted" | "private">("public");
  const [draftOnly, setDraftOnly] = useState(true);

  const feedQ = useQuery({
    queryKey: ["feed-works-for-publish"],
    queryFn: () => request<FeedPage>("/api/feed?limit=30"),
    staleTime: 15_000,
  });

  const works = (feedQ.data?.items ?? []).filter((w) => w.cover_variant_id != null || (w.latest?.variants ?? 0) > 0);
  const selectedWork = works.find((w) => String(w.id) === workId);

  const workDetailQ = useQuery({
    queryKey: ["feed-work-detail-for-publish", workId],
    queryFn: () => request<FeedWork>(`/api/feed/works/${workId}`),
    enabled: Boolean(workId),
    staleTime: 15_000,
  });

  const variants = workDetailQ.data?.versions?.[0]?.variants ?? [];

  useEffect(() => {
    if (!selectedWork) return;
    if (!title.trim()) setTitle(selectedWork.title);
    if (variants.length > 0) {
      if (!variants.some((v) => String(v.id) === variantId)) {
        setVariantId(String(variants[0].id));
      }
    } else if (selectedWork.cover_variant_id != null) {
      setVariantId(String(selectedWork.cover_variant_id));
    }
  }, [selectedWork, variants, variantId, title]);

  const pub = useMutation({
    mutationFn: (body: BrowserPublishBody) => browserProfilesApi.publish(profile.id, body),
    onSuccess: (res) => {
      toast.success(`Задача публикации #${res.job.id} запущена (${res.job.platform})`);
      onStarted();
      onClose();
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Ошибка запуска публикации"),
  });

  return (
    <div
      style={{
        position: "fixed",
        inset: 0,
        zIndex: 9998,
        background: "rgba(10, 12, 18, 0.8)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: 16,
      }}
      onClick={onClose}
    >
      <form
        className="card"
        style={{ width: "min(620px, 95vw)", display: "grid", gap: 10, padding: 16 }}
        onClick={(e) => e.stopPropagation()}
        onSubmit={(e) => {
          e.preventDefault();
          const body: BrowserPublishBody = {
            platform,
            title: title.trim(),
            description: description.trim(),
            visibility,
            draft_only: draftOnly,
          };
          if (sourceMode === "feed") {
            if (!variantId) {
              toast.error("Выберите ролик из ленты VVF");
              return;
            }
            body.variant_id = Number(variantId);
          } else {
            if (!hostPath.trim()) {
              toast.error("Укажите путь к файлу на ПК");
              return;
            }
            body.host_path = hostPath.trim();
          }
          pub.mutate(body);
        }}
      >
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h3 style={{ margin: 0 }}>Опубликовать через профиль «{profile.name}»</h3>
          <button type="button" className="btn ghost sm" onClick={onClose}>
            ✕
          </button>
        </div>

        <div style={{ display: "grid", gap: 8, gridTemplateColumns: "1fr 1fr" }}>
          <label className="field">
            <span>Площадка</span>
            <select className="input" value={platform} onChange={(e) => setPlatform(e.target.value as BrowserPublishPlatform)}>
              <option value="youtube">YouTube Studio</option>
              <option value="tiktok">TikTok Studio</option>
              <option value="instagram">Instagram Reels</option>
            </select>
          </label>
          <label className="field">
            <span>Источник видео</span>
            <select className="input" value={sourceMode} onChange={(e) => setSourceMode(e.target.value as "feed" | "host")}>
              <option value="feed">Из ленты VVF</option>
              <option value="host">Файл на ПК (D:\...)</option>
            </select>
          </label>
        </div>

        {sourceMode === "feed" ? (
          <div style={{ display: "grid", gap: 8 }}>
            <label className="field">
              <span>Ролик из ленты</span>
              <select
                className="input"
                value={workId}
                onChange={(e) => {
                  setWorkId(e.target.value);
                  setVariantId("");
                }}
              >
                <option value="">— выберите работу из ленты —</option>
                {works.map((w) => (
                  <option key={w.id} value={w.id}>
                    #{w.id} {w.title} {w.latest?.name ? `· ${w.latest.name}` : ""}
                  </option>
                ))}
              </select>
            </label>
            {variants.length > 1 ? (
              <label className="field">
                <span>Вариант файла</span>
                <select className="input" value={variantId} onChange={(e) => setVariantId(e.target.value)}>
                  {variants.map((v) => (
                    <option key={v.id} value={v.id}>
                      #{v.id} {v.label || v.original_name}
                    </option>
                  ))}
                </select>
              </label>
            ) : null}
          </div>
        ) : (
          <label className="field">
            <span>Путь к видео на ПК</span>
            <input
              className="input"
              value={hostPath}
              onChange={(e) => setHostPath(e.target.value)}
              placeholder="D:\vvf-offload\memes\ep13\ep13.mp4"
            />
          </label>
        )}

        <label className="field">
          <span>Заголовок</span>
          <input className="input" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Заголовок ролика" />
        </label>

        <label className="field">
          <span>Описание и хэштеги</span>
          <textarea
            className="input"
            rows={4}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Описание и #хэштеги…"
          />
        </label>

        <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
          {platform === "youtube" ? (
            <label className="field" style={{ minWidth: 160 }}>
              <span>Доступ YouTube</span>
              <select
                className="input"
                value={visibility}
                onChange={(e) => setVisibility(e.target.value as "public" | "unlisted" | "private")}
              >
                <option value="public">Открытый (Public)</option>
                <option value="unlisted">По ссылке (Unlisted)</option>
                <option value="private">Личный (Private)</option>
              </select>
            </label>
          ) : null}
          <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}>
            <input type="checkbox" checked={draftOnly} onChange={(e) => setDraftOnly(e.target.checked)} />
            Только черновик (не нажимать «Опубликовать» — проверю на экране сам)
          </label>
        </div>

        <div className="muted" style={{ fontSize: 12 }}>
          Если вылезет вход, 2FA или капча — скрипт встанет на паузу «Нужен человек», ты откроешь экран профиля и нажмёшь «Продолжить».
        </div>

        <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
          <button type="button" className="btn ghost" onClick={onClose}>
            Отмена
          </button>
          <button type="submit" className="btn primary" disabled={pub.isPending}>
            {pub.isPending ? "Запускаю…" : draftOnly ? "Загрузить в черновик" : "Опубликовать"}
          </button>
        </div>
      </form>
    </div>
  );
}

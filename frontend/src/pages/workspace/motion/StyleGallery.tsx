/**
 * «Стили» — каталог визуальных стилей роликов (app/style_catalog.py): карточка — кадр-образец, вид и звук, можно/нельзя,
 * готовый промпт. Стиль выбирают клипу или проекту — его карточку получает ИИ-ассистент. Свои стили — тут же
 * (копия встроенного или с нуля); обновление сервиса их не трогает.
 */
import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import { styleCatalogApi, styleCatalogKeys, type CatalogStyle, type StyleDraft } from "@/api/styleCatalog";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { useToast } from "@/components/Toast";
import "@/styles/style-catalog.css";

const errText = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);
const NL = String.fromCharCode(10);
const ALL = "Все";

/** Кадр-образец или заглушка из палитры стиля (своя картинка ещё не загружена). */
function StyleFrame({ style, large = false }: { style: CatalogStyle; large?: boolean }) {
  if (style.frame_url) return <img className={`sty-frame${large ? " lg" : ""}`} src={style.frame_url} alt="" loading="lazy" />;
  const colors = style.palette.length ? style.palette : ["#2a2340", "#5b4b8a", "#8b5cf6"];
  const bg = `linear-gradient(160deg, ${colors.map((c, i) => `${c} ${Math.round((i / Math.max(1, colors.length - 1)) * 100)}%`).join(", ")})`;
  return (
    <div className={`sty-frame sty-frame-ph${large ? " lg" : ""}`} style={{ background: bg }} aria-hidden>
      <span>{style.name.slice(0, 1)}</span>
    </div>
  );
}

/** Галерея стилей: поиск, категории, карточки; выбор для клипа и проекта. */
export function StylesPanel({
  clipPlanId,
  onApplyCard,
}: {
  clipPlanId?: number | null;
  /** «Применить оформление» (apply_style) у карточек с пометкой apply — редактор сам сохраняет клип перед этим. */
  onApplyCard?: (cardId: string) => Promise<unknown> | void;
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const catalog = useQuery({ queryKey: styleCatalogKeys.all, queryFn: styleCatalogApi.list, staleTime: 60_000 });
  const choice = useQuery({
    queryKey: styleCatalogKeys.clip(clipPlanId ?? 0),
    queryFn: () => styleCatalogApi.clipStyle(clipPlanId!),
    enabled: Boolean(clipPlanId),
  });
  const [cat, setCat] = useState(ALL);
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<CatalogStyle | null>(null);
  const [editing, setEditing] = useState<{ base?: CatalogStyle; own?: CatalogStyle } | null>(null);
  const list = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (catalog.data?.styles ?? []).filter(
      (s) =>
        (cat === ALL || s.category === cat) &&
        (!needle || `${s.name} ${s.category} ${s.summary} ${s.look}`.toLowerCase().includes(needle)),
    );
  }, [catalog.data, cat, q]);
  const refreshChoice = () => {
    void qc.invalidateQueries({ queryKey: styleCatalogKeys.all });
  };
  const setClip = useMutation({
    mutationFn: (id: string | null) => styleCatalogApi.setClipStyle(clipPlanId!, id),
    onSuccess: (r) => {
      toast.success(r.clip ? "Стиль выбран для клипа — ассистент получит его карточку" : "Стиль клипа снят");
      refreshChoice();
    },
    onError: (e) => toast.error(errText(e, "Не удалось выбрать стиль")),
  });
  const setProject = useMutation({
    mutationFn: ({ projectId, id }: { projectId: number; id: string | null }) => styleCatalogApi.setProjectStyle(projectId, id),
    onSuccess: (r) => {
      toast.success(r.style_id ? "Стиль проекта выбран — клипы без своего стиля берут его" : "Стиль проекта снят");
      refreshChoice();
    },
    onError: (e) => toast.error(errText(e, "Не удалось выбрать стиль проекта")),
  });

  if (catalog.isLoading) return <div className="lib-panel muted">Загружаю стили…</div>;
  if (catalog.isError || !catalog.data) return <div className="lib-panel muted">Каталог стилей не загрузился</div>;
  const c = choice.data;
  return (
    <div className="lib-panel">
      <div className="sty-head">
        <input className="input lib-search" placeholder="Найти стиль…" value={q} onChange={(e) => setQ(e.target.value)} />
        <button type="button" className="btn sm" onClick={() => setEditing({})} title="Свой стиль: вид, звук, правила и кадр-образец">
          ＋ Свой
        </button>
      </div>
      {c?.effective ? (
        <div className="sty-current">
          Стиль {c.from === "clip" ? "клипа" : "проекта"}:{" "}
          <b>{catalog.data.styles.find((s) => s.id === c.effective)?.name ?? c.effective}</b>
        </div>
      ) : clipPlanId ? (
        <div className="sty-current muted">Стиль не выбран — ассистент монтирует по запросу и правилам проекта</div>
      ) : null}
      <div className="lib-cats">
        {[ALL, ...catalog.data.categories].map((k) => (
          <button key={k} type="button" className={`lib-cat${cat === k ? " on" : ""}`} onClick={() => setCat(k)}>
            {k}
          </button>
        ))}
      </div>
      <div className="sty-grid">
        {list.map((s) => (
          <button key={s.id} type="button" className={`sty-card${c?.effective === s.id ? " on" : ""}`} onClick={() => setOpen(s)} title={s.summary}>
            <StyleFrame style={s} />
            {c?.clip === s.id ? <span className="sty-mark">✓ клип</span> : c?.project === s.id ? <span className="sty-mark">проект</span> : null}
            <span className="sty-name">{s.name}</span>
            <span className="sty-cat muted">
              {s.category}
              {s.builtin ? "" : " · свой"}
            </span>
            <span className="sty-desc muted">{s.summary}</span>
          </button>
        ))}
        {!list.length ? <div className="muted">Ничего не нашлось</div> : null}
      </div>
      {open ? (
        <StyleDialog
          style={catalog.data.styles.find((s) => s.id === open.id) ?? open}
          director={catalog.data.director}
          technique={catalog.data.technique}
          firstFrameRule={catalog.data.first_frame_rule}
          choice={c}
          busy={setClip.isPending || setProject.isPending}
          onClose={() => setOpen(null)}
          onClip={clipPlanId ? (id) => setClip.mutate(id) : undefined}
          onProject={c?.project_id ? (id) => setProject.mutate({ projectId: c.project_id!, id }) : undefined}
          onApplyCard={onApplyCard}
          onCopy={(s) => {
            setOpen(null);
            setEditing({ base: s });
          }}
          onEdit={(s) => {
            setOpen(null);
            setEditing({ own: s });
          }}
        />
      ) : null}
      {editing ? (
        <StyleEditor
          categories={catalog.data.categories}
          base={editing.base}
          own={editing.own}
          onClose={() => setEditing(null)}
          onSaved={(s) => {
            setEditing(null);
            void qc.invalidateQueries({ queryKey: styleCatalogKeys.all }).then(() => setOpen(s));
          }}
        />
      ) : null}
    </div>
  );
}

function RuleList({ title, items, kind }: { title: string; items?: string[]; kind: "do" | "dont" | "note" }) {
  if (!items?.length) return null;
  return (
    <div className={`sty-rules sty-rules--${kind}`}>
      <strong>{title}</strong>
      <ul>
        {items.map((r) => (
          <li key={r}>{r}</li>
        ))}
      </ul>
    </div>
  );
}

/** Карточка стиля целиком: вид, звук, правила, промпт и действия. */
function StyleDialog({
  style,
  director,
  technique,
  firstFrameRule,
  choice,
  busy,
  onClose,
  onClip,
  onProject,
  onApplyCard,
  onCopy,
  onEdit,
}: {
  style: CatalogStyle;
  director: string;
  technique: string;
  firstFrameRule: string;
  choice?: { clip: string | null; project: string | null } | undefined;
  busy: boolean;
  onClose: () => void;
  onClip?: (id: string | null) => void;
  onProject?: (id: string | null) => void;
  onApplyCard?: (cardId: string) => Promise<unknown> | void;
  onCopy: (s: CatalogStyle) => void;
  onEdit: (s: CatalogStyle) => void;
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [applying, setApplying] = useState(false);
  const remove = useMutation({
    mutationFn: () => styleCatalogApi.remove(style.id),
    onSuccess: () => {
      toast.success(`Стиль «${style.name}» удалён`);
      void qc.invalidateQueries({ queryKey: styleCatalogKeys.all });
      onClose();
    },
    onError: (e) => toast.error(errText(e, "Не удалось удалить")),
  });
  const onClipNow = choice?.clip === style.id;
  const onProjectNow = choice?.project === style.id;
  const copyPrompt = async () => {
    try {
      await navigator.clipboard.writeText(style.prompt);
      toast.success("Промпт скопирован — вставь его ассистенту");
    } catch {
      toast.error("Не удалось скопировать — выдели текст вручную");
    }
  };
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal sty-dialog" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true">
        <div className="pub-head">
          <h3>{style.name}</h3>
          <button className="pub-x" title="Закрыть" onClick={onClose}>
            ×
          </button>
        </div>
        <div className="sty-dialog-body">
          <div className="sty-dialog-side">
            <StyleFrame style={style} large />
            <span className="muted sty-dialog-cat">
              {style.category}
              {style.builtin ? " · встроенный" : " · свой"}
            </span>
            {style.demo ? (
              <a className="btn ghost sm" href={style.demo} target={style.demo.startsWith("/") && !style.demo.startsWith("/media/") ? undefined : "_blank"} rel="noreferrer">
                ▶ Пример
              </a>
            ) : null}
          </div>
          <div className="sty-dialog-main">
            {style.summary ? <p className="sty-summary">{style.summary}</p> : null}
            {style.look ? (
              <p>
                <b>Вид.</b> {style.look}
              </p>
            ) : null}
            {style.sound ? (
              <p>
                <b>Звук.</b> {style.sound}
              </p>
            ) : null}
            <div className="sty-rules-row">
              <RuleList title="Делать" items={style.do} kind="do" />
              <RuleList title="Не делать" items={style.dont} kind="dont" />
            </div>
            {style.not?.length || style.camera ? (
              <div className="sty-rules-row">
                <RuleList title="Это НЕ" items={style.not} kind="note" />
                {style.camera ? (
                  <RuleList
                    title="Камера"
                    items={[
                      ...(style.camera.allowed ?? []).map((c) => `можно: ${c}`),
                      ...(style.camera.forbidden ?? []).map((c) => `нельзя: ${c}`),
                    ]}
                    kind="note"
                  />
                ) : null}
              </div>
            ) : null}
            <RuleList title="Грабли: проблема → исправление" items={style.pitfalls} kind="note" />
            <p className="sty-workflow">☝ {firstFrameRule}</p>
            {style.prompt ? (
              <div className="sty-prompt">
                <div className="sty-prompt-head">
                  <b>Промпт для ассистента</b>
                  <button type="button" className="btn ghost sm" onClick={() => void copyPrompt()}>
                    Скопировать
                  </button>
                </div>
                <p>{style.prompt}</p>
              </div>
            ) : null}
            <details className="sty-shared">
              <summary>Общие правила: режиссура и техника (для всех стилей)</summary>
              <pre>{`${director}${NL}${NL}${technique}`}</pre>
            </details>
          </div>
        </div>
        <div className="sty-dialog-foot">
          {onClip ? (
            <button type="button" className={`btn sm${onClipNow ? "" : " primary"}`} disabled={busy} onClick={() => onClip(onClipNow ? null : style.id)}>
              {onClipNow ? "Снять с клипа" : "Выбрать для клипа"}
            </button>
          ) : null}
          {onProject ? (
            <button type="button" className="btn sm" disabled={busy} onClick={() => onProject(onProjectNow ? null : style.id)}
                    title="Клипы проекта без своего стиля берут этот">
              {onProjectNow ? "Снять с проекта" : "Стиль проекта"}
            </button>
          ) : null}
          {style.apply && onApplyCard ? (
            <button
              type="button"
              className="btn sm"
              disabled={applying}
              title="Образ, субтитры, переход, фон и эффект одним нажатием (apply_style). Ctrl+Z откатит."
              onClick={async () => {
                setApplying(true);
                try {
                  await onApplyCard(style.apply!);
                } finally {
                  setApplying(false);
                }
              }}
            >
              {applying ? "Применяю…" : "Применить оформление"}
            </button>
          ) : null}
          <span className="sty-foot-gap" />
          {style.builtin ? (
            <button type="button" className="btn ghost sm" onClick={() => onCopy(style)} title="Своя версия: встроенный останется как есть">
              Сделать свою копию
            </button>
          ) : (
            <>
              <button type="button" className="btn ghost sm" onClick={() => onEdit(style)}>
                Изменить
              </button>
              <button type="button" className="btn ghost sm danger-outline" onClick={() => setConfirmDelete(true)}>
                Удалить
              </button>
            </>
          )}
        </div>
        <ConfirmDialog
          open={confirmDelete}
          title={`Удалить стиль «${style.name}»?`}
          body="Карточка и её кадр удалятся; у клипов и проектов, где он выбран, выбор снимется."
          busy={remove.isPending}
          onConfirm={() => remove.mutate()}
          onCancel={() => setConfirmDelete(false)}
        />
      </div>
    </div>
  );
}

const lines = (text: string) =>
  text
    .split(NL)
    .map((s) => s.trim())
    .filter(Boolean);

/** Свой стиль: с нуля, копией встроенного (base) или правка своего (own). */
function StyleEditor({
  categories,
  base,
  own,
  onClose,
  onSaved,
}: {
  categories: string[];
  base?: CatalogStyle;
  own?: CatalogStyle;
  onClose: () => void;
  onSaved: (s: CatalogStyle) => void;
}) {
  const toast = useToast();
  const from = own ?? base;
  const [name, setName] = useState(own ? own.name : base ? `${base.name} (своя версия)` : "");
  const [category, setCategory] = useState(from?.category ?? categories[0] ?? "");
  const [summary, setSummary] = useState(from?.summary ?? "");
  const [look, setLook] = useState(from?.look ?? "");
  const [sound, setSound] = useState(from?.sound ?? "");
  const [doText, setDo] = useState((from?.do ?? []).join(NL));
  const [dontText, setDont] = useState((from?.dont ?? []).join(NL));
  const [demo, setDemo] = useState(from?.demo ?? "");
  const [prompt, setPrompt] = useState(from?.prompt ?? "");
  const [frame, setFrame] = useState<File | null>(null);
  const save = useMutation({
    mutationFn: async () => {
      const body: StyleDraft = {
        name: name.trim(),
        category: category.trim(),
        summary,
        look,
        sound,
        do: lines(doText),
        dont: lines(dontText),
        demo: demo.trim(),
        prompt,
      };
      let saved = own ? await styleCatalogApi.update(own.id, body) : await styleCatalogApi.create({ ...body, ...(base ? { based_on: base.id } : {}) });
      if (frame) saved = await styleCatalogApi.uploadFrame(saved.id, frame);
      return saved;
    },
    onSuccess: (s) => {
      toast.success(own ? `Стиль «${s.name}» сохранён` : `Свой стиль «${s.name}» создан`);
      onSaved(s);
    },
    onError: (e) => toast.error(errText(e, "Не удалось сохранить стиль")),
  });
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal sty-dialog" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true">
        <div className="pub-head">
          <h3>{own ? "Свой стиль" : base ? `Своя версия: ${base.name}` : "Новый стиль"}</h3>
          <button className="pub-x" title="Закрыть" onClick={onClose}>
            ×
          </button>
        </div>
        <form
          className="sty-form"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <label className="field">
            <span>Название</span>
            <input className="input" value={name} onChange={(e) => setName(e.target.value)} required maxLength={80} />
          </label>
          <label className="field">
            <span>Категория</span>
            <input className="input" list="sty-cats" value={category} onChange={(e) => setCategory(e.target.value)} required maxLength={40} />
            <datalist id="sty-cats">
              {categories.map((k) => (
                <option key={k} value={k} />
              ))}
            </datalist>
          </label>
          <label className="field wide">
            <span>Коротко (одна фраза для карточки)</span>
            <input className="input" value={summary} onChange={(e) => setSummary(e.target.value)} maxLength={300} />
          </label>
          <label className="field wide">
            <span>Как выглядит: свет, цвет, фактура, кадр (не сюжет)</span>
            <textarea className="input" rows={3} value={look} onChange={(e) => setLook(e.target.value)} />
          </label>
          <label className="field wide">
            <span>Как звучит: голос, музыка, звуки</span>
            <textarea className="input" rows={2} value={sound} onChange={(e) => setSound(e.target.value)} />
          </label>
          <label className="field">
            <span>Делать (строка — правило)</span>
            <textarea className="input" rows={4} value={doText} onChange={(e) => setDo(e.target.value)} />
          </label>
          <label className="field">
            <span>Не делать (строка — правило)</span>
            <textarea className="input" rows={4} value={dontText} onChange={(e) => setDont(e.target.value)} />
          </label>
          <label className="field wide">
            <span>Промпт для ассистента</span>
            <textarea className="input" rows={3} value={prompt} onChange={(e) => setPrompt(e.target.value)}
                      placeholder="Смонтируй клип в этом стиле: … Сначала один кадр на утверждение, потом весь клип." />
          </label>
          <label className="field">
            <span>Пример (ссылка на клип или ленту)</span>
            <input className="input" value={demo} onChange={(e) => setDemo(e.target.value)} placeholder="/feed?work=12" maxLength={500} />
          </label>
          <label className="field">
            <span>Кадр-образец {from?.frame_url && !frame ? "(есть — новый заменит)" : ""}</span>
            <input className="input" type="file" accept="image/jpeg,image/png,image/webp" onChange={(e) => setFrame(e.target.files?.[0] ?? null)} />
          </label>
          <div className="sty-dialog-foot wide">
            <span className="muted">Свой стиль хранится отдельно: обновление сервиса его не трогает.</span>
            <span className="sty-foot-gap" />
            <button type="button" className="btn ghost sm" onClick={onClose}>
              Отмена
            </button>
            <button type="submit" className="btn primary sm" disabled={save.isPending || !name.trim() || !category.trim()}>
              {save.isPending ? "Сохраняю…" : "Сохранить"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

/** Стиль проекта на его странице: выбор из каталога; галерея с кадрами — в редакторе, вкладка «Стили». */
export function ProjectStylePicker({ projectId }: { projectId: number }) {
  const qc = useQueryClient();
  const toast = useToast();
  const catalog = useQuery({ queryKey: styleCatalogKeys.all, queryFn: styleCatalogApi.list, staleTime: 60_000 });
  const current = useQuery({ queryKey: styleCatalogKeys.project(projectId), queryFn: () => styleCatalogApi.projectStyle(projectId) });
  const save = useMutation({
    mutationFn: (id: string | null) => styleCatalogApi.setProjectStyle(projectId, id),
    onSuccess: (r) => {
      toast.success(r.style_id ? "Стиль проекта выбран" : "Стиль проекта снят");
      void qc.invalidateQueries({ queryKey: styleCatalogKeys.all });
    },
    onError: (e) => toast.error(errText(e, "Не удалось выбрать стиль")),
  });
  const chosen = catalog.data?.styles.find((s) => s.id === current.data?.style_id);
  return (
    <div className="sty-project">
      <label className="field">
        <span>Стиль проекта</span>
        <select
          className="input"
          value={current.data?.style_id ?? ""}
          disabled={save.isPending || !catalog.data}
          onChange={(e) => save.mutate(e.target.value || null)}
        >
          <option value="">— не выбран —</option>
          {(catalog.data?.categories ?? []).map((k) => {
            const items = (catalog.data?.styles ?? []).filter((s) => s.category === k);
            return items.length ? (
              <optgroup key={k} label={k}>
                {items.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </optgroup>
            ) : null;
          })}
        </select>
      </label>
      {chosen ? (
        <div className="sty-project-card">
          <StyleFrame style={chosen} />
          <div>
            <b>{chosen.name}</b>
            <p className="muted">{chosen.summary}</p>
          </div>
        </div>
      ) : null}
      <p className="muted sty-project-hint">
        Клипы проекта без своего стиля берут этот; ИИ-ассистент получает его карточку. Галерея с кадрами и свои стили — в
        редакторе клипа, вкладка «Стили».
      </p>
    </div>
  );
}

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { ApiError } from "@/api/client";
import {
  explApi,
  explGatesKey,
  type ExplainerGates,
  type GateId,
  type GateView,
  type ResearchSource,
  type SourcesCheck,
  type StoryboardBeat,
} from "@/api/explainer";
import { useToast } from "@/components/Toast";

/**
 * Согласование объяснялки (app/explainer_gates.py): 4 шага — тема и ресерч → текст до озвучки → раскадровка →
 * готовый ролик. Владелец одобряет здесь, в «Одобрении» или в Telegram (одна и та же карточка).
 */

const TONE: Record<string, string> = { approved: "ok", pending: "warn", changes: "bad", sources: "bad" };
const STEP_HINT: Record<GateId, string> = {
  research: "О чём ролик и откуда числа: выжимка и источники.",
  script: "Текст до озвучки: после неё время слов уже не поменять.",
  storyboard: "Какая поза и какая плашка на каждой фразе. После «Одобрить» — озвучка и новые позы.",
  final: "Собранный ролик после проверки по главам.",
};

const errText = (e: unknown) => (e instanceof ApiError ? e.message : "Не получилось");

export function ExplainerGatesPanel({ videoId }: { videoId: number }) {
  const q = useQuery({
    queryKey: explGatesKey(videoId),
    queryFn: () => explApi.gates(videoId),
    refetchInterval: (query) => {
      const d = query.state.data as ExplainerGates | undefined;
      return d?.enabled && !d.all_approved ? 5000 : false;
    },
  });
  const d = q.data;
  const [open, setOpen] = useState<GateId | null>(null);
  if (!d || !d.enabled) return null;
  const current = open ?? d.waiting_for ?? "final";
  const gate = d.gates.find((g) => g.gate === current) ?? d.gates[0];
  return (
    <div className="expl-gates">
      <div className="expl-gates-steps" role="tablist" aria-label="Согласование">
        {d.gates.map((g, n) => (
          <button
            key={g.gate}
            type="button"
            role="tab"
            aria-selected={g.gate === gate.gate}
            className={`expl-gate-step ${TONE[g.state] ?? ""} ${g.gate === gate.gate ? "on" : ""}`}
            onClick={() => setOpen(g.gate)}
          >
            <span className="expl-gate-n">{g.state === "approved" ? "✓" : n + 1}</span>
            <span className="expl-gate-name">{g.label}</span>
            <span className="expl-gate-state">{g.state_label}</span>
          </button>
        ))}
      </div>
      <GateBody videoId={videoId} g={gate} d={d} />
    </div>
  );
}

function GateBody({ videoId, g, d }: { videoId: number; g: GateView; d: ExplainerGates }) {
  const toast = useToast();
  const qc = useQueryClient();
  const [comment, setComment] = useState("");
  const decide = useMutation({
    mutationFn: (action: "approve" | "changes") => explApi.decideGate(videoId, g.gate, action, comment.trim()),
    onSuccess: (next, action) => {
      qc.setQueryData(explGatesKey(videoId), next);
      qc.invalidateQueries({ queryKey: ["explainer", "video"] });
      setComment("");
      toast.success(action === "approve" ? `«${g.label}» одобрено` : "Правки отправлены агенту");
    },
    onError: (e) => toast.error(errText(e)),
  });
  const canAct = ["pending", "changes", "sources", "qc", "ready"].includes(g.state) || (g.gate === "research" && g.state === "missing");
  const approveLabel =
    g.gate === "research" && g.state === "missing" ? "Одобрить без ресерча" : g.state === "qc" ? "Одобрить без проверки" : "Одобрить";
  return (
    <div className="expl-gate-body">
      <p className="muted expl-gate-hint">{STEP_HINT[g.gate]}</p>
      {g.state === "changes" ? (
        <div className="aiv-warn">Вы просили правки{g.comment ? `: «${g.comment}»` : ""}. Агент правит — потом шаг вернётся сюда.</div>
      ) : null}
      {g.note ? <div className="muted">{g.note}</div> : null}
      <GateContent g={g} d={d} />
      {g.state === "blocked" ? <div className="muted">Сначала прошлый шаг.</div> : null}
      {g.state === "missing" && g.gate !== "research" ? <div className="muted">{d.next}</div> : null}
      {g.state === "approved" ? (
        <div className="muted">
          Одобрено{g.decided_at ? ` ${g.decided_at}` : ""}
          {g.comment ? ` · «${g.comment}»` : ""}
        </div>
      ) : null}
      {canAct ? (
        <div className="expl-gate-actions">
          <textarea
            className="input"
            rows={2}
            placeholder="Комментарий: что поправить (для «Нужны правки»)"
            value={comment}
            onChange={(e) => setComment(e.target.value)}
          />
          <div className="series-row">
            <button
              className="btn primary sm"
              disabled={decide.isPending || g.state === "sources"}
              title={g.state === "sources" ? "На экране числа без источника — сначала агент найдёт источник" : undefined}
              onClick={() => decide.mutate("approve")}
            >
              ✅ {approveLabel}
            </button>
            <button className="btn sm" disabled={decide.isPending || g.state === "missing"} onClick={() => decide.mutate("changes")}>
              ✏️ Нужны правки
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}

function GateContent({ g, d }: { g: GateView; d: ExplainerGates }) {
  if (!g.content) return null;
  if (g.gate === "research") {
    const c = g.content as { brief?: string; summary?: string; sources?: ResearchSource[]; facts?: { text: string; source: string }[] };
    return (
      <div className="expl-gate-content">
        {c.brief ? (
          <p>
            <b>Бриф.</b> {c.brief}
          </p>
        ) : null}
        {c.summary ? <p className="expl-script">{c.summary}</p> : null}
        {c.facts?.length ? (
          <ul className="expl-notes">
            {c.facts.map((f, i) => (
              <li key={i}>
                {f.text} {f.source ? <span className="mono muted">[{f.source}]</span> : null}
              </li>
            ))}
          </ul>
        ) : null}
        <Sources list={c.sources ?? []} />
      </div>
    );
  }
  if (g.gate === "script") {
    const c = g.content as { text?: string };
    return (
      <div className="expl-gate-content">
        {c.text ? <p className="expl-script">{c.text}</p> : null}
        <SourcesState s={d.sources} />
      </div>
    );
  }
  if (g.gate === "storyboard") {
    const beats = g.content as StoryboardBeat[];
    return (
      <div className="expl-gate-content">
        <ol className="expl-board">
          {beats.map((b) => (
            <li key={b.i}>
              <span>{b.text}</span>
              <span className="muted">
                {b.pose_title || "поза"}
                {b.badge ? ` · ${b.badge}` : ""}
                {b.chip ? ` · чип «${b.chip}»` : ""}
              </span>
            </li>
          ))}
        </ol>
        <SourcesState s={d.sources} />
      </div>
    );
  }
  const c = g.content as { clip_id: number; render_clip_id: number | null; duration?: number };
  return (
    <div className="expl-gate-content">
      <div className="series-row">
        <Link className="btn sm" to={`/clips/${c.clip_id}`}>
          Открыть клип #{c.clip_id}
        </Link>
        <span className="muted">
          {c.duration ? `${c.duration.toFixed(1).replace(".", ",")} с · ` : ""}
          {c.render_clip_id ? `рендер #${c.render_clip_id}` : "без рендера"}
        </span>
      </div>
      {d.qc ? (
        <div className="expl-qc">
          <div className="muted">Проверка по главам: {d.qc.label}</div>
          <ul className="expl-notes">
            {d.qc.chapters.map((ch) => (
              <li key={ch.key}>
                {ch.label} · {ch.start.toFixed(1).replace(".", ",")}–{ch.end.toFixed(1).replace(".", ",")} с ·{" "}
                {{ not_checked: "не проверена", needs_fix: "правки", passed: "сдана", exhausted: "3 круга, остались замечания" }[ch.state]}
                {ch.rounds ? ` (кругов: ${ch.rounds})` : ""}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

function Sources({ list }: { list: ResearchSource[] }) {
  if (!list.length) return <div className="muted">Источников нет.</div>;
  return (
    <ul className="expl-notes expl-sources">
      {list.map((s) => (
        <li key={s.id}>
          <span className="mono muted">[{s.id}]</span>{" "}
          {s.url ? (
            <a href={s.url} target="_blank" rel="noreferrer noopener">
              {s.title || s.url}
            </a>
          ) : (
            s.title
          )}
          {s.note ? <span className="muted"> — {s.note}</span> : null}
        </li>
      ))}
    </ul>
  );
}

function SourcesState({ s }: { s: SourcesCheck }) {
  return (
    <div className={s.ok ? "muted" : "aiv-warn"}>
      <div>{s.summary}</div>
      {s.covered.length ? (
        <ul className="expl-notes">
          {s.covered.slice(0, 12).map((c, i) => (
            <li key={i}>
              «{c.text}» —{" "}
              {c.exempt ? (
                <span>без источника: {c.exempt}</span>
              ) : c.url ? (
                <a href={c.url} target="_blank" rel="noreferrer noopener">
                  [{c.source}] {c.title}
                </a>
              ) : (
                <span>
                  [{c.source}] {c.title}
                </span>
              )}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

/**
 * Инспектор выделенного слоя: содержимое, стиль, положение с ключевыми кадрами,
 * время и анимации. Каждая правка отдаёт новый слой целиком — компонент
 * редактора кладёт его в список слоёв, а автосохранение и Ctrl+Z работают как
 * для остальных настроек клипа.
 */
import { useEffect, useState } from "react";
import type { CaptionWord, Layer } from "@/motion";
import type { MotionFont } from "@/api/motion";
import { layerIcon, layerTitle } from "@/pages/workspace/motion/edit";
import type { PickedPoint } from "@/pages/workspace/motion/TrackPanel";
import { SceneInspector } from "@/pages/workspace/motion/SceneInspector";
import { AudioSection } from "./inspector/AudioSection";
import { CaptionsSection } from "./inspector/CaptionsSection";
import { CalloutSection, ChartSection, NameplateSection, SocialSection } from "./inspector/DataSections";
import { FigureSection } from "./inspector/FigureSection";
import { FxSection, ParticlesSection } from "./inspector/EffectSections";
import { PhysicsSection } from "./inspector/PhysicsSection";
import { CodeSection } from "./inspector/CodeSection";
import { PluginsSection } from "./inspector/PluginsSection";
import { Section } from "./inspector/fields";
import { MediaSection, PageSection, ProgressSection, ShapeSection } from "./inspector/MediaSections";
import { PositionSection } from "./inspector/PositionSection";
import { PinSection, TemplateControlsSection } from "./inspector/TemplateSections";
import { CounterSection, EmojiSection, TextSection } from "./inspector/TextSections";
import { AnimationSection, ShadowSection, TimeSection } from "./inspector/TimingSections";
import { VoiceSpliceSection, isVoiceLayer } from "./inspector/VoiceSpliceSection";
import { WordAnchorSection, type TranscriptWord } from "./inspector/WordAnchorSection";

type Props = {
  layer: Layer;
  /** Слова клипа (для субтитров-слоя: подсветка слов и эмодзи над словами). */
  words?: CaptionWord[];
  fonts: MotionFont[];
  /** Текущее время клипа (для ◆ ключей), читается периодически. */
  now: () => number;
  clipDuration: number;
  onChange: (next: Layer) => void;
  onDelete: () => void;
  onDuplicate: () => void;
  onSeek: (clipSec: number) => void;
  /** У источника хромакей: слой можно положить «за персонажа» (`behind`). */
  keyed?: boolean;
  /** У клипа есть наезды камеры: слою есть смысл «ехать с камерой» (`followCamera`). */
  hasCamera?: boolean;
  /** Ширина опорного кадра формата разметки слоёв (px): 1080, у 16:9 — 1920 (предел «Ширины»). */
  refWidth?: number;
  /** Клип (для трекинга «Следовать за…»); нет — кнопка неактивна. */
  planId?: number;
  /** Взвести выбор точки кликом по превью (трекинг ручной точки / нужного лица). */
  onPickPoint?: (cb: ((p: PickedPoint) => void) | null) => void;
  /** Слова субтитров клипа как они сохранены (номера — как у якоря at_word на бэкенде). */
  transcript?: TranscriptWord[];
  /** Группы: сколько слоёв в выделенной группе и в какой группе сам слой. */
  group?: { size: number; parent: { id: string; title: string } | null };
  onUngroup?: () => void;
  onSelectLayer?: (id: string) => void;
  /** Все слои клипа и правка нескольких сразу: ручки шаблона (весь экземпляр) и выбор цели пина. */
  layers?: Layer[];
  onChangeLayers?: (fn: (prev: Layer[]) => Layer[]) => void;
};

export function LayerInspector({ layer, words = [], fonts, now, clipDuration, onChange, onDelete, onDuplicate, onSeek, keyed = false, hasCamera = false, refWidth = 1080, planId, onPickPoint, transcript = [], group, onUngroup, onSelectLayer, layers, onChangeLayers }: Props) {
  // Время перечитываем несколько раз в секунду: от него зависят ◆ и значения
  // анимированных свойств, а весь редактор ради этого перерисовывать не нужно.
  const [t, setT] = useState(now());
  useEffect(() => {
    const id = window.setInterval(() => setT(now()), 200);
    return () => window.clearInterval(id);
  }, [now]);
  const patchProps = (patch: Record<string, unknown>) => onChange({ ...layer, props: { ...layer.props, ...patch } } as Layer);

  return (
    <div className="li">
      <div className="li-head">
        <span className="li-ico">{layerIcon(layer)}</span>
        <input
          className="input li-name"
          value={layer.name ?? ""}
          placeholder={layerTitle(layer)}
          onChange={(e) => onChange({ ...layer, name: e.target.value || undefined })}
        />
        <button type="button" className="btn ghost sm" title={layer.hidden ? "Показать" : "Скрыть"} onClick={() => onChange({ ...layer, hidden: !layer.hidden })}>
          {layer.hidden ? "🙈" : "👁"}
        </button>
        <button type="button" className="btn ghost sm" title={layer.locked ? "Разблокировать" : "Заблокировать на кадре"} onClick={() => onChange({ ...layer, locked: !layer.locked })}>
          {layer.locked ? "🔒" : "🔓"}
        </button>
        <button type="button" className="btn ghost sm" title="Дублировать (Ctrl+D)" onClick={onDuplicate}>
          ⧉
        </button>
        <button type="button" className="btn ghost sm" title="Удалить (Del)" onClick={onDelete}>
          🗑
        </button>
      </div>

      {layer.type === "group" ? (
        <Section title="Группа">
          <p className="muted li-note">
            {group?.size ?? 0} сл. внутри. Положение, масштаб, поворот, прозрачность, ключи, вход и выход группы
            действуют на все её слои сразу, свои анимации у слоёв остаются. Масштаб и поворот — вокруг точки группы (X/Y).
          </p>
          {onUngroup ? (
            <button type="button" className="btn sm" title="Убрать группу, слои останутся на своих местах" onClick={onUngroup}>
              Разгруппировать
            </button>
          ) : null}
        </Section>
      ) : null}

      {group?.parent ? (
        <p className="muted li-note">
          В группе{" "}
          <button type="button" className="btn ghost sm" title="Выделить группу" onClick={() => onSelectLayer?.(group.parent!.id)}>
            ⊞ {group.parent.title}
          </button>{" "}
          <button type="button" className="btn ghost sm" title="Вынуть слой из группы" onClick={() => onChange({ ...layer, parent: undefined })}>
            вынуть
          </button>
        </p>
      ) : null}

      {layers && onChangeLayers && layer.template?.inst ? <TemplateControlsSection layer={layer} layers={layers} onChangeLayers={onChangeLayers} /> : null}

      {layer.type === "text" ? <TextSection layer={layer} fonts={fonts} refWidth={refWidth} patchProps={patchProps} /> : null}

      {layer.type === "fx" ? <FxSection layer={layer} patchProps={patchProps} /> : null}

      {layer.type === "particles" ? <ParticlesSection layer={layer} patchProps={patchProps} /> : null}

      {layer.type === "physics" ? <PhysicsSection layer={layer} patchProps={patchProps} /> : null}

      {layer.type === "captions" ? <CaptionsSection layer={layer} words={words} onChange={onChange} onSeek={onSeek} patchProps={patchProps} fonts={fonts} /> : null}

      {layer.type === "counter" ? <CounterSection layer={layer} fonts={fonts} refWidth={refWidth} patchProps={patchProps} /> : null}

      {layer.type === "emoji" ? <EmojiSection layer={layer} patchProps={patchProps} /> : null}

      {layer.type === "image" || layer.type === "video" ? <MediaSection layer={layer} patchProps={patchProps} /> : null}

      {layer.type === "shape" ? <ShapeSection layer={layer} patchProps={patchProps} /> : null}

      {layer.type === "progress" ? <ProgressSection layer={layer} refWidth={refWidth} patchProps={patchProps} /> : null}

      {layer.type === "scene" ? (
        <Section title="3D-сцена">
          <SceneInspector layer={layer} onChange={onChange} />
        </Section>
      ) : null}

      {layer.type === "chart" ? <ChartSection layer={layer} patchProps={patchProps} /> : null}

      {layer.type === "figure" ? <FigureSection layer={layer} patchProps={patchProps} /> : null}

      {layer.type === "callout" ? <CalloutSection layer={layer} refWidth={refWidth} patchProps={patchProps} /> : null}

      {layer.type === "nameplate" ? <NameplateSection layer={layer} patchProps={patchProps} /> : null}

      {layer.type === "page" ? <PageSection layer={layer} patchProps={patchProps} /> : null}

      {layer.type === "code" ? <CodeSection layer={layer} patchProps={patchProps} /> : null}

      {layer.type === "social" ? <SocialSection layer={layer} refWidth={refWidth} patchProps={patchProps} /> : null}

      {layer.type === "audio" ? <AudioSection layer={layer} patchProps={patchProps} /> : null}
      {layer.type === "audio" ? <PluginsSection key={`vst-${layer.id}`} layer={layer} onChange={onChange} planId={planId} clipDuration={clipDuration} /> : null}

      {layer.type === "audio" && isVoiceLayer(layer) ? <VoiceSpliceSection key={layer.id} layer={layer} onChange={onChange} /> : null}

      {layer.type !== "audio" ? (
        <PositionSection layer={layer} t={t} now={now} keyed={keyed} hasCamera={hasCamera} planId={planId} onChange={onChange} onPickPoint={onPickPoint} />
      ) : null}

      {layers && layer.type !== "audio" && layer.type !== "fx" && layer.type !== "group" ? <PinSection layer={layer} layers={layers} onChange={onChange} /> : null}

      <TimeSection layer={layer} t={t} clipDuration={clipDuration} onChange={onChange} onSeek={onSeek} />

      <WordAnchorSection layer={layer} words={transcript} onChange={onChange} onSeek={onSeek} />

      {layer.type !== "audio" ? <AnimationSection layer={layer} onChange={onChange} /> : null}

      {layer.type !== "audio" && layer.type !== "fx" && layer.type !== "group" ? <ShadowSection layer={layer} onChange={onChange} /> : null}
    </div>
  );
}

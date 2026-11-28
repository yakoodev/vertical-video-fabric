/**
 * Слой принципов анимации (``spec.animation``) — общий для мемов и серий, поверх любых героев на ключах позы
 * (critter, kodex2, meme_user…). Без ``animation`` в сцене ничего не меняется.
 *
 * ```json
 * "animation": {
 *   "fps": 30, "on": 2, "holds": true,                         // a) «на двойках», изинг только в холды
 *   "shots": [{"t0": 4, "t1": 6, "on": 3, "chars": ["hero"]}], //    шаг по планам (перекрывает героя и сцену)
 *   "characters": {"hero": {"on": 1, "holds": false,           //    по героям
 *       "jumps": [{"t": 8, "height": 0.3, "hang": 4}],         // d) прыжок: замах, зависание в апексе, приземление
 *       "overlap": [{"anchor": "body", "at": [0, 0.17, 0], "length": 0.08, "lag": 3}],  // f) захлёст
 *       "overlapDefaults": {"lag": 3}}},
 *   "smears":  [{"t": 5, "kind": "disc", "char": "hero", "frames": 3}],               // c) подмена смазом
 *   "impacts": [{"t": 9, "char": "kodex", "bone": "body", "style": "swirl", "freeze": 3, "shake": 0.02}],  // e) удар
 *   "camera":  [{"t": 8.9, "dur": 1.2, "kind": "dutch_low", "subject": "hero"}]       // g) камера по событиям
 * }
 * ```
 * b) упреждение, холды и перелёт — поля ключей позы (``antic``, ``hold``, ``dur``, ``overshoot``; keys.ts). Настройки
 * героя можно положить и в сам герой: ``characters[i].anim`` — то же, что ``animation.characters[id]``.
 */
import * as THREE from "three";
import type { Key } from "../timeline.ts";
import { sampleVec } from "../timeline.ts";
import type { Character } from "../character.ts";
import { NUB_POSES } from "../critter.ts";
import { expandPose, withJumps, type JumpSpec } from "./keys.ts";
import { charTime, type StepShot, type TimeSpec } from "./time.ts";
import { buildChain, OverlapRig, poseDrive, type Chain, type DangleSpec } from "./overlap.ts";
import { Smears, type SmearSpec } from "./smear.ts";
import { Impacts, type ImpactSpec } from "./impact.ts";
import { withCameraEvents, type CamEventSpec } from "./camera.ts";

export type { DangleSpec, JumpSpec, SmearSpec, ImpactSpec, CamEventSpec, StepShot };

export interface AnimCharSpec {
  on?: number;
  holds?: boolean;
  jumps?: JumpSpec[];
  overlap?: DangleSpec[];
  /** Настройки по умолчанию для всех прядей героя (и тех, что построил сам герой — волосы meme_user). */
  overlapDefaults?: Partial<DangleSpec>;
  /** Цвета смазов героя (диск-вертушка). */
  colors?: string[];
}

export interface AnimationSpec {
  fps?: number;
  on?: number;
  holds?: boolean;
  shots?: StepShot[];
  characters?: Record<string, AnimCharSpec>;
  smears?: SmearSpec[];
  impacts?: ImpactSpec[];
  camera?: CamEventSpec[];
}

/** Имя позы руки → числа (замах и перелёт считаются и для «rest», «up»…). */
const resolve = (f: string, v: any) => (typeof v === "string" && /^arm[LR]$/.test(f) ? NUB_POSES[v] : undefined);

/** Цвета героя по умолчанию для диска-вертушки. */
function charColors(c: any): string[] {
  if (c?.style === "critter") return [c.critter?.body || "#d97757", "#2b2230"];
  if (c?.style === "kodex2") return c.variant === "h" ? ["#6f7cf6", "#f4f5ff"] : ["#e1e6ec", "#3a4150"];
  return ["#ffe35a", "#1f2b5c"];
}

export class AnimLayer {
  readonly on: boolean;
  readonly fps: number;
  time: TimeSpec;
  private chars: Record<string, AnimCharSpec> = {};
  private specs: Record<string, any> = {};
  private rigs: OverlapRig[] = [];
  private smears: Smears | null = null;
  private impacts: Impacts | null = null;
  private characters: Record<string, Character> = {};
  private charKeys: Record<string, { move?: Key[]; visible?: Key[] }> = {};
  private hiddenEver = new Set<string>();

  constructor(public spec: AnimationSpec | undefined, characters: any[] = []) {
    const s = spec || {};
    this.fps = s.fps ?? 30;
    for (const c of characters) {
      const a = { ...(s.characters?.[c.id] || {}), ...(c.anim || {}) };
      if (Object.keys(a).length) this.chars[c.id] = a;
    }
    this.on = !!spec || Object.keys(this.chars).length > 0;
    const perChar: Record<string, number | undefined> = {};
    for (const [id, a] of Object.entries(this.chars)) perChar[id] = a.on;
    this.time = { fps: this.fps, on: s.on, shots: s.shots, perChar,
      freezes: (s.impacts || []).filter((i) => (i.freeze ?? 0) > 0).map((i) => ({ t: i.t, dur: i.freeze! / this.fps, chars: i.freezeChars }))
        .sort((a, b) => a.t - b.t) };
  }

  /** Спека героя до создания: раскрыть ключи (dur/hold/antic/overshoot, прыжки), шаг позы — за слоем. */
  prepare<T extends Record<string, any>>(c: T): T {
    if (!this.on) return c;
    const a = this.chars[c.id] || {};
    const holds = a.holds ?? this.spec?.holds ?? false;
    const out: Record<string, any> = { ...c };
    // Поза — только у героев на ключах (у моделей со скелетом её нет — не заводим пустую).
    if (c.pose || a.jumps?.length) out.pose = withJumps(expandPose(c.pose, { holds, resolve }), a.jumps, this.fps);
    // Свой шаг героя (stepFps) слой берёт на себя: «на N» = fps / stepFps, если шаг героя не задан в слое.
    const pc = (this.time.perChar = this.time.perChar || {});
    if (Number(c.stepFps) > 0 && pc[c.id] === undefined && this.time.on === undefined) pc[c.id] = Math.max(1, Math.round(this.fps / Number(c.stepFps)));
    out.stepFps = 0;
    this.specs[c.id] = out;
    return out as T;
  }

  charTime(id: string, t: number): number {
    return this.on ? charTime(this.time, id, t) : t;
  }

  /** После создания героев и вещей (до toon — пряди получат cel и обводку): пряди, смазы, удары, камера. */
  attach(scene: THREE.Scene, characters: Record<string, Character>, sceneSpec: any, charKeys: Record<string, { move?: Key[]; visible?: Key[] }>) {
    if (!this.on) return;
    this.characters = characters;
    this.charKeys = charKeys;
    const s = this.spec || {};
    for (const [id, ch] of Object.entries(characters)) {
      const a = this.chars[id] || {};
      const own: Chain[] = (ch as any).dangles || [];
      if (!a.overlap?.length && !own.length) continue;
      const cs = this.specs[id] || {};
      const S = cs.width ?? (cs.style === "kodex2" ? 0.27 : 0.3);
      const hopScale = cs.style === "critter" || cs.style === "kodex2" ? S / 0.3 : 1;
      const drive = poseDrive(cs.pose || [], (t) => this.charTime(id, t), { hopScale, move: charKeys[id]?.move, yaw: cs.yaw ?? 0 });
      const rig = new OverlapRig(drive, (t) => this.charTime(id, t));
      const anchors: Record<string, THREE.Object3D> = (ch as any).anchors || {};
      for (const d of a.overlap || []) rig.add(buildChain(anchors[d.anchor || "body"] || ch.root, { ...a.overlapDefaults, ...d }));
      for (const c of own) {
        c.spec = { ...c.spec, ...a.overlapDefaults };
        rig.add(c);
      }
      this.rigs.push(rig);
    }
    if (s.smears?.length) this.smears = new Smears(s.smears, scene, (id) => this.chars[id || ""]?.colors || charColors(this.specs[id || ""]));
    if (s.impacts?.length) {
      this.impacts = new Impacts(s.impacts, scene);
      // Тряска и вспышка удара — в камеру движка (её shake/flashes считаются от t сцены).
      const cam = (sceneSpec.camera = sceneSpec.camera || { keys: [] });
      for (const i of s.impacts) {
        if (i.shake) (cam.shake = cam.shake || []).push({ t: i.t, amp: i.shake, duration: i.shakeDur ?? 0.35 });
        if (i.flash) (cam.flashes = cam.flashes || []).push({ t: i.t, amount: i.flash, duration: 0.12 });
      }
    }
    if (s.camera?.length && sceneSpec.camera?.keys?.length) {
      sceneSpec.camera.keys = withCameraEvents(sceneSpec.camera.keys, s.camera, (sub, t) => this.subject(sub, t), sceneSpec.camera.fov ?? 40);
    }
  }

  /** Где герой стоит на t (корень: move или исходное место) и его рост. */
  private rootAt(id: string, t: number): THREE.Vector3 | null {
    const ch = this.characters[id];
    if (!ch) return null;
    const mv = this.charKeys[id]?.move;
    const p = mv ? sampleVec(mv, this.charTime(id, t), "position") : undefined;
    const sp = this.specs[id]?.position;
    return p ? new THREE.Vector3(p[0], p[1], p[2]) : sp ? new THREE.Vector3(sp[0], sp[1], sp[2]) : ch.root.position.clone();
  }

  private subject(sub: string | number[], t: number) {
    if (Array.isArray(sub)) return { pos: sub, height: 0.3 };
    const p = this.rootAt(sub, t) || new THREE.Vector3();
    return { pos: [p.x, p.y, p.z], height: this.characters[sub]?.height ?? 0.3 };
  }

  /** Центр корпуса героя на t (на текущем t — по факту, на другом — смещением корня по move). */
  private center(id: string, t: number, now: number): THREE.Vector3 | null {
    const ch = this.characters[id];
    if (!ch) return null;
    const body = ch.boneWorld("body", new THREE.Vector3());
    if (Math.abs(t - now) < 1e-6) return body;
    const r0 = this.rootAt(id, now), r1 = this.rootAt(id, t);
    return r0 && r1 ? body.sub(r0).add(r1) : body;
  }

  /** После героев и камеры: пряди, смазы (и прятки героев), ударные спрайты. */
  update(t: number, camera: THREE.Camera) {
    if (!this.on) return;
    for (const r of this.rigs) r.update(t);
    if (this.smears) {
      const hide = this.smears.hidden(t, this.fps);
      for (const id of hide) this.hiddenEver.add(id);
      for (const id of this.hiddenEver) {
        const ch = this.characters[id];
        if (!ch) continue;
        if (hide.has(id)) ch.root.visible = false;
        else if (!this.charKeys[id]?.visible) ch.root.visible = true;
      }
      this.smears.update(t, camera, { center: (id, tt) => this.center(id, tt, t), floor: (id) => this.rootAt(id, t)?.y ?? 0, fps: this.fps });
    }
    if (this.impacts) {
      this.impacts.update(t, this.fps, (s) => {
        if (s.at) return new THREE.Vector3(s.at[0], s.at[1], s.at[2]);
        const ch = s.char ? this.characters[s.char] : null;
        const p = ch ? ch.boneWorld(s.bone || "body", new THREE.Vector3()) : new THREE.Vector3();
        const o = s.offset || [0, 0, 0];
        return p.add(new THREE.Vector3(o[0], o[1], o[2]));
      });
    }
  }
}

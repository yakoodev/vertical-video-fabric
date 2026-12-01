/**
 * T-поза через кадр при animFps (стиль psx): персонаж перед кадром возвращает кости в покой и зовёт миксер; обычный
 * mixer.update(0) не пишет позу, если она совпала с прошлым кадром (ступенчатое время: кадры 2k и 2k+1 на одной
 * ступени) — кость оставалась в покое. updateMixerFresh (src/mixer_fresh.ts) пишет всегда.
 *
 *   node --test node/scene3d/mixer_fresh.test.mjs
 */
import assert from "node:assert/strict";
import { test } from "node:test";
import * as THREE from "three";

import { updateMixerFresh } from "./src/mixer_fresh.ts";
import { stepTime } from "./src/psx.ts";

/** Кость + клип «рука поднимается»: поворот вокруг x от 0 до 90° за 1 с, и перенос по y. */
function rig() {
  const root = new THREE.Object3D();
  const bone = new THREE.Bone();
  bone.name = "upperarm_l";
  root.add(bone);
  const q0 = new THREE.Quaternion();
  const q1 = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), Math.PI / 2);
  const times = [0, 1];
  const quat = new THREE.QuaternionKeyframeTrack("upperarm_l.quaternion", times, [...q0.toArray(), ...q1.toArray()]);
  const pos = new THREE.VectorKeyframeTrack("upperarm_l.position", times, [0, 0, 0, 0, 1, 0]);
  const clip = new THREE.AnimationClip("Raise", 1, [quat, pos]);
  const mixer = new THREE.AnimationMixer(root);
  const action = mixer.clipAction(clip);
  action.play();
  return { root, bone, mixer, action, q1 };
}

/** Кадр персонажа как в character.ts: покой → время клипа → миксер. */
function frame(r, t, fresh) {
  r.bone.position.set(0, 0, 0);
  r.bone.quaternion.identity();
  r.action.enabled = true;
  r.action.time = Math.min(t, 1 - 1e-4);
  r.action.setEffectiveWeight(1);
  if (fresh) updateMixerFresh(r.mixer);
  else r.mixer.update(0);
  return { angle: (2 * Math.acos(Math.min(1, Math.abs(r.bone.quaternion.w))) * 180) / Math.PI, y: r.bone.position.y };
}

test("причина: обычный update(0) при той же позе подряд оставляет кость в покое (T-поза)", () => {
  const r = rig();
  const a = frame(r, 0.5, false);
  assert.ok(Math.abs(a.angle - 45) < 0.5, `первый кадр: ${a.angle}`);
  const b = frame(r, 0.5, false);
  assert.ok(b.angle < 0.5, `второй кадр на той же ступени — поза не записана (${b.angle}°)`);
});

test("updateMixerFresh: поза пишется и когда совпала с прошлым кадром", () => {
  const r = rig();
  for (let i = 0; i < 4; i++) {
    const f = frame(r, 0.5, true);
    assert.ok(Math.abs(f.angle - 45) < 0.5, `кадр ${i}: ${f.angle}°`);
    assert.ok(Math.abs(f.y - 0.5) < 1e-6, `кадр ${i}: y=${f.y}`);
  }
});

test("рендер подряд со ступенькой animFps 15 при 30 к/с: ни одного кадра в покое", () => {
  const r = rig();
  for (let i = 0; i < 30; i++) {
    const t = stepTime(i / 30, 15);
    const f = frame(r, t, true);
    const want = Math.min(t, 1 - 1e-4) * 90;
    assert.ok(Math.abs(f.angle - want) < 0.5, `кадр ${i} (t=${t.toFixed(3)}): ${f.angle.toFixed(2)}° вместо ${want.toFixed(2)}°`);
  }
});

test("нет активного клипа: кость в покое, без NaN", () => {
  const r = rig();
  frame(r, 0.3, true);
  r.bone.position.set(0, 0, 0);
  r.bone.quaternion.identity();
  r.action.enabled = false;
  r.action.setEffectiveWeight(0);
  updateMixerFresh(r.mixer);
  assert.ok(Number.isFinite(r.bone.position.y) && Number.isFinite(r.bone.quaternion.w));
  assert.ok(Math.abs(r.bone.position.y) < 1e-9 && Math.abs(r.bone.quaternion.w - 1) < 1e-9);
});

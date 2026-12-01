/**
 * IK двух костей (character.ts reachTwoBone — поза reach: рука берёт вещь и несёт её по пути).
 *
 *   node --test node/scene3d/reach.test.mjs
 */
import assert from "node:assert/strict";
import { test } from "node:test";
import * as THREE from "three";

import { reachTwoBone } from "./src/character.ts";

/** Плечо в (0, 1.4, 0), рука по +x: плечо 0.3 м, предплечье 0.27 м, локоть чуть согнут вниз. */
function arm() {
  const root = new THREE.Object3D();
  const upper = new THREE.Bone();
  upper.position.set(0, 1.4, 0);
  const lower = new THREE.Bone();
  lower.position.set(0.3, -0.02, 0);
  const hand = new THREE.Bone();
  hand.position.set(0.27, 0.02, 0);
  root.add(upper);
  upper.add(lower);
  lower.add(hand);
  root.updateMatrixWorld(true);
  return { root, upper, lower, hand };
}

const world = (b) => b.getWorldPosition(new THREE.Vector3());

test("кисть приходит ровно в достижимую точку, длины костей те же", () => {
  const { upper, lower, hand } = arm();
  const a0 = world(upper).distanceTo(world(lower)), b0 = world(lower).distanceTo(world(hand));
  for (const p of [[0.2, 1.0, 0.3], [0.35, 1.2, -0.2], [0.05, 1.55, 0.4]]) {
    const target = new THREE.Vector3(...p);
    reachTwoBone(upper, lower, hand, target);
    assert.ok(world(hand).distanceTo(target) < 1e-4, `кисть ${world(hand).toArray()} ≠ ${p}`);
    assert.ok(Math.abs(world(upper).distanceTo(world(lower)) - a0) < 1e-6);
    assert.ok(Math.abs(world(lower).distanceTo(world(hand)) - b0) < 1e-6);
  }
});

test("дальше длины руки — рука прямая в сторону цели, не ломается", () => {
  const { upper, lower, hand } = arm();
  const target = new THREE.Vector3(1.5, 1.4, 0.5);
  reachTwoBone(upper, lower, hand, target);
  const A = world(upper), C = world(hand);
  const dir = target.clone().sub(A).normalize();
  assert.ok(C.clone().sub(A).normalize().dot(dir) > 0.999);
  assert.ok(Math.abs(A.distanceTo(C) - A.distanceTo(world(lower)) - world(lower).distanceTo(C)) < 1e-3);
});

test("вес 0 — поза не меняется", () => {
  const { upper, lower, hand } = arm();
  const before = world(hand);
  reachTwoBone(upper, lower, hand, new THREE.Vector3(0.1, 1.0, 0.3), 0);
  assert.ok(world(hand).distanceTo(before) < 1e-9);
});

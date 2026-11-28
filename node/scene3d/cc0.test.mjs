/**
 * CC0-ассеты (src/cc0.ts, render.mjs /cc0/): разбор ссылок «cc0:источник/id», адреса файлов без выхода из каталога,
 * проверка манифеста, выбор HDRI, тайл, ссылки сцены; раздача файлов страницы только из --cc0 и только нужных типов.
 *
 *   node --test node/scene3d/cc0.test.mjs
 */
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

import { cc0FileUrl, isCc0Ref, manifestProblem, manifestUrl, materialKey, materialSpec, parseCc0, pickHdri, roomTargets,
  specRefs, textureRepeat } from "./src/cc0.ts";
import { hemisphereColors } from "./src/cc0_three.ts";
import { ORIGIN, serve } from "./render.mjs";

test("ссылки: только polyhaven/ambientcg и безопасный id", () => {
  assert.ok(isCc0Ref("cc0:polyhaven/brown_photostudio_02"));
  assert.ok(isCc0Ref("cc0:ambientcg/Bricks075A"));
  for (const bad of ["cc0:polyhaven/", "cc0:sketchfab/x", "polyhaven/x", "cc0:ambientcg/../x", "cc0:ambientcg/a/b",
    "cc0:ambientcg/a b", "keyboard", "kenney-furniture/desk.glb", 5, null]) assert.equal(isCc0Ref(bad), false, String(bad));
  const r = parseCc0("cc0:ambientcg/Bricks075A");
  assert.deepEqual(r, { source: "ambientcg", id: "Bricks075A", ref: "cc0:ambientcg/Bricks075A", base: "http://scene3d.local/cc0/ambientcg/Bricks075A/" });
  assert.equal(parseCc0("cc0:x/y"), null);
  assert.equal(manifestUrl("cc0:polyhaven/a_1"), "http://scene3d.local/cc0/polyhaven/a_1/manifest.json");
});

test("адрес файла: вложения glTF по подпапкам, без «..» и чужих символов", () => {
  assert.equal(cc0FileUrl("cc0:polyhaven/chair", "textures/chair_diff_1k.jpg"), "http://scene3d.local/cc0/polyhaven/chair/textures/chair_diff_1k.jpg");
  for (const bad of ["../x.jpg", "a/../../b", "/etc/passwd", "a//b", "a\\b.jpg", "", "c:x.jpg"]) assert.equal(cc0FileUrl("cc0:polyhaven/chair", bad), null, bad);
  assert.equal(cc0FileUrl("bad", "x.jpg"), null);
});

test("манифест: вид, лицензия CC0, файл вида", () => {
  const ref = "cc0:ambientcg/Bricks075A";
  const ok = { version: 1, ref, kind: "texture", license: "CC0-1.0", maps: { color: "color.jpg" }, files: {} };
  assert.equal(manifestProblem(ok, ref, "texture"), null);
  assert.match(manifestProblem(ok, ref, "hdri"), /нужен hdri/);
  assert.match(manifestProblem({ ...ok, license: "CC-BY-3.0" }, ref), /не CC0/);
  assert.match(manifestProblem({ ...ok, ref: "cc0:ambientcg/Other" }, ref), /манифест от/);
  assert.match(manifestProblem({ ...ok, maps: {} }, ref), /нет карты color/);
  assert.match(manifestProblem(null, ref), /нет манифеста/);
  assert.match(manifestProblem({ version: 1, ref, kind: "model", license: "CC0-1.0" }, ref), /нет файла модели/);
});

test("HDRI: для света 1k, фоном 2k, явное разрешение — если есть", () => {
  const m = { hdri: { "1k": "a_1k.hdr", "2k": "a_2k.hdr" } };
  assert.equal(pickHdri(m), "a_1k.hdr");
  assert.equal(pickHdri(m, { background: true }), "a_2k.hdr");
  assert.equal(pickHdri(m, { res: "2k" }), "a_2k.hdr");
  assert.equal(pickHdri(m, { res: "8k" }), "a_1k.hdr");
  assert.equal(pickHdri({ hdri: { "4k": "a_4k.hdr" } }), "a_4k.hdr");
  assert.equal(pickHdri({}), null);
});

test("материал: строка или объект, тайл по умолчанию — из манифеста", () => {
  assert.deepEqual(materialSpec("cc0:ambientcg/Wood092"), { ref: "cc0:ambientcg/Wood092" });
  assert.deepEqual(materialSpec({ cc0: "cc0:ambientcg/Wood092", tile: 0.5 }), { ref: "cc0:ambientcg/Wood092", tile: 0.5 });
  assert.equal(materialSpec("#ff0000"), null);
  assert.equal(materialSpec({ color: "#ff0000" }), null);
  assert.deepEqual(textureRepeat({}, { tile: [2, 1] }), [0.5, 1]);
  assert.deepEqual(textureRepeat({ tile: 0.25 }, { tile: [2, 1] }), [4, 4]);
  assert.deepEqual(textureRepeat({}), [1, 1]);
  assert.deepEqual(textureRepeat({ tile: [0, -1] }), [1, 1], "мусорный тайл — 1 м");
  assert.notEqual(materialKey({ ref: "cc0:ambientcg/A" }), materialKey({ ref: "cc0:ambientcg/A", tile: 2 }));
  assert.equal(materialKey({ ref: "cc0:ambientcg/A", tile: 2 }), materialKey({ tile: 2, ref: "cc0:ambientcg/A" }));
});

test("комната: ключи → меши buildRoom", () => {
  assert.deepEqual(roomTargets("floor"), ["floor"]);
  assert.deepEqual(roomTargets("walls"), ["wall_back", "wall_front", "wall_left", "wall_right"]);
  assert.deepEqual(roomTargets("wall_left"), ["wall_left"]);
  assert.equal(roomTargets("roof"), null);
});

test("ссылки сцены: HDRI, комната, вещи, поверхности, замены и детали на якорях", () => {
  const spec = {
    environment: { hdri: { ref: "cc0:polyhaven/kiara_interior", background: true } },
    room: { materials: { walls: "cc0:ambientcg/Bricks075A", floor: { ref: "cc0:ambientcg/WoodFloor051", tile: 1.5 } } },
    objects: [
      { id: "chair", model: "cc0:polyhaven/WoodenChair_01", fallback: [{ id: "c2", primitive: "box", params: { surface: "cc0:ambientcg/Wood092" } }] },
      { id: "desk", primitive: "box", materials: { "*": "cc0:ambientcg/Metal032", top: "#ffffff" } },
      { id: "mon", model: "monitor", mounts: [{ anchor: "screen", parts: [{ id: "p", model: "cc0:polyhaven/Television_01" }] }] },
    ],
  };
  const refs = specRefs(spec).map((r) => `${r.path}=${r.ref}:${r.kind}`);
  assert.deepEqual(refs, [
    "environment.hdri=cc0:polyhaven/kiara_interior:hdri",
    "room.materials.walls=cc0:ambientcg/Bricks075A:texture",
    "room.materials.floor=cc0:ambientcg/WoodFloor051:texture",
    "objects[0].model=cc0:polyhaven/WoodenChair_01:model",
    "objects[0].fallback[0].params.surface=cc0:ambientcg/Wood092:texture",
    "objects[1].materials.*=cc0:ambientcg/Metal032:texture",
    "objects[2].mounts[0].parts[0].model=cc0:polyhaven/Television_01:model",
  ]);
  assert.deepEqual(specRefs({}), []);
});

test("средний цвет верха и низа HDRI: тёплое небо, тёмный пол", () => {
  const w = 8, h = 8, data = new Float32Array(w * h * 4);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const i = (y * w + x) * 4;
    data.set(y < h / 2 ? [2, 1.5, 1, 1] : [0.2, 0.2, 0.25, 1], i);
  }
  const { sky, ground } = hemisphereColors(data, w, h);
  assert.ok(sky[0] > sky[2] && Math.abs(sky[0] - 2) < 1e-6, "верх");
  assert.ok(ground[2] > ground[0] && Math.abs(ground[0] - 0.2) < 1e-6, "низ");
});

test("render.mjs: /cc0/ — только из каталога --cc0, только манифесты, карты, hdr и glTF", () => {
  const dir = mkdtempSync(join(tmpdir(), "cc0-"));
  try {
    const a = join(dir, "polyhaven", "chair");
    mkdirSync(join(a, "textures"), { recursive: true });
    for (const f of ["manifest.json", "chair.gltf", "chair.bin", "textures/d.jpg", "evil.js", "other.json"]) writeFileSync(join(a, f), "x");
    const ctx = { width: 10, height: 10, cc0: dir };
    for (const ok of ["manifest.json", "chair.gltf", "chair.bin", "textures/d.jpg"]) {
      assert.equal(serve(`${ORIGIN}/cc0/polyhaven/chair/${ok}`, ctx).status, 200, ok);
    }
    assert.equal(serve(`${ORIGIN}/cc0/polyhaven/chair/chair.gltf`, ctx).mime, "model/gltf+json");
    for (const bad of ["evil.js", "other.json", "missing.jpg", "..%2F..%2Fx.jpg", "../../x.jpg"]) {
      assert.equal(serve(`${ORIGIN}/cc0/polyhaven/chair/${bad}`, ctx).status, 404, bad);
    }
    assert.equal(serve(`${ORIGIN}/cc0/polyhaven/chair/manifest.json`, { width: 10, height: 10 }).status, 404, "без каталога");
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

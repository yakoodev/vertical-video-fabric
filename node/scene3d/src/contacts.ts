/**
 * Проверка «герой сквозь вещь» по мешам (для inspect, ``spec.checks.contacts``): каждая вершина и центр каждого
 * треугольника видимых мешей героя (без обводок toon) переводятся в оси каждого меша вещи и проверяются на попадание в
 * его габарит (сжатый на eps). Для коробчатых вещей (столешница, кромка, царга) это точная проверка; у скруглённых углов —
 * с запасом (угол считается занятым). Возвращает число точек внутри, наибольшую глубину (м) и чьи меши задеты.
 */
import * as THREE from "three";

export interface ContactReport { points: number; depth: number; hits: string[] }

function shown(o: THREE.Object3D): boolean {
  for (let p: THREE.Object3D | null = o; p; p = p.parent) if (!p.visible) return false;
  return true;
}

function meshes(root: THREE.Object3D): THREE.Mesh[] {
  const out: THREE.Mesh[] = [];
  root.traverse((o: any) => {
    if (o.isMesh && !o.isSprite && !o.userData.toonHull && o.geometry?.attributes?.position && shown(o)) out.push(o);
  });
  return out;
}

export function meshContacts(root: THREE.Object3D, targets: [string, THREE.Object3D][], eps = 0.002): ContactReport {
  const rep: ContactReport = { points: 0, depth: 0, hits: [] };
  if (!shown(root)) return rep;
  root.updateMatrixWorld(true);
  const boxes = targets.flatMap(([id, t]) => {
    t.updateMatrixWorld(true);
    return meshes(t).map((m) => {
      m.geometry.computeBoundingBox();
      const b = m.geometry.boundingBox!.clone().expandByScalar(-eps);
      return { m, b, id, inv: m.matrixWorld.clone().invert() };
    });
  }).filter((x) => !x.b.isEmpty());
  if (!boxes.length) return rep;
  // Грубый отсев: мировой габарит героя против мирового габарита каждой вещи.
  const heroBox = new THREE.Box3().setFromObject(root, true);
  const near = boxes.filter((x) => new THREE.Box3().copy(x.b).applyMatrix4(x.m.matrixWorld).intersectsBox(heroBox));
  if (!near.length) return rep;
  const v = new THREE.Vector3(), w = new THREE.Vector3(), a = new THREE.Vector3(), b = new THREE.Vector3(), c = new THREE.Vector3();
  const test = (p: THREE.Vector3, owner: string) => {
    for (const x of near) {
      w.copy(p).applyMatrix4(x.inv);
      if (!x.b.containsPoint(w)) continue;
      const d = Math.min(w.x - x.b.min.x, x.b.max.x - w.x, w.y - x.b.min.y, x.b.max.y - w.y, w.z - x.b.min.z, x.b.max.z - w.z);
      rep.points++;
      rep.depth = Math.max(rep.depth, d);
      const tag = `${owner}→${x.id}:${(x.m.material as any)?.name || x.m.name || "?"}`;
      if (rep.hits.length < 8 && !rep.hits.includes(tag)) rep.hits.push(tag);
    }
  };
  for (const m of meshes(root)) {
    const pos = m.geometry.attributes.position as THREE.BufferAttribute;
    const name = String((m.material as any)?.name || m.name || "mesh");
    for (let i = 0; i < pos.count; i++) test(v.fromBufferAttribute(pos, i).applyMatrix4(m.matrixWorld), name);
    const idx = m.geometry.index;
    const tri = idx ? idx.count / 3 : pos.count / 3;
    for (let k = 0; k < tri; k++) {
      const i0 = idx ? idx.getX(k * 3) : k * 3, i1 = idx ? idx.getX(k * 3 + 1) : k * 3 + 1, i2 = idx ? idx.getX(k * 3 + 2) : k * 3 + 2;
      a.fromBufferAttribute(pos, i0);
      b.fromBufferAttribute(pos, i1);
      c.fromBufferAttribute(pos, i2);
      test(v.copy(a).add(b).add(c).multiplyScalar(1 / 3).applyMatrix4(m.matrixWorld), name);
    }
  }
  rep.depth = Math.round(rep.depth * 10000) / 10000;
  return rep;
}

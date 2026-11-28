/**
 * Уведомления-«машина смерти» (мем «Апач» v2): большие карточки предупреждения в духе чат-приложения — без чужих
 * логотипов и копий интерфейса; в шапке — наш маскот (оранжевый блок с глазами). ``notice_card``:
 *
 * {kind: limit | ban, width, height, title, sub, body, buttons: [..], timer: {t0, spin, from}, counter: {t0, ramp, to, label},
 *  stamp: {t, text}, glow}
 *
 * - ``limit`` — янтарная плашка «⚠», таймер «до сброса» (после ``timer.t0`` цифры бешено крутятся ``spin`` с и
 *   встают на «72:00:00»), счётчик «429» (после ``counter.t0`` разгоняется до ``to`` за ``ramp`` с: на скорости
 *   цифры смазаны по вертикали), кнопки;
 * - ``ban`` — красная плашка «⛔», «Аккаунт заблокирован»; ``stamp`` — печать «BANNED» падает на карточку в t
 *   (замах вверх за 0.12 с, удар — масштаб 2.2 → 1 за 2 кадра; стоп-кадр и тряску даёт слой анимации).
 *
 * Карточка — толстая скруглённая плита (обводка тушью) с канвасом спереди; печать — отдельная плоскость перед ней.
 */
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import type { Prop } from "./props.ts";
import { rng } from "./timeline.ts";

const FONT = (w: number, px: number) => `${w} ${Math.round(px)}px Montserrat, Arial, sans-serif`;

function rr(g: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  g.beginPath();
  g.roundRect(x, y, w, h, r);
}

/** Наш маскот — оранжевый блок с двумя глазами-брусками (иконка «бота» в шапке карточки). */
function mascot(g: CanvasRenderingContext2D, x: number, y: number, s: number, grey = false) {
  g.fillStyle = grey ? "#8e8a88" : "#d97757";
  rr(g, x, y, s, s * 0.62, s * 0.12);
  g.fill();
  g.fillStyle = "#1b1214";
  g.fillRect(x + s * 0.26, y + s * 0.16, s * 0.1, s * 0.26);
  g.fillRect(x + s * 0.64, y + s * 0.16, s * 0.1, s * 0.26);
  g.fillStyle = grey ? "#6c6866" : "#c15f3c";
  for (const lx of [0.12, 0.34, 0.56, 0.78]) g.fillRect(x + s * lx, y + s * 0.62, s * 0.1, s * 0.12);
}

function fitText(g: CanvasRenderingContext2D, text: string, weight: number, px: number, maxW: number) {
  g.font = FONT(weight, px);
  const w = g.measureText(text).width;
  if (w > maxW) g.font = FONT(weight, (px * maxW) / w);
}

const pad = (n: number) => String(Math.max(0, Math.floor(n))).padStart(2, "0");

/** Таймер «до сброса»: до t0 — from, spin с — бешеный перебор, дальше тикает вниз от 72:00:00. */
function timerText(t: number, tm: Record<string, any>): string {
  const d = t - (tm.t0 ?? 1e9), spin = tm.spin ?? 0.6;
  if (d < 0) return tm.from || "72:00:00";
  if (d < spin) {
    const r = rng(Math.floor(t * 30) + 3);
    return `${pad(r() * 99)}:${pad(r() * 59)}:${pad(r() * 59)}`;
  }
  const left = 72 * 3600 - Math.max(0, d - spin);
  return `${pad(left / 3600)}:${pad((left % 3600) / 60)}:${pad(left % 60)}`;
}

/**
 * Крупная карточка (``minimal``): маскот и знак в шапке, заголовок строками ``lines`` на всю ширину, у «лимитов» —
 * только большой таймер. Без мелких строк — читается с телефона (владелец 29.11: «нихуя не видно»).
 */
function paintMinimal(g: CanvasRenderingContext2D, W: number, H: number, t: number, p: Record<string, any>) {
  const ban = p.kind === "ban";
  const accent = p.accent || (ban ? "#e23a2c" : "#f2a93b");
  g.clearRect(0, 0, W, H);
  g.fillStyle = "#1c1c22";
  rr(g, 4, 4, W - 8, H - 8, Math.min(W, H) * 0.07);
  g.fill();
  g.lineWidth = Math.min(W, H) * 0.03;
  g.strokeStyle = accent;
  g.stroke();
  const u = W / 100;
  mascot(g, u * 7, u * 6, u * 15, ban);
  // Знак: ⚠ / ⛔ справа сверху, крупный.
  const ix = W - u * 14, iy = u * 12, ir = u * 8;
  g.fillStyle = accent;
  g.beginPath();
  if (ban) g.arc(ix, iy, ir, 0, Math.PI * 2);
  else {
    g.moveTo(ix, iy - ir);
    g.lineTo(ix + ir * 1.1, iy + ir * 0.85);
    g.lineTo(ix - ir * 1.1, iy + ir * 0.85);
    g.closePath();
  }
  g.fill();
  g.fillStyle = "#1c1c22";
  if (ban) g.fillRect(ix - ir * 0.6, iy - ir * 0.16, ir * 1.2, ir * 0.32);
  else {
    g.fillRect(ix - ir * 0.09, iy - ir * 0.45, ir * 0.18, ir * 0.7);
    g.fillRect(ix - ir * 0.09, iy + ir * 0.38, ir * 0.18, ir * 0.18);
  }
  const lines: string[] = p.lines || (ban ? ["Аккаунт", "заблокирован"] : ["Лимиты", "кончились"]);
  g.textAlign = "center";
  g.textBaseline = "middle";
  const top = H * (p.timer ? 0.33 : 0.42), step = H * (p.timer ? 0.17 : 0.2);
  lines.forEach((ln, i) => {
    g.fillStyle = i === 0 ? "#ffffff" : accent;
    fitText(g, ln, 900, H * (p.timer ? 0.15 : 0.17), W * 0.88);
    g.fillText(ln, W / 2, top + i * step);
  });
  if (p.timer) {
    const bx = W * 0.08, by = H * 0.66, bw = W * 0.84, bh = H * 0.26;
    g.fillStyle = "#2a2a33";
    rr(g, bx, by, bw, bh, bh * 0.2);
    g.fill();
    g.fillStyle = "#ffffff";
    g.font = `800 ${Math.round(bh * 0.62)}px Consolas, "Courier New", monospace`;
    const txt = timerText(t, p.timer);
    const tw = g.measureText(txt).width;
    if (tw > bw * 0.92) g.font = `800 ${Math.round((bh * 0.62 * bw * 0.92) / tw)}px Consolas, "Courier New", monospace`;
    g.fillText(txt, W / 2, by + bh / 2 + H * 0.005);
  }
  g.textAlign = "left";
}

export function paintNotice(g: CanvasRenderingContext2D, W: number, H: number, t: number, p: Record<string, any>) {
  if (p.minimal) return paintMinimal(g, W, H, t, p);
  const ban = p.kind === "ban";
  const accent = p.accent || (ban ? "#e23a2c" : "#f2a93b");
  g.clearRect(0, 0, W, H);
  // Тело карточки: тёмная тема, рамка-акцент.
  g.fillStyle = "#1c1c22";
  rr(g, 4, 4, W - 8, H - 8, H * 0.07);
  g.fill();
  g.lineWidth = H * 0.018;
  g.strokeStyle = accent;
  g.stroke();
  // Шапка: иконка-маскот + «AI-чат» + значок предупреждения.
  const u = H / 100;
  mascot(g, W * 0.05, u * 7, u * 11, ban);
  g.fillStyle = "#c8c8d0";
  g.font = FONT(700, u * 5);
  g.textBaseline = "middle";
  g.fillText(p.app || "AI-чат · Claude", W * 0.05 + u * 14, u * 10.5);
  // Значок: ⚠ треугольник или ⛔ круг.
  const ix = W * 0.88, iy = u * 11, ir = u * 6.5;
  g.fillStyle = accent;
  g.beginPath();
  if (ban) g.arc(ix, iy, ir, 0, Math.PI * 2);
  else {
    g.moveTo(ix, iy - ir);
    g.lineTo(ix + ir * 1.1, iy + ir * 0.85);
    g.lineTo(ix - ir * 1.1, iy + ir * 0.85);
    g.closePath();
  }
  g.fill();
  g.fillStyle = "#1c1c22";
  if (ban) g.fillRect(ix - ir * 0.6, iy - ir * 0.16, ir * 1.2, ir * 0.32);
  else {
    g.fillRect(ix - ir * 0.09, iy - ir * 0.45, ir * 0.18, ir * 0.7);
    g.fillRect(ix - ir * 0.09, iy + ir * 0.38, ir * 0.18, ir * 0.18);
  }
  // Заголовок и подзаголовок.
  g.textAlign = "left";
  g.fillStyle = "#ffffff";
  fitText(g, p.title || (ban ? "Аккаунт заблокирован" : "Лимиты кончились"), 900, u * 13, W * 0.9);
  g.fillText(p.title || (ban ? "Аккаунт заблокирован" : "Лимиты кончились"), W * 0.05, u * 29);
  g.fillStyle = accent;
  fitText(g, p.sub || (ban ? "Account suspended" : "You've hit your usage limit"), 800, u * 7, W * 0.9);
  g.fillText(p.sub || (ban ? "Account suspended" : "You've hit your usage limit"), W * 0.05, u * 41);
  g.fillStyle = "#a8a8b4";
  fitText(g, p.body || "", 600, u * 5.2, W * 0.9);
  g.fillText(p.body || "", W * 0.05, u * 51);
  // Таймер «до сброса» (крутится и встаёт).
  if (p.timer) {
    const tm = p.timer;
    let txt = tm.from || "72:00:00";
    const d = t - (tm.t0 ?? 1e9);
    if (d >= 0 && d < (tm.spin ?? 0.6)) {
      const r = rng(Math.floor(t * 30) + 3);
      txt = `${pad(r() * 99)}:${pad(r() * 59)}:${pad(r() * 59)}`;
    } else if (d >= (tm.spin ?? 0.6)) {
      const left = 72 * 3600 - Math.max(0, d - (tm.spin ?? 0.6));
      txt = `${pad(left / 3600)}:${pad((left % 3600) / 60)}:${pad(left % 60)}`;
    }
    g.fillStyle = "#2a2a33";
    rr(g, W * 0.05, u * 58, W * 0.42, u * 22, u * 4);
    g.fill();
    g.fillStyle = "#c8c8d0";
    g.font = FONT(700, u * 4.6);
    g.fillText("сброс через", W * 0.07, u * 63);
    g.fillStyle = "#ffffff";
    g.font = `800 ${Math.round(u * 11)}px Consolas, "Courier New", monospace`;
    g.fillText(txt, W * 0.07, u * 73);
  }
  // Счётчик «429» (разгон; на скорости — смаз цифр).
  if (p.counter) {
    const c = p.counter;
    const d = Math.max(0, t - (c.t0 ?? 1e9));
    const ramp = c.ramp ?? 1;
    const k = Math.min(1, d / ramp);
    const val = Math.floor(429 + ((c.to ?? 99999) - 429) * k * k);
    const fast = d > 0 && d < ramp;
    const x0 = W * 0.52, y0 = u * 58, w0 = W * 0.43, h0 = u * 22;
    g.fillStyle = "#3a1414";
    rr(g, x0, y0, w0, h0, u * 4);
    g.fill();
    g.fillStyle = "#ffb4a8";
    g.font = FONT(700, u * 4.6);
    g.fillText(c.label || "ошибка 429 · запросов", x0 + W * 0.02, u * 63);
    g.fillStyle = "#ff5a48";
    g.font = `900 ${Math.round(u * 11)}px Consolas, "Courier New", monospace`;
    const s = val.toLocaleString("ru-RU").replace(/\s/g, " ");
    if (fast) {
      g.globalAlpha = 0.35;
      for (const dy of [-u * 4, u * 4]) g.fillText(s, x0 + W * 0.02, u * 73 + dy);
      g.globalAlpha = 1;
    }
    g.fillText(s, x0 + W * 0.02, u * 73);
  }
  // Кнопки.
  const btns: string[] = p.buttons || (ban ? ["Обжаловать", "Ок…"] : ["Улучшить план", "Подождать"]);
  btns.forEach((b, i) => {
    const bx = W * (0.05 + i * 0.47), by = u * 84, bw = W * 0.43, bh = u * 11;
    g.fillStyle = i === 0 ? accent : "#3a3a44";
    rr(g, bx, by, bw, bh, bh / 2);
    g.fill();
    g.fillStyle = i === 0 ? "#1c1c22" : "#ffffff";
    g.textAlign = "center";
    fitText(g, b, 800, u * 5.5, bw * 0.9);
    g.fillText(b, bx + bw / 2, by + bh / 2 + u * 0.3);
    g.textAlign = "left";
  });
}

function noticeCard(p: Record<string, any>): Prop {
  const w = p.width ?? 0.62, h = p.height ?? 0.4, d = p.depth ?? 0.03;
  const ban = p.kind === "ban";
  const grp = new THREE.Group();
  const slab = new THREE.Mesh(new RoundedBoxGeometry(w, h, d, 3, Math.min(w, h) * 0.06),
    new THREE.MeshStandardMaterial({ color: "#18181d", roughness: 0.6, emissive: ban ? "#3a0808" : "#3a2606", emissiveIntensity: p.glow ?? 0.6 }));
  slab.castShadow = true;
  grp.add(slab);
  const cv = document.createElement("canvas");
  cv.width = 1024;
  cv.height = Math.round((1024 * h) / w);
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 8;
  const face = new THREE.Mesh(new THREE.PlaneGeometry(w * 0.985, h * 0.985), new THREE.MeshBasicMaterial({ map: tex, transparent: true, toneMapped: false }));
  face.position.z = d / 2 + 0.001;
  face.userData.toon = false;
  face.userData.outline = false;
  grp.add(face);
  // Печать BANNED: отдельная плоскость перед карточкой.
  let stamp: THREE.Mesh | null = null;
  if (p.stamp) {
    const st = document.createElement("canvas");
    st.width = 1024;
    st.height = 400;
    const g = st.getContext("2d")!;
    g.strokeStyle = "#e8231a";
    g.fillStyle = "#e8231a";
    g.lineWidth = 34;
    rr(g, 30, 30, 964, 340, 40);
    g.stroke();
    g.lineWidth = 12;
    rr(g, 70, 70, 884, 260, 24);
    g.stroke();
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.font = FONT(900, 200);
    g.fillText(p.stamp.text || "BANNED", 512, 210);
    // Потёртости печати.
    g.globalCompositeOperation = "destination-out";
    const r = rng(17);
    for (let i = 0; i < 260; i++) g.fillRect(r() * 1024, r() * 400, 3 + r() * 10, 2 + r() * 5);
    const stt = new THREE.CanvasTexture(st);
    stt.colorSpace = THREE.SRGBColorSpace;
    stamp = new THREE.Mesh(new THREE.PlaneGeometry(w * 0.86, w * 0.86 * 0.39), new THREE.MeshBasicMaterial({ map: stt, transparent: true, toneMapped: false,
      depthWrite: false }));
    stamp.position.z = d / 2 + 0.006;
    stamp.rotation.z = -0.22;
    stamp.userData.toon = false;
    stamp.userData.outline = false;
    stamp.renderOrder = 4;
    grp.add(stamp);
  }
  let last = -1;
  const g = cv.getContext("2d")!;
  return {
    object: grp,
    update: (t) => {
      const f = Math.floor(t * 15);
      if (f !== last) {
        last = f;
        paintNotice(g, cv.width, cv.height, t, p);
        tex.needsUpdate = true;
      }
      if (stamp) {
        const ts = p.stamp.t ?? 1e9;
        const dt = t - ts;
        stamp.visible = dt >= -0.12;
        if (stamp.visible) {
          // Замах: печать уже видна крупно и чуть выше, потом удар 2.2 → 1 за 2 кадра.
          const k = dt < 0 ? 2.4 : dt < 2 / 30 ? 2.2 - 1.2 * (dt * 15) : 1;
          stamp.scale.setScalar(Math.max(1, k));
          // Печать — по нижней половине карточки: заголовок остаётся читаемым.
          stamp.position.y = dt < 0 ? -h * 0.06 : -h * 0.2;
          (stamp.material as THREE.MeshBasicMaterial).opacity = dt < 0 ? 0.35 : 1;
        }
      }
    },
  };
}

export const NOTICE_PROPS: Record<string, (p: Record<string, any>) => Prop> = { notice_card: noticeCard };

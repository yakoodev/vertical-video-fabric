/**
 * Код-слои в превью (docs/motion/code-layer.md): страница агента — в песочнице iframe (только скрипты, без сети и
 * без доступа к нашему origin) поверх холста, на месте рамки слоя. Время шлём сами (`postMessage {vvf: "code", t}`),
 * страница рисует кадр тем же `render(t)` и той же обвязкой, что и рендер (motion/coderuntime.ts) — часов у неё нет.
 *
 * В превью код-слой лежит поверх остальных слоёв и субтитров; в рендере — на своём месте в порядке слоёв.
 */
import { codeDocument, codeValues } from "@/motion/coderuntime";
import { groupedLayerBox, resolveLayer, type CameraMatrix, type CodeLayer, type FrameData, type Layer, type LayerBox, type RenderEnv } from "@/motion";

export type CodeFrameView = { layer: CodeLayer; box: LayerBox; opacity: number; local: number };

type Frame = { iframe: HTMLIFrameElement; doc: string; props: string; t: number; ready: boolean; seen: number };
type Host = { root: HTMLDivElement; frames: Map<string, Frame>; tick: number };

const hosts = new WeakMap<HTMLCanvasElement, Host>();
/** Последняя ошибка страницы по id слоя — инспектор показывает её под свойствами. */
export const codeErrors = new Map<string, string>();
const frameIds = new WeakMap<Window, string>();

if (typeof window !== "undefined") {
  window.addEventListener("message", (e: MessageEvent) => {
    const d = e.data as { vvf?: string; message?: string } | null;
    if (!d || d.vvf !== "code-error" || !e.source) return;
    const id = frameIds.get(e.source as Window);
    if (!id) return;
    codeErrors.set(id, String(d.message ?? "ошибка страницы"));
    window.dispatchEvent(new CustomEvent("vvf-code-error", { detail: { id } }));
  });
}

export function hasCodeFrames(ov: HTMLCanvasElement): boolean {
  return Boolean(hosts.get(ov)?.frames.size);
}

function hostFor(ov: HTMLCanvasElement): Host | null {
  const parent = ov.parentElement;
  if (!parent) return null;
  let host = hosts.get(ov);
  if (!host || host.root.parentElement !== parent) {
    const root = document.createElement("div");
    root.className = "code-frames";
    root.style.cssText = "position:absolute;pointer-events:none;overflow:hidden;";
    parent.appendChild(root);
    host = { root, frames: new Map(), tick: 0 };
    hosts.set(ov, host);
  }
  // Ровно поверх холста слоёв (он может быть вписан в сцену с полями).
  const r = host.root.style;
  r.left = `${ov.offsetLeft}px`;
  r.top = `${ov.offsetTop}px`;
  r.width = `${ov.offsetWidth}px`;
  r.height = `${ov.offsetHeight}px`;
  return host;
}

function post(frame: Frame, msg: Record<string, unknown>): void {
  frame.iframe.contentWindow?.postMessage({ vvf: "code", ...msg }, "*");
}

/** Поставить iframe код-слоёв, видимых в этом кадре; остальные спрятать, удалённые — убрать. */
export function syncCodeFrames(ov: HTMLCanvasElement, views: CodeFrameView[], fps = 30): void {
  if (!views.length && !hosts.has(ov)) return;
  const host = hostFor(ov);
  if (!host) return;
  host.tick++;
  const css = ov.offsetWidth > 0 ? ov.offsetWidth / ov.width : 1; // CSS px на px холста
  for (const v of views) {
    const id = String(v.layer.id);
    const pw = Math.max(16, Number(v.layer.props.w) || 1080);
    const ph = Math.max(16, Number(v.layer.props.h) || 600);
    // Значения свойств — сообщением: правка в инспекторе не перезагружает страницу.
    const doc = codeDocument({ ...v.layer.props, values: {} }, { width: pw, height: ph, fps, duration: v.layer.end - v.layer.start, id });
    const props = JSON.stringify(codeValues(v.layer.props));
    let f = host.frames.get(id);
    if (!f) {
      const iframe = document.createElement("iframe");
      iframe.setAttribute("sandbox", "allow-scripts");
      iframe.setAttribute("aria-hidden", "true");
      iframe.tabIndex = -1;
      iframe.style.cssText = "position:absolute;left:0;top:0;border:0;background:transparent;transform-origin:0 0;color-scheme:normal;";
      host.root.appendChild(iframe);
      f = { iframe, doc: "", props: "", t: -1, ready: false, seen: 0 };
      host.frames.set(id, f);
      const frame = f;
      iframe.addEventListener("load", () => {
        frame.ready = true;
        if (iframe.contentWindow) frameIds.set(iframe.contentWindow, id);
        post(frame, { props: JSON.parse(frame.props || "{}"), t: frame.t < 0 ? 0 : frame.t });
      });
    }
    f.seen = host.tick;
    if (f.doc !== doc) {
      f.doc = doc;
      f.props = props;
      f.ready = false;
      codeErrors.delete(id);
      f.iframe.srcdoc = doc;
    }
    const s = f.iframe.style;
    s.display = "block";
    s.width = `${pw}px`;
    s.height = `${ph}px`;
    s.opacity = String(Math.max(0, Math.min(1, v.opacity)));
    const k = (v.box.w * css) / pw;
    s.transform = `translate(${v.box.cx * css}px, ${v.box.cy * css}px) rotate(${v.box.rotation}deg) scale(${k}) translate(${-pw / 2}px, ${-ph / 2}px)`;
    if (!f.ready) {
      f.t = v.local;
      continue;
    }
    if (f.props !== props) {
      f.props = props;
      f.t = v.local;
      post(f, { props: JSON.parse(props), t: v.local });
    } else if (Math.abs(f.t - v.local) > 1e-4) {
      f.t = v.local;
      post(f, { t: v.local });
    }
  }
  for (const [id, f] of host.frames) {
    if (f.seen === host.tick) continue;
    // Слоя нет в кадре — прячем (страница не пересобирается при возврате); давно нет — убираем совсем.
    f.iframe.style.display = "none";
    if (host.tick - f.seen > 600) {
      f.iframe.remove();
      host.frames.delete(id);
    }
  }
}

/** Код-слои кадра `t` (рамка, прозрачность, время слоя) → iframe превью. Зовёт composeFrame после слоёв холста. */
export function syncCodeLayers(
  ov: HTMLCanvasElement,
  ctx: CanvasRenderingContext2D,
  layers: readonly Layer[],
  t: number,
  env: RenderEnv,
  data: FrameData,
  cam: CameraMatrix | null,
  fps = 30,
): void {
  const views: CodeFrameView[] = [];
  for (const layer of layers) {
    if (layer.type !== "code" || layer.hidden || t < layer.start || t >= layer.end) continue;
    const st = resolveLayer(layer, t);
    const box = st ? groupedLayerBox(ctx, layers, layer, t, env, data, cam) : null;
    if (st && box) views.push({ layer, box, opacity: st.opacity, local: t - layer.start });
  }
  syncCodeFrames(ov, views, fps);
}

/**
 * 3D-движок вертикальных сцен (браузерная часть). Сцена — JSON (описание полей — app/scene3d.py), всё в ней —
 * функция времени t: window.__scene3d.load(spec) один раз, потом render(t) на любой кадр в любом
 * порядке — результат тот же (параллельные куски рендера склеиваются без швов).
 *
 * Модели — из паков (vendor/packs/<пак>/<файл>), страница получает их по http://scene3d.local/packs/…
 * (запросы обслуживает node/scene3d/render.mjs через CDP Fetch — сеть браузеру закрыта).
 */
import * as THREE from "three";
// Пресеты: presets/index.ts — имена → поля сцены до init; presets_runtime.ts — стиль, атмосфера, переходы после.
import { expandPresets, presetCatalog } from "./presets/index.ts";
import { PresetRuntime } from "./presets_runtime.ts";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { MeshoptDecoder } from "three/examples/jsm/libs/meshopt_decoder.module.js";
import { hashSeed, isLibraryRef, LIB_ORIGIN, pickModel, type Library, type LibModel } from "./models3d.ts";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { buildRoom, cutawayFor, type RoomBuild, type RoomSpec } from "./room.ts";
import { createCharacter, type Character, type CharacterSpec } from "./character.ts";
import { buttonPanel, display, mug, poster, primitive, robotDisc, stringLights, type Prop } from "./props.ts";
import { blobTexture } from "./textures.ts";
import { facingYaw, rng, sampleAngle, sampleKeys, sampleNumber, samplePath, sampleVec, shake, windowWeight, type Key } from "./timeline.ts";
import { beamMesh, haloSprite, PostFX, type PostSpec } from "./post.ts";
import { applySurface, type SurfaceSpec } from "./surfaces.ts";
import { createVoxelCharacter, type VoxelCharacterSpec } from "./voxel.ts";
import { loadUiFonts, uiScreen } from "./ui.ts";
import { coinJar, drawingTablet, stylus } from "./voxelprops.ts";
import { Overlays, type OverlaySpec } from "./overlay.ts";
import { resolveToon, Toon, type ToonSpec } from "./toon.ts";
import { createDeskbot, type DeskbotSpec } from "./deskbot.ts";
import { createCritter, critterHelper, type CritterSpec } from "./critter.ts";
import { createKodex, type KodexSpec } from "./kodex.ts";
import { createKodex2, type Kodex2Spec } from "./kodex2.ts";
import { MEME_PROPS } from "./meme_props.ts";
import { sceneTimes } from "./psx.ts";
import { AnimLayer, type AnimationSpec } from "./anim/index.ts";
import { createMemeUser, type MemeUserSpec } from "./meme_user.ts";
import { meshContacts } from "./contacts.ts";
import { preloadEmoji } from "./meme_painters_rp.ts";
import { deskLamp, helperBot, keyboard, monitor, plant, thoughtBubble, windowFrame } from "./deskprops.ts";
// CC0-ассеты Poly Haven / ambientCG (tools/cc0_assets.py): HDRI, PBR-карты, glTF-модели по ссылкам «cc0:источник/id».
import { isCc0Ref, materialSpec } from "./cc0.ts";
import { Cc0Assets } from "./cc0_three.ts";
import { objectMaterials, plainMaterials, prepareCc0Model, roomMaterials, setupHdri, surfaceMesh } from "./cc0_scene.ts";

const ASSET_BASE = "http://scene3d.local/packs/";
const D2R = Math.PI / 180;

interface ObjectSpec {
  id: string;
  /** Пак: «пак/файл.glb»; библиотека вещей (models3d.ts): «категория» (засеянный вариант) или «категория/slug»;
   *  CC0 (cc0.ts): «cc0:polyhaven/<id>» — glTF Poly Haven (нет файла — fallback/primitive объекта). */
  model?: string;
  /** CC0-модель под toon: сила карты нормалей (по умолчанию 0.35) и детальность цвета карт 0..1 (1 — как есть). */
  normalToon?: number;
  detail?: number;
  /** Библиотека: нужны модели с этими тегами (растение ["desk"] на стол, ["floor"] на пол). */
  modelTags?: string[];
  /** Библиотека: свой засев выбора варианта (иначе — models.seed сцены и id объекта). */
  variantSeed?: number | string;
  /** Библиотека: равномерно вписать в габарит [ширина, высота, глубина] (м; 0 — не ограничивать). */
  fitMax?: number[];
  /** Нет модели в библиотеке (или файла) — эти объекты вместо неё (координаты — мировые, как у остальных). */
  fallback?: ObjectSpec[];
  /** Детали на якоре модели (экран монитора, лампочка): координаты — от якоря, size [w, h] — под размер якоря. */
  mounts?: { anchor: string; size?: number[]; parts: ObjectSpec[] }[];
  primitive?: string;
  params?: Record<string, any>;
  position?: number[];
  rotation?: number[];
  scale?: number | number[];
  anchor?: "bottom-center" | "origin";
  /** Вписать модель в габарит [ширина, высота, глубина] (м) — неравномерно, как вещь раскладки. */
  fit?: number[];
  parent?: string;
  /** Перекраска по имени материала (или "*"); значение «cc0:ambientcg/<id>» / {ref, tile, …} — PBR-карты (cc0.ts). */
  materials?: Record<string, string | { color?: string; roughness?: number; metalness?: number; emissive?: string; emissiveIntensity?: number; ref?: string }>;
  keys?: Key[];
  path?: Key[];
  facing?: Key[];
  shakes?: { t: number; amp?: number; freq?: number; decay?: number; duration?: number; rot?: number }[];
  /** orient: true — вещь поворачивается вместе с костью (как приклеенная: слёзы на щеке); offset и дети — в осях
   * персонажа в позе привязки ([вправо, вверх, вперёд] от кости), а не только по курсу. */
  attach?: { to: string; start: number; end: number; fadeIn?: number; fadeOut?: number; offset?: number[]; upright?: boolean; settle?: boolean; orient?: boolean }[];
  state?: Key[];
  castShadow?: boolean;
  receiveShadow?: boolean;
  light?: LightSpec;
  visible?: Key[];
  /** Не рисовать, когда камера выше этой высоты (светильник/люк под срезанным потолком в общем плане сверху). */
  hideAbove?: number;
  /** Вещь на стене комнаты (back/front/left/right/ceiling): срезана стена по камере — не рисуется и вещь. */
  wall?: string;
}

interface LightSpec {
  type: "ambient" | "hemisphere" | "directional" | "point" | "spot";
  id?: string;
  color?: string;
  ground?: string;
  intensity?: number;
  position?: number[];
  target?: number[];
  distance?: number;
  decay?: number;
  angle?: number;
  penumbra?: number;
  castShadow?: boolean;
  shadow?: { size?: number; bias?: number; normalBias?: number; radius?: number; near?: number; far?: number; extent?: number };
  flicker?: { t: number; amount?: number; duration?: number }[];
  keys?: Key[];
  /** Видимый объёмный луч (spot): длина и радиус конуса (м), яркость при наибольшей силе света. */
  beam?: { length?: number; radius?: number; opacity?: number; color?: string };
  /** Ореол самой лампы (спрайт, м): горит пропорционально текущей силе света. */
  halo?: { size?: number; opacity?: number; color?: string };
}

interface CameraKey extends Key {
  position?: number[];
  target?: number[];
  fov?: number;
  rel?: string;
  roll?: number;
  /** Камера «за плечом» героя (over-the-shoulder): id персонажа. */
  follow?: string;
  /** Куда смотреть: точка действия [x, y, z] или id объекта (его основание + lookOffset). */
  look?: number[] | string;
  lookOffset?: number[];
  /** Дистанция за спиной (м; по умолчанию — от fov), плечо: 1 — правое, −1 — левое, высота — доля роста. */
  distance?: number;
  side?: number;
  height?: number;
  /** Где в кадре центр героя: доля ширины от его края (0.15–0.5), maxPitch — наклон вниз не круче, °. */
  framing?: number;
  maxPitch?: number;
  /** Кадр «снаружи» (общий план сверху со срезом потолка): камеру не прижимать к стенам комнаты. */
  free?: boolean;
}

/** Правило follow-камеры: высота — рост героя × [0.95; 1.05] (уровень плеч/чуть выше головы). */
export const FOLLOW_HEIGHT_MIN = 0.95;
export const FOLLOW_HEIGHT_MAX = 1.05;
export const FOLLOW_DEFAULTS = { side: 1, height: 1.0, framing: 0.3, maxPitch: 22 };

export interface SceneSpec {
  version?: number;
  width?: number;
  height?: number;
  fps?: number;
  duration?: number;
  environment?: { background?: string; fog?: { color?: string; near?: number; far?: number } | false; exposure?: number; envIntensity?: number; toneMapping?: string;
    /** flat — блокинг (всё матовое); lowpoly — плоские грани у мебели и стен, матовые цвета (персонажи-игрушки — гладкие). */
    style?: "flat" | "lowpoly" | "cinematic";
    /** Постобработка кадра (post.ts): AO, bloom, цветокоррекция, зерно, виньетка, глубина резкости. */
    post?: PostSpec;
    /** Живые отражения: кубическая карта сцены из точки position каждый кадр (без персонажей и эффектов). */
    reflections?: { position: number[]; size?: number; intensity?: number };
    /** Фазы окружения по времени (другая локация после склейки): с t — свой фон, туман, экспозиция, цветокоррекция. */
    phases?: EnvPhase[];
    /** Мультяшный «нарисованный» вид (toon.ts): имя пресета (ink|sketch|comic), true или {preset, …поправки}. */
    toon?: string | boolean | ToonSpec;
    /** HDRI (cc0_three.ts): «cc0:polyhaven/<id>» или {ref, intensity, background, backgroundIntensity, rotation, light, res}. */
    hdri?: string | Record<string, any> };
  room?: RoomSpec;
  lights?: LightSpec[];
  objects?: ObjectSpec[];
  /** Персонажи: модель со скелетом из паков или герой из примитивов (style "voxel", voxel.ts). */
  characters?: (CharacterSpec | VoxelCharacterSpec | DeskbotSpec)[];
  /** Слои поверх кадра (overlay.ts): бюджет-HUD, ярлык, всплывающая карточка, телефон-карточка. */
  overlays?: OverlaySpec[];
  camera?: { fov?: number; near?: number; far?: number; keys: CameraKey[]; margin?: number; clamp?: boolean;
    /** Заливка от камеры: слабый точечный свет, едет с камерой (без теней). */
    fill?: { color?: string; intensity?: number; distance?: number; keys?: Key[] };
    keepInFrame?: { ids?: string[]; margin?: number; feet?: boolean }; shake?: { t: number; amp?: number; duration?: number }[] };
  quality?: { shadows?: boolean; shadowSize?: number; antialias?: boolean };
  /** Библиотека вещей: seed — засев выбора вариантов, off — всё из процедурной замены (сравнение «до/после»). */
  /** attribution: true — можно брать модели CC BY (строки атрибуции ролик кладёт в описание). */
  models?: { seed?: number | string; off?: boolean; attribution?: boolean };
  /** Принципы анимации (anim/index.ts): на двойках, холды, прыжки, захлёст, смазы, удары, камера по событиям. */
  animation?: AnimationSpec;
  /** Проверки для inspect: contacts — меши героев chars против вещей/героев targets (contacts.ts). */
  checks?: { contacts?: { chars?: string[]; targets: string[] }; frame?: { objects: string[] } };
}

type Loaded = { scene: THREE.Group; animations: THREE.AnimationClip[] };

/** Фаза окружения: действует с t до следующей (до первой — само environment). */
export interface EnvPhase { t: number; background?: string; fog?: { color?: string; near?: number; far?: number }; exposure?: number;
  grade?: PostSpec["grade"]; vignette?: number; bloom?: number }

class Engine {
  renderer!: THREE.WebGLRenderer;
  scene = new THREE.Scene();
  camera = new THREE.PerspectiveCamera(40, 9 / 16, 0.05, 60);
  spec!: SceneSpec;
  room: RoomBuild | null = null;
  characters: Record<string, Character> = {};
  /** Ключи героев-«игрушек» (critter/kodex/deskbot): ``move`` [{t, position, ease}] — где стоит, ``visible`` [{t, on}]. */
  charKeys: Record<string, { move?: Key[]; visible?: Key[] }> = {};
  objects: { spec: ObjectSpec; node: THREE.Group; inner: THREE.Object3D; prop?: Prop; light?: THREE.Light }[] = [];
  lights: { spec: LightSpec; light: THREE.Light }[] = [];
  gltfCache = new Map<string, Promise<Loaded>>();
  loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
  library: Library | null = null;
  /** Какая модель библиотеки встала на место объекта (или "fallback"). */
  modelChoice: Record<string, string> = {};
  textureLoader = new THREE.TextureLoader();
  warnings: string[] = [];
  probe!: CanvasRenderingContext2D;
  fill: THREE.PointLight | null = null;
  post: PostFX | null = null;
  cube: { cam: THREE.CubeCamera; rt: THREE.WebGLCubeRenderTarget; pmrem: THREE.PMREMGenerator; env: THREE.WebGLRenderTarget | null;
    sig: string } | null = null;
  fx: { light: THREE.Light; spec: LightSpec; beam?: THREE.Mesh; halo?: THREE.Sprite }[] = [];
  focus = 2;
  dof = 0;
  overlays: Overlays | null = null;
  toon: Toon | null = null;
  /** Слой принципов анимации (spec.animation; без него — пустой, время героев как есть). */
  anim: AnimLayer = new AnimLayer(undefined);
  /** Время слоя анимации на последнем кадре (мс) — в ms кадра. */
  msAnim = 0;
  /** CC0-ассеты (манифесты, текстуры, материалы, HDRI) — кэш на сцену. */
  cc0 = new Cc0Assets();

  load(ref: string): Promise<Loaded> {
    if (isCc0Ref(ref)) {
      // CC0-модель (Poly Haven glTF): адрес файла — из манифеста ассета, вложения (bin, текстуры) — рядом.
      if (!this.gltfCache.has(ref)) {
        this.gltfCache.set(ref, this.cc0.modelUrl(ref).then((url) => this.loader.loadAsync(url))
          .then((g: any) => ({ scene: g.scene, animations: g.animations || [] })));
      }
      return this.gltfCache.get(ref)!;
    }
    const lib = typeof ref === "string" && ref.startsWith("lib:");
    // builtin/ — можно с подкаталогом (builtin/abaddon/vanya.glb); сегменты из одних точек — нет.
    const okRef = lib ? /^lib:[a-z0-9_]+\/[a-z0-9_]+\.glb$/.test(ref)
      : /^[A-Za-z0-9._-]+\/[A-Za-z0-9._-]+$/.test(ref) || (/^builtin\/[A-Za-z0-9_-]+\/[A-Za-z0-9._-]+$/.test(ref) && !/\/\.+$/.test(ref));
    if (!okRef) return Promise.reject(new Error(`плохая ссылка на модель: ${ref}`));
    if (!this.gltfCache.has(ref)) {
      // builtin/… — модели самого движка (node/scene3d/assets), lib:… — библиотека вещей (models3d), остальное — паки.
      const url = lib ? LIB_ORIGIN + ref.slice(4) : ref.startsWith("builtin/") ? "http://scene3d.local/assets/" + ref.slice(8) : ASSET_BASE + ref;
      this.gltfCache.set(ref, this.loader.loadAsync(url).then((g: any) => ({ scene: g.scene, animations: g.animations || [] })));
    }
    return this.gltfCache.get(ref)!;
  }

  loadTexture(ref: string): Promise<THREE.Texture> {
    return this.textureLoader.loadAsync(ASSET_BASE + ref);
  }

  async init(spec: SceneSpec) {
    this.spec = spec;
    // Шрифты интерфейса — до экранов и слоёв поверх кадра (их канвасы рисуются этими шрифтами).
    await loadUiFonts();
    // Эмодзи twemoji для надписей мем-серий (чат, пузыри) — до сборки вещей: их канвасы рисуются сразу.
    if ((spec.objects || []).some((o) => ["chat_panel", "chat_bubble", "alert_plate"].includes(String(o.primitive)))) await preloadEmoji();
    // Всё «случайное» внутри three (шум AO, uuid) — от засеянного ГПСЧ: одинаково в любом браузере и куске.
    Math.random = rng(20261102);
    const W = spec.width || 1080, H = spec.height || 1920;
    const canvas = document.getElementById("c") as HTMLCanvasElement;
    canvas.width = W;
    canvas.height = H;
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: spec.quality?.antialias ?? true, preserveDrawingBuffer: true, powerPreference: "high-performance" });
    this.renderer.setPixelRatio(1);
    this.renderer.setSize(W, H, false);
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    const tm = spec.environment?.toneMapping || "aces";
    this.renderer.toneMapping = tm === "agx" ? THREE.AgXToneMapping : tm === "neutral" ? THREE.NeutralToneMapping : THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = spec.environment?.exposure ?? 1;
    this.renderer.shadowMap.enabled = spec.quality?.shadows ?? true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.camera.aspect = W / H;
    this.camera.near = spec.camera?.near ?? 0.05;
    this.camera.far = spec.camera?.far ?? 60;
    this.camera.updateProjectionMatrix();

    const env = spec.environment || {};
    this.scene.background = new THREE.Color(env.background || "#151821");
    if (env.fog !== false) {
      const f = env.fog || {};
      this.scene.fog = new THREE.Fog(f.color || env.background || "#151821", f.near ?? 7, f.far ?? 22);
    }
    // Мягкие отражения: процедурное окружение «комната», слабо (ночью свет дают лампы).
    const pmrem = new THREE.PMREMGenerator(this.renderer);
    this.scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    this.scene.environmentIntensity = env.envIntensity ?? 0.15;
    pmrem.dispose();
    if (env.hdri) {
      // HDRI вместо процедурной «комнаты»: отражения и рассеянный свет, по просьбе — фон; в toon — ещё заливка цветом HDRI.
      const fill = await setupHdri(this.scene, this.renderer, env.hdri, this.cc0, this.warnings,
        { toon: !!env.toon, envIntensity: env.envIntensity });
      if (fill) this.addLight(fill, this.scene);
    }

    if (spec.room) {
      this.room = buildRoom(spec.room);
      this.scene.add(this.room.group);
      if (spec.room.materials) await roomMaterials(this.room, spec.room.materials, this.cc0, this.warnings);
    }
    for (const l of spec.lights || []) this.addLight(l, this.scene);
    const fill = spec.camera?.fill;
    if (fill) {
      // Через addLight: ключи яркости (keys) и мигание работают так же, как у остальных ламп.
      this.fill = this.addLight({ type: "point", id: "camera_fill", color: fill.color || "#ffe8d0", intensity: fill.intensity ?? 0.6,
        distance: fill.distance ?? 4, decay: 2, keys: fill.keys }, this.scene) as THREE.PointLight;
    }
    this.anim = new AnimLayer(spec.animation, spec.characters || []);
    for (const c0 of spec.characters || []) {
      const c = this.anim.prepare(c0 as any) as typeof c0;
      const ch = c.style === "voxel" ? createVoxelCharacter(c as VoxelCharacterSpec)
        : c.style === "deskbot" ? createDeskbot(c as DeskbotSpec)
        : c.style === "critter" ? createCritter(c as CritterSpec)
        : c.style === "kodex" ? createKodex(c as unknown as KodexSpec)
        : c.style === "kodex2" ? createKodex2(c as unknown as Kodex2Spec)
        : (c as any).style === "meme_user" ? createMemeUser(c as unknown as MemeUserSpec)
        : await createCharacter(c as CharacterSpec, (r) => this.load(r), (r) => this.loadTexture(r));
      this.characters[c.id] = ch;
      const ck = c as any;
      if (ck.move || ck.visible) this.charKeys[c.id] = { move: ck.move, visible: ck.visible };
      this.scene.add(ch.root);
    }
    // Библиотека вещей — только если сцена на неё ссылается (без неё сцены грузятся как раньше).
    if ((spec.objects || []).some((o) => isLibraryRef(o.model))) this.library = await loadLibrary(this.warnings);
    for (const o of spec.objects || []) await this.addObject(o);
    // Родители объектов — после того как созданы все.
    for (const o of this.objects) {
      if (o.spec.parent) {
        const p = this.objects.find((x) => x.spec.id === o.spec.parent);
        if (!p) this.warnings.push(`объект ${o.spec.id}: нет родителя ${o.spec.parent}`);
        else p.inner.add(o.node);
      }
    }
    // Пряди захлёста, смазы, ударные спрайты, камера по событиям — до toon (пряди получают cel и обводку).
    this.anim.attach(this.scene, this.characters, spec, this.charKeys);
    const probe = document.createElement("canvas");
    probe.width = 27;
    probe.height = 48;
    this.probe = probe.getContext("2d", { willReadFrequently: true })!;
    // Шейдеры и тени — заранее, чтобы первый кадр не отличался.
    if (spec.environment?.style === "lowpoly") {
      // Лоу-поли: у мебели и декораций плоские грани и матовый цвет; игрушки (toy:*) — гладкие, светящееся — как есть.
      this.scene.traverse((o: any) => {
        if (!o.isMesh || String(o.name).startsWith("toy:") || String(o.name).startsWith("voxel:")) return;
        for (const m of Array.isArray(o.material) ? o.material : [o.material]) {
          if (!m || !("roughness" in m) || String(m.name).startsWith("surface:")) continue;
          m.flatShading = true;
          m.normalMap = null;
          if (!(m.metalness > 0.4)) m.roughness = Math.max(m.roughness, 0.8);
          m.needsUpdate = true;
        }
      });
    }
    if (spec.environment?.style === "flat") {
      // Блокинг: всё матовое, без бликов и металла — ровные цвета, читается форма и место.
      this.scene.traverse((o: any) => {
        if (!o.isMesh) return;
        for (const m of Array.isArray(o.material) ? o.material : [o.material]) {
          if (m && "roughness" in m && !(m.emissive && m.emissiveIntensity > 0.05 && m.emissive.getHex())) {
            m.roughness = Math.max(m.roughness, 0.9);
            m.metalness = 0;
            m.normalMap = null;
            m.needsUpdate = true;
          }
        }
      });
    }
    if (env.reflections) {
      const rt = new THREE.WebGLCubeRenderTarget(env.reflections.size ?? 128, { type: THREE.UnsignedByteType });
      const cam = new THREE.CubeCamera(0.05, 30, rt);
      cam.position.set(...(env.reflections.position as [number, number, number]));
      this.scene.add(cam);
      this.cube = { cam, rt, pmrem: new THREE.PMREMGenerator(this.renderer), env: null, sig: "" };
      this.scene.environmentIntensity = env.reflections.intensity ?? 1;
    }
    if (spec.overlays?.length) this.overlays = new Overlays(spec.overlays, W, H);
    const toon = resolveToon(env.toon, (m) => this.warnings.push(m));
    if (toon) {
      // Toon — после всех персонажей и вещей: материалы → cel, обводки, последний проход «бумага».
      this.toon = new Toon(toon, W, H);
      this.toon.configureRenderer(this.renderer);
      this.toon.apply(this.scene);
    }
    const post = env.post || (this.toon ? { ao: 0, bloom: false as const, vignette: 0.18, grain: 0, ca: 0 } : null);
    if (post) this.post = new PostFX(this.renderer, this.scene, this.camera, W, H, post, spec.quality?.antialias === false ? 0 : 4,
      this.toon ? [this.toon.pass] : []);
    this.renderer.compile(this.scene, this.camera);
    (this as any).presetRt = new PresetRuntime(this);
    return { warnings: this.warnings, models: this.modelChoice, characters: Object.fromEntries(Object.entries(this.characters).map(([k, v]) => [k, { height: v.height }])) };
  }

  addLight(l: LightSpec, parent: THREE.Object3D): THREE.Light {
    const color = new THREE.Color(l.color || "#ffffff");
    let light: THREE.Light;
    const sh = l.shadow || {};
    const size = sh.size ?? this.spec.quality?.shadowSize ?? 2048;
    if (l.type === "ambient") light = new THREE.AmbientLight(color, l.intensity ?? 0.2);
    else if (l.type === "hemisphere") light = new THREE.HemisphereLight(color, new THREE.Color(l.ground || "#3a2c22"), l.intensity ?? 0.4);
    else if (l.type === "directional") {
      const d = new THREE.DirectionalLight(color, l.intensity ?? 1);
      d.position.set(...((l.position || [3, 5, 2]) as [number, number, number]));
      d.target.position.set(...((l.target || [0, 0, 0]) as [number, number, number]));
      parent.add(d.target);
      if (l.castShadow) {
        d.castShadow = true;
        d.shadow.mapSize.set(size, size);
        // Камера тени неподвижна и охватывает комнату — тени не «плывут» и не дрожат.
        const ext = sh.extent ?? (this.room ? Math.max(this.room.bounds.maxX - this.room.bounds.minX, this.room.bounds.maxZ - this.room.bounds.minZ) * 0.75 : 5);
        const cam = d.shadow.camera as THREE.OrthographicCamera;
        cam.left = -ext; cam.right = ext; cam.top = ext; cam.bottom = -ext;
        cam.near = sh.near ?? 0.5;
        cam.far = sh.far ?? 30;
        d.shadow.bias = sh.bias ?? -0.0004;
        d.shadow.normalBias = sh.normalBias ?? 0.02;
        d.shadow.radius = sh.radius ?? 3;
        snapShadow(d);
      }
      light = d;
    } else if (l.type === "spot") {
      const s = new THREE.SpotLight(color, l.intensity ?? 10, l.distance ?? 0, (l.angle ?? 40) * D2R, l.penumbra ?? 0.5, l.decay ?? 2);
      s.position.set(...((l.position || [0, 2.5, 0]) as [number, number, number]));
      s.target.position.set(...((l.target || [0, 0, 0]) as [number, number, number]));
      parent.add(s.target);
      if (l.castShadow) {
        s.castShadow = true;
        s.shadow.mapSize.set(size, size);
        s.shadow.bias = sh.bias ?? -0.0005;
        s.shadow.normalBias = sh.normalBias ?? 0.02;
        s.shadow.radius = sh.radius ?? 3;
      }
      light = s;
    } else {
      const p = new THREE.PointLight(color, l.intensity ?? 5, l.distance ?? 0, l.decay ?? 2);
      p.position.set(...((l.position || [0, 2, 0]) as [number, number, number]));
      if (l.castShadow) {
        p.castShadow = true;
        const ps = Math.min(size, 1024);
        p.shadow.mapSize.set(ps, ps);
        p.shadow.bias = sh.bias ?? -0.002;
        p.shadow.normalBias = sh.normalBias ?? 0.025;
        p.shadow.radius = sh.radius ?? 4;
        p.shadow.camera.near = sh.near ?? 0.05;
        p.shadow.camera.far = sh.far ?? 12;
      }
      light = p;
    }
    light.name = l.id || l.type;
    (light as any).userData.baseIntensity = light.intensity;
    parent.add(light);
    if (l.beam || l.halo) {
      const fx: Engine["fx"][number] = { light, spec: l };
      const pos = new THREE.Vector3(...((l.position || [0, 0, 0]) as [number, number, number]));
      if (l.beam && l.type === "spot") {
        const len = l.beam.length ?? 2.5;
        const rad = l.beam.radius ?? len * Math.tan((l.angle ?? 40) * D2R * 0.8);
        const b = beamMesh(l.beam.color || l.color || "#ffffff", len, rad);
        b.position.copy(pos);
        const dir = new THREE.Vector3(...((l.target || [0, 0, 0]) as [number, number, number])).sub(pos).normalize();
        b.quaternion.setFromUnitVectors(new THREE.Vector3(0, -1, 0), dir);
        parent.add(b);
        fx.beam = b;
      }
      if (l.halo) {
        const h = haloSprite(l.halo.color || l.color || "#ffffff", l.halo.size ?? 0.3);
        h.position.copy(pos);
        parent.add(h);
        fx.halo = h;
      }
      this.fx.push(fx);
    }
    this.lights.push({ spec: l, light });
    return light;
  }

  /** Модель библиотеки для объекта или null (нет библиотеки, варианта, якоря для деталей, файла) — тогда замена. */
  async libraryModel(o: ObjectSpec): Promise<{ entry: LibModel; g: Loaded } | null> {
    if (this.spec.models?.off) return null;
    // CC BY — только когда сцена обещает подпись авторов (models.attribution: клип пишет строки атрибуции в описание).
    const entry = pickModel(this.library, o.model!, { seed: `${this.modelSeed()}|${o.variantSeed ?? ""}`, key: o.id, tags: o.modelTags,
      allowAttribution: !!this.spec.models?.attribution });
    if (!entry) {
      if (this.library) this.warnings.push(`объект ${o.id}: в библиотеке нет «${o.model}» — процедурная замена`);
      return null;
    }
    const missing = (o.mounts || []).find((m) => !entry.anchors?.[m.anchor]);
    if (missing) {
      this.warnings.push(`объект ${o.id}: у ${entry.id} нет якоря ${missing.anchor} — процедурная замена`);
      return null;
    }
    try {
      return { entry, g: await this.load("lib:" + entry.file) };
    } catch (e) {
      this.warnings.push(`объект ${o.id}: файл ${entry.file} не загрузился — процедурная замена`);
      return null;
    }
  }

  /**
   * Засев вариантов сцены: models.seed, иначе — от содержания ролика (подписи, герои, длительность): у разных роликов
   * разные вещи, у одного ролика — одни и те же в любом куске рендера.
   */
  modelSeed(): string {
    const s = this.spec;
    if (s.models?.seed !== undefined) return String(s.models.seed);
    return String(hashSeed(JSON.stringify([s.duration ?? 0, (s.characters || []).map((c: any) => c.id), s.overlays || []])));
  }

  /** Замена модели: детали fallback (или примитив самого объекта); узел с id объекта остаётся — к нему крепятся дети. */
  async addFallback(o: ObjectSpec) {
    this.modelChoice[o.id] = "fallback";
    const { model: _m, fallback, mounts: _mt, fitMax: _f, ...rest } = o;
    if (!fallback?.length && o.primitive) return this.addObject(rest as ObjectSpec);
    await this.addObject({ ...rest, primitive: "group" } as ObjectSpec);
    for (const part of fallback || []) await this.addObject(part);
  }

  async addObject(o: ObjectSpec) {
    let libHit: { entry: LibModel; g: Loaded } | null = null;
    if (o.model && isLibraryRef(o.model)) {
      libHit = await this.libraryModel(o);
      if (!libHit) return this.addFallback(o);
      this.modelChoice[o.id] = libHit.entry.id;
    }
    let cc0Hit: Loaded | null = null;
    if (o.model && isCc0Ref(o.model)) {
      try {
        cc0Hit = await this.load(o.model);
        this.modelChoice[o.id] = o.model;
      } catch (e) {
        this.warnings.push(`объект ${o.id}: ${(e as Error).message} — ${o.fallback?.length || o.primitive ? "замена" : "пусто"}`);
        return this.addFallback(o);
      }
    }
    const node = new THREE.Group();
    node.name = `obj:${o.id}`;
    let inner: THREE.Object3D;
    let prop: Prop | undefined;
    if (o.primitive === "group" && !o.model) {
      inner = new THREE.Group();
      inner.add(new THREE.Group());
    } else if (o.model) {
      const g = libHit ? libHit.g : await this.load(o.model);
      const src = g.scene.clone(true);
      // Материалы — свои у каждого экземпляра (перекраска не задевает соседей).
      src.traverse((c: any) => {
        if (c.isMesh) {
          c.material = Array.isArray(c.material) ? c.material.map((m: THREE.Material) => m.clone()) : c.material.clone();
          // Светильник не загораживает собственный свет (абажур без тени).
          c.castShadow = o.castShadow ?? !o.light;
          c.receiveShadow = o.receiveShadow ?? true;
          // Мелкие вещи библиотеки — с обводкой тоньше (клавиши, кружка), как у процедурных.
          if (libHit && c.userData.outlineScale === undefined && libHit.entry.outline !== undefined) c.userData.outlineScale = libHit.entry.outline;
        }
      });
      if (cc0Hit) prepareCc0Model(src, { normalToon: o.normalToon, detail: o.detail });
      inner = new THREE.Group();
      inner.add(src);
      if ((o.anchor || "bottom-center") === "bottom-center") {
        src.updateMatrixWorld(true);
        const box = new THREE.Box3().setFromObject(src);
        src.position.set(-(box.min.x + box.max.x) / 2, -box.min.y, -(box.min.z + box.max.z) / 2);
      }
    } else {
      const p = o.params || {};
      const kind = o.primitive || "box";
      prop = kind === "mug" ? mug(p) : kind === "robot_disc" ? robotDisc(p) : kind === "string_lights" ? stringLights(p.points || [[0, 0, 0], [1, 0, 0]], p)
        : kind === "poster" ? poster(p) : kind === "blob_shadow" ? blobShadow(p) : kind === "display" ? display(p)
        : kind === "button_panel" ? buttonPanel(p) : kind === "ui_screen" ? uiScreen(p)
        : kind === "coin_jar" ? coinJar(p) : kind === "tablet" ? drawingTablet(p) : kind === "stylus" ? stylus(p)
        : kind === "monitor" ? monitor(p) : kind === "keyboard" ? keyboard(p) : kind === "plant" ? plant(p)
        : kind === "desk_lamp" ? deskLamp(p) : kind === "window_frame" ? windowFrame(p) : kind === "thought_bubble" ? thoughtBubble(p) : kind === "helper_bot" ? (p.style === "voxel" ? critterHelper(p) : helperBot(p))
        : MEME_PROPS[kind] ? MEME_PROPS[kind](p)
        : primitive(kind, p);
      inner = new THREE.Group();
      inner.add(prop.object);
      const cc0Surf = materialSpec(p.surface);
      const cc0Mat = cc0Surf ? await this.cc0.material(cc0Surf).catch((e: Error) => {
        this.warnings.push(`объект ${o.id}: ${e.message} — без поверхности`);
        return null;
      }) : null;
      if (p.surface && (!cc0Surf || cc0Mat)) {
        // PBR-поверхность: UV в метрах с учётом масштаба объекта (процедурная surfaces.ts или CC0-карты).
        const sf: SurfaceSpec = typeof p.surface === "string" ? { kind: p.surface } : p.surface;
        const s0 = o.scale ?? 1;
        const sc = Array.isArray(s0) ? s0 : [s0, s0, s0];
        prop.object.traverse((c: any) => {
          if (!c.isMesh || c.userData.keepMaterial) return;
          const g = c.geometry.clone();
          g.scale(sc[0], sc[1], sc[2]);
          c.geometry = g;
          c.updateWorldMatrix(true, false);
          if (cc0Mat) surfaceMesh(c, cc0Mat);
          else applySurface(c, sf);
          c.geometry.scale(1 / sc[0], 1 / sc[1], 1 / sc[2]);
        });
      }
    }
    // Масштаб — у внутреннего узла, чтобы дети (parent) не растягивались вместе с ним.
    const s = o.scale ?? 1;
    let sc = Array.isArray(s) ? s : [s, s, s];
    if (o.fit && o.model) {
      const box = new THREE.Box3().setFromObject(inner.children[0]);
      const size = box.getSize(new THREE.Vector3());
      sc = [o.fit[0] / Math.max(1e-4, size.x), o.fit[1] / Math.max(1e-4, size.y), o.fit[2] / Math.max(1e-4, size.z)];
    } else if (o.fitMax && (libHit || cc0Hit)) {
      // Равномерно: вещь библиотеки встаёт в место процедурной, не искажаясь (габарит — из манифеста; у CC0 — по модели).
      const size = libHit ? libHit.entry.size : new THREE.Box3().setFromObject(inner.children[0]).getSize(new THREE.Vector3()).toArray();
      const k = Math.min(...o.fitMax.map((v, i) => (v > 0 ? v / Math.max(1e-4, size[i]) : Infinity)));
      if (Number.isFinite(k)) sc = sc.map((v) => v * k);
    }
    const scaled = new THREE.Group();
    scaled.scale.set(sc[0], sc[1], sc[2]);
    scaled.add(inner.children[0]);
    inner.add(scaled);
    if (o.materials) {
      applyMaterials(inner, plainMaterials(o.materials));
      await objectMaterials(inner, o.materials, this.cc0, this.warnings, o.id);
    }
    node.add(inner);
    let light: THREE.Light | undefined;
    if (o.light) light = this.addLight(o.light, node);
    this.scene.add(node);
    this.objects.push({ spec: o, node, inner, prop, light });
    // Детали на якорях модели (экран, лампочка): своя группа в осях модели, масштаб — под размер якоря.
    for (const m of (libHit && o.mounts) || []) {
      const a = libHit!.entry.anchors![m.anchor];
      const g = new THREE.Group();
      g.name = `mount:${o.id}:${m.anchor}`;
      g.position.set(a.pos[0], a.pos[1], a.pos[2]);
      if (a.rot) g.rotation.set(a.rot[0] * D2R, a.rot[1] * D2R, a.rot[2] * D2R);
      if (m.size && a.size) g.scale.setScalar(Math.min(a.size[0] / Math.max(1e-4, m.size[0]), a.size[1] / Math.max(1e-4, m.size[1])));
      scaled.add(g);
      for (const part of m.parts) {
        const before = this.objects.length;
        await this.addObject(part);
        for (const x of this.objects.slice(before)) if (!x.spec.parent && x.node.parent === this.scene) g.add(x.node);
      }
    }
  }

  /** Фаза окружения на t: фон, туман, экспозиция, цветокоррекция (до первой фазы — исходное окружение). */
  applyPhase(t: number) {
    const env = this.spec.environment || {};
    const list = env.phases || [];
    if (!list.length) return;
    let ph: EnvPhase | null = null;
    for (const p of list) if (p.t <= t + 1e-9) ph = p;
    const base = { background: env.background, fog: env.fog || undefined, exposure: env.exposure, grade: env.post?.grade,
      vignette: env.post?.vignette, bloom: env.post?.bloom ? env.post.bloom.strength : undefined };
    const cur = { ...base, ...(ph || {}) };
    // Фон-HDRI (environment.hdri.background) — текстура, не цвет: фазы его не перекрашивают.
    if ((this.scene.background as THREE.Color)?.isColor) (this.scene.background as THREE.Color).set(cur.background || "#151821");
    if (this.scene.fog instanceof THREE.Fog && cur.fog) {
      this.scene.fog.color.set(cur.fog.color || cur.background || "#151821");
      this.scene.fog.near = cur.fog.near ?? 7;
      this.scene.fog.far = cur.fog.far ?? 22;
    }
    this.renderer.toneMappingExposure = cur.exposure ?? 1;
    if (this.post) this.post.setLook({ grade: cur.grade, vignette: cur.vignette, bloom: cur.bloom !== undefined ? { strength: cur.bloom } : false });
  }

  /** Поставить всё на момент t (детерминированно). */
  update(t0: number) {
    this.applyPhase(t0);
    if (this.toon) this.toon.update(t0);
    // Движение «лесенкой» (стиль psx, matstyle.animFps / camFps): позы, вещи и свет — на ступенчатом времени t,
    // камера — на своём tc; эффекты кадра (зерно, атмосфера, фазы) — на настоящем t0. Без полей t = tc = t0.
    const { anim: t, cam: tc } = sceneTimes(this.spec.environment, t0);
    // Сначала где стоит (move), потом поза: прижим к полу героя считает от его основания на этот t.
    for (const [id, k] of Object.entries(this.charKeys)) {
      const ch = this.characters[id];
      const pos = k.move ? sampleVec(k.move, t, "position") : undefined;
      if (pos) ch.root.position.set(pos[0], pos[1], pos[2]);
      if (k.visible) ch.root.visible = sampleKeys<boolean>(k.visible, t, "on", (a, b, kk) => (kk < 1 ? a : b)) !== false;
    }
    for (const ch of Object.values(this.characters)) ch.update(this.anim.charTime(ch.id, t));
    this.attachCharacters(t);
    for (const l of this.lights) {
      let k = 1;
      for (const f of l.spec.flicker || []) {
        const dt = t - f.t;
        const dur = f.duration ?? 0.5;
        if (dt >= 0 && dt <= dur) k *= 1 - (f.amount ?? 0.5) * Math.exp(-4 * dt) * (0.5 + 0.5 * Math.sin(dt * 47 + 1.3)) ;
      }
      const ki = l.spec.keys ? sampleNumber(l.spec.keys, t, "intensity") : undefined;
      l.light.intensity = (ki ?? (l.light as any).userData.baseIntensity) * k;
    }
    for (const f of this.fx) {
      // Опора яркости луча/ореола — наибольшая сила света (в ключах свет может стартовать с нуля).
      const peak = Math.max(1e-6, (f.light as any).userData.baseIntensity || 0, ...(f.spec.keys || []).map((k: any) => Number(k.intensity) || 0));
      const level = Math.max(0, f.light.intensity / peak);
      if (f.beam) {
        (f.beam.material as THREE.ShaderMaterial).uniforms.opacity.value = (f.spec.beam!.opacity ?? 0.18) * level;
        f.beam.visible = level > 0.003;
      }
      if (f.halo) {
        f.halo.material.opacity = Math.min(1, (f.spec.halo!.opacity ?? 0.8) * level);
        f.halo.visible = level > 0.003;
      }
    }
    // Объекты: сначала без родителя (их мир нужен детям), потом дети.
    const ordered = this.objects.slice().sort((a, b) => depth(a.spec, this.objects) - depth(b.spec, this.objects));
    for (const o of ordered) this.placeObject(o, t);
    this.placeCamera(tc);
    const ta = performance.now();
    this.anim.update(t, this.camera);
    this.msAnim = performance.now() - ta;
    (this as any).presetRt?.update(t0);
  }

  /** Герой на кости другого (CharacterSpec.attach): после поз всех героев корень сдвигается так, что его точка хвата —
   * у кости цели (вес окна смешивает со своим путём). Цели — уже поставленные на этот t герои (порядок спеки). */
  attachCharacters(t: number) {
    const Y = new THREE.Vector3(0, 1, 0);
    for (const cs of (this.spec.characters || []) as CharacterSpec[]) {
      if (!cs.attach?.length) continue;
      const ch = this.characters[cs.id];
      if (!ch) continue;
      for (const a of cs.attach) {
        const w = windowWeight(t, a.start, a.end, a.fadeIn ?? 0, a.fadeOut ?? 0.25);
        if (w <= 0) continue;
        const [tid, tb] = a.to.split(":");
        const tc = this.characters[tid];
        if (!tc || tc === ch) continue;
        const off = a.offset || [0, 0, 0], at = a.at || [0, 0, 0];
        const target = tc.boneWorld(tb || "hand_r", new THREE.Vector3())
          .add(new THREE.Vector3(-off[0], off[1], off[2]).applyAxisAngle(Y, tc.yawAt(t) * D2R));
        ch.root.updateMatrixWorld(true);
        const grip = ch.boneWorld(a.bone || "spine_03", new THREE.Vector3())
          .add(new THREE.Vector3(-at[0], at[1], at[2]).applyAxisAngle(Y, ch.yawAt(t) * D2R));
        ch.root.position.addScaledVector(target.sub(grip), w);
        ch.root.updateMatrixWorld(true);
        // floor: ноги волочатся по земле, а не уходят в неё — нижняя из костей стоп не ниже floor + sole.
        if (a.floor !== undefined) {
          const low = ["foot_l", "foot_r", "ball_l", "ball_r"].reduce((m, n) => (ch.bones[n] ? Math.min(m, ch.boneWorld(n, new THREE.Vector3()).y) : m), Infinity);
          const need = a.floor + (a.sole ?? 0.03) - low;
          if (Number.isFinite(low) && need > 0) {
            ch.root.position.y += need;
            ch.root.updateMatrixWorld(true);
          }
        }
      }
    }
  }

  placeObject(o: Engine["objects"][number], t: number) {
    const s = o.spec;
    const visible = s.visible ? sampleKeys<boolean>(s.visible, t, "on", (a, b, k) => (k < 1 ? a : b)) : true;
    o.node.visible = visible !== false;
    let pos = s.position || [0, 0, 0];
    let rot = s.rotation || [0, 0, 0];
    if (s.path && s.path.length) {
      pos = samplePath(s.path, t);
      rot = [rot[0], facingYaw(s.path, s.facing, t, rot[1]), rot[2]];
    }
    if (s.keys && s.keys.length) {
      pos = sampleVec(s.keys, t, "position") ?? pos;
      const r = sampleVec(s.keys, t, "rotation");
      if (r) rot = r;
    }
    o.node.position.set(pos[0], pos[1], pos[2]);
    o.node.rotation.set(rot[0] * D2R, rot[1] * D2R, rot[2] * D2R);
    // Ключ scale (число или [x, y, z]) — вещь сжимается/растёт («краткая выжимка» уменьшается).
    const scl = s.keys && s.keys.length ? sampleKeys<number | number[]>(s.keys, t, "scale", (a, b, k) => (Array.isArray(a)
      ? a.map((v, i) => v + ((Array.isArray(b) ? b[i] : b) - v) * k) : a + ((b as number) - a) * k)) : undefined;
    if (scl !== undefined) {
      const v = Array.isArray(scl) ? scl : [scl, scl, scl];
      o.node.scale.set(Math.max(1e-4, v[0]), Math.max(1e-4, v[1]), Math.max(1e-4, v[2]));
    }
    // Тряска (удар): смещение и наклон внутреннего узла, затухающие.
    o.inner.position.set(0, 0, 0);
    o.inner.rotation.set(0, 0, 0);
    for (const sh of s.shakes || []) {
      const amp = sh.amp ?? 0.01, f = sh.freq ?? 9, dec = sh.decay ?? 5, dur = sh.duration ?? 1.5;
      o.inner.position.x += shake(t, sh.t, amp, f, dec, 0, dur);
      o.inner.position.z += shake(t, sh.t, amp * 0.6, f * 1.13, dec, 1.7, dur);
      const r = (sh.rot ?? 2) * D2R;
      o.inner.rotation.z += shake(t, sh.t, r, f * 0.9, dec, 0.6, dur);
      o.inner.rotation.x += shake(t, sh.t, r * 0.7, f * 1.07, dec, 2.4, dur);
      o.inner.position.y += Math.abs(shake(t, sh.t, amp * 0.4, f * 1.5, dec * 1.3, 0.3, dur));
    }
    if (o.prop?.update) {
      const state: Record<string, any> = {};
      for (const k of s.state || []) if (t >= k.t) Object.assign(state, k);
      o.prop.update(t, state);
    }
    // Поводок и прочие «связки» между героями (meme_props_rap.ts): концы — кости персонажей на этот t.
    if ((o.prop as any)?.link) (o.prop as any).link(this.characters, t, o.node);
    // Крепление к кости персонажа: вес w смешивает «свободное» положение и «в руке».
    if (s.attach && s.attach.length) {
      o.node.updateMatrixWorld(true);
      for (const a of s.attach) {
        const ww = windowWeight(t, a.start, a.end, a.fadeIn ?? 0, a.fadeOut ?? 0.25);
        if (ww <= 0) continue;
        const [cid, bone] = a.to.split(":");
        const ch = this.characters[cid];
        if (!ch) continue;
        const hand = ch.boneWorld(bone || "hand_r", new THREE.Vector3());
        const yaw = ch.yawAt(t) * D2R;
        const off = a.offset || [0, 0, 0];
        // Смещение в осях персонажа: [вправо, вверх, вперёд].
        let q = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), yaw);
        const b = ch.bones[bone || "hand_r"];
        if (a.orient && b) {
          // Поворот кости от позы привязки (лицо в +z, курс 0): мировой поворот кости × обратный в привязке.
          if (!b.userData.bindQuat) b.userData.bindQuat = b.getWorldQuaternion(new THREE.Quaternion()).premultiply(
            new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), -yaw));
          q = b.getWorldQuaternion(new THREE.Quaternion()).multiply(b.userData.bindQuat.clone().invert());
        }
        const offW = new THREE.Vector3(-off[0], off[1], off[2]).applyQuaternion(q);
        hand.add(offW);
        // Мир родителя — на этот t (а не с прошлого кадра): кадры считаются в любом порядке.
        if (o.node.parent) o.node.parent.updateWorldMatrix(true, false);
        const parentInv = o.node.parent ? o.node.parent.matrixWorld.clone().invert() : new THREE.Matrix4();
        const local = hand.clone().applyMatrix4(parentInv);
        const freeY = o.node.position.y;
        o.node.position.lerp(local, ww);
        // Пока предмет «отпускают» (fadeOut), он не проходит сквозь опору: не ниже свободного положения.
        if (a.settle !== false && t > a.end - (a.fadeOut ?? 0.25)) o.node.position.y = Math.max(o.node.position.y, freeY);
        if (a.orient && b) {
          const pq = o.node.parent ? o.node.parent.getWorldQuaternion(new THREE.Quaternion()).invert() : new THREE.Quaternion();
          o.node.quaternion.slerp(pq.multiply(q), ww);
        } else if (a.upright !== false) {
          const target = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), yaw + (rot[1] || 0) * D2R);
          o.node.quaternion.slerp(target, ww);
        }
      }
    }
  }

  placeCamera(t: number) {
    const cs = this.spec.camera;
    if (!cs || !cs.keys?.length) {
      this.camera.position.set(0, 1.5, 3);
      this.camera.lookAt(0, 1, 0);
      return;
    }
    // Ключи с rel: позиция/цель в осях персонажа ([вправо, вверх, вперёд] от его корня).
    const resolve = (k: CameraKey, field: "position" | "target") => {
      const v = k[field];
      if (!v) return undefined;
      if (!k.rel) return v;
      const ch = this.characters[k.rel];
      if (!ch) return v;
      const yaw = ch.yawAt(t) * D2R;
      const p = new THREE.Vector3(-v[0], v[1], v[2]).applyAxisAngle(new THREE.Vector3(0, 1, 0), yaw).add(ch.root.position);
      return [p.x, p.y, p.z];
    };
    const keys = cs.keys.map((k) => {
      const f = k.follow ? this.followShot(k, t) : null;
      return { ...k, position: f ? f.position : resolve(k, "position"), target: f ? f.target : resolve(k, "target") };
    });
    const pos = sampleVec(keys, t, "position") || [0, 1.5, 3];
    const tgt = sampleVec(keys, t, "target") || [0, 1, 0];
    const fov = sampleNumber(keys, t, "fov") ?? cs.fov ?? 40;
    const roll = sampleAngle(keys, t, "roll") ?? 0;
    this.dof = sampleNumber(keys, t, "dof") ?? 0;
    // Фишай и вспышка удара (post.ts, LensShader): ключи камеры; flash — ещё и затухающие вспышки camera.flashes.
    {
      let fl = sampleNumber(keys, t, "flash") ?? 0;
      for (const f of (cs as any).flashes || []) {
        const d = t - f.t;
        if (d >= 0 && d < (f.duration ?? 0.25)) fl = Math.max(fl, (f.amount ?? 0.85) * Math.pow(1 - d / (f.duration ?? 0.25), 2));
      }
      this.post?.setLens(sampleNumber(keys, t, "fisheye") ?? 0, fl);
    }
    // Камера не в стене: держим внутри комнаты с отступом (кроме открытой декорации, clamp: false, и кадров free).
    let active: CameraKey | undefined;
    for (const k of cs.keys) if (k.t <= t + 1e-9) active = k;
    const free = !!(active ?? cs.keys[0]).free;
    if (this.room && cs.clamp !== false && !free) {
      const m = cs.margin ?? 0.12, b = this.room.bounds;
      const cx = Math.min(b.maxX - m, Math.max(b.minX + m, pos[0]));
      const cy = Math.min(b.height - m, Math.max(0.1, pos[1]));
      const cz = Math.min(b.maxZ - m, Math.max(b.minZ + m, pos[2]));
      if (Math.abs(cx - pos[0]) + Math.abs(cy - pos[1]) + Math.abs(cz - pos[2]) > 1e-4 && !this.warnings.includes("camera_clamped")) this.warnings.push("camera_clamped");
      pos[0] = cx; pos[1] = cy; pos[2] = cz;
    }
    let sx = 0, sy = 0;
    for (const s of cs.shake || []) {
      sx += shake(t, s.t, s.amp ?? 0.01, 11, 6, 0, s.duration ?? 0.8);
      sy += shake(t, s.t, (s.amp ?? 0.01) * 0.7, 13, 6, 1.1, s.duration ?? 0.8);
    }
    this.camera.position.set(pos[0] + sx, pos[1] + sy, pos[2]);
    this.camera.up.set(0, 1, 0);
    this.camera.lookAt(tgt[0] + sx, tgt[1] + sy, tgt[2]);
    // Фокус — на цели кадра; ключ focus (м) переносит его (вставка-«телефон»: героиня за ним размыта).
    const focusKey = sampleNumber(keys, t, "focus");
    this.focus = Math.max(0.05, focusKey ?? new THREE.Vector3(tgt[0], tgt[1], tgt[2]).distanceTo(this.camera.position));
    if (roll) this.camera.rotateZ(roll * D2R);
    if (this.camera.fov !== fov) {
      this.camera.fov = fov;
      this.camera.updateProjectionMatrix();
    }
    if (cs.keepInFrame) this.keepInFrame(cs.keepInFrame);
    let cut: string[] = [];
    if (this.room && this.spec.room?.cutaway) {
      this.camera.updateMatrixWorld(true);
      cut = cutawayFor(this.room, this.camera.position);
    }
    for (const o of this.objects) {
      if (o.spec.hideAbove !== undefined && this.camera.position.y > o.spec.hideAbove) o.node.visible = false;
      if (o.spec.wall && cut.includes(o.spec.wall)) o.node.visible = false;
    }
    // Мягкая заливка от камеры (лица в тёмной сцене читаются, тени остаются от основного света).
    if (this.fill) this.fill.position.copy(this.camera.position).add(new THREE.Vector3(0, 0.15, 0));
  }

  /**
   * Головы (и ступни) названных персонажей — в кадре с запасом: не влезают — камера отъезжает назад
   * по линии взгляда (кадр шире, композиция та же). Голова не режется ни при какой позе.
   */
  keepInFrame(k: { ids?: string[]; margin?: number; feet?: boolean }) {
    const ids = k.ids && k.ids.length ? k.ids : Object.keys(this.characters);
    const m = k.margin ?? 0.08;
    const pts: THREE.Vector3[] = [];
    for (const id of ids) {
      const ch = this.characters[id];
      if (!ch) continue;
      // Голова с причёской: точки сферы вокруг её центра (у игрушки ~11% роста, у меша — по макушке).
      const c = headCenter(ch);
      const r = ch.head.r;
      for (const d of [[0, 1, 0], [1, 0, 0], [-1, 0, 0], [0, 0, 1], [0, 0, -1], [0.7, 0.7, 0], [-0.7, 0.7, 0], [0, 0.7, 0.7], [0, 0.7, -0.7]])
        pts.push(c.clone().add(new THREE.Vector3(d[0] * r, d[1] * r, d[2] * r)));
      if (k.feet) pts.push(ch.boneWorld("ball_l", new THREE.Vector3()), ch.boneWorld("ball_r", new THREE.Vector3()));
    }
    if (!pts.length) return;
    const dir = this.camera.getWorldDirection(new THREE.Vector3());
    for (let i = 0; i < 40; i++) {
      this.camera.updateMatrixWorld(true);
      const bad = pts.some((p) => {
        const v = p.clone().project(this.camera);
        return v.z > 1 || Math.abs(v.x) > 1 - m || Math.abs(v.y) > 1 - m;
      });
      if (!bad) return;
      this.camera.position.addScaledVector(dir, -0.06);
      if (!this.warnings.includes("camera_pulled_back")) this.warnings.push("camera_pulled_back");
    }
  }

  /**
   * Камера за плечом героя: смотрит в точку действия (не в центр тела), стоит позади героя по
   * линии «действие → герой», сдвинута к плечу, на высоте роста × [0.95; 1.05]. Герой оказывается
   * сбоку кадра, впереди — то, на что он смотрит.
   */
  followShot(k: CameraKey, t: number): { position: number[]; target: number[] } | null {
    const ch = this.characters[k.follow!];
    if (!ch) return null;
    const hero = ch.root.position.clone();
    const yaw = ch.yawAt(t) * D2R;
    const fwd = new THREE.Vector3(Math.sin(yaw), 0, Math.cos(yaw));
    let look: THREE.Vector3;
    const off = k.lookOffset || [0, 0, 0];
    if (typeof k.look === "string") {
      const o = this.objects.find((x) => x.spec.id === k.look);
      look = o ? o.node.getWorldPosition(new THREE.Vector3()) : hero.clone().addScaledVector(fwd, 1.5);
      look.add(new THREE.Vector3(off[0], off[1], off[2]));
    } else if (Array.isArray(k.look)) look = new THREE.Vector3(k.look[0], k.look[1], k.look[2]);
    else look = hero.clone().addScaledVector(fwd, 1.5).setY(ch.height * 0.55);
    // Направление взгляда — от героя к действию (по горизонтали); если действие «под ногами» — вперёд героя.
    const dir = look.clone().sub(hero).setY(0);
    if (dir.lengthSq() < 0.04) dir.copy(fwd);
    dir.normalize();
    const right = new THREE.Vector3(-dir.z, 0, dir.x); // вправо от взгляда
    const side = (k.side ?? FOLLOW_DEFAULTS.side) >= 0 ? 1 : -1;
    const hk = Math.min(FOLLOW_HEIGHT_MAX, Math.max(FOLLOW_HEIGHT_MIN, k.height ?? FOLLOW_DEFAULTS.height));
    const fov = (k.fov ?? this.spec.camera?.fov ?? 45) * D2R;
    const tanH = Math.tan(fov / 2) * this.camera.aspect;
    // Дистанция по умолчанию — чтобы плечи героя (~0.48 м) заняли ~42% ширины кадра: в вертикальном
    // кадре узко, ближе — герой закрывает всё действие.
    const distance = k.distance ?? Math.min(3, Math.max(1.2, 0.48 / (2 * tanH * 0.42)));
    // Герой — сбоку: линия взгляда «камера → действие» проходит мимо его плеча на таком расстоянии,
    // чтобы центр героя пришёлся на долю framing ширины кадра от его края (по умолчанию ~треть).
    const framing = Math.min(0.5, Math.max(0.15, k.framing ?? FOLLOW_DEFAULTS.framing));
    const clearance = distance * tanH * (1 - 2 * framing);
    const pass = hero.clone().setY(0).addScaledVector(right, side * clearance);
    const sight = look.clone().setY(0).sub(pass);
    if (sight.lengthSq() < 0.04) sight.copy(dir);
    sight.normalize();
    const pos = pass.addScaledVector(sight, -distance).setY(ch.height * hk);
    // Не круче maxPitch вниз: в кадре остаётся пространство, а не только спина и пол.
    const horiz = Math.max(0.8, Math.hypot(look.x - pos.x, look.z - pos.z));
    const maxDrop = horiz * Math.tan((k.maxPitch ?? FOLLOW_DEFAULTS.maxPitch) * D2R);
    const target = new THREE.Vector3(look.x, Math.max(look.y, pos.y - maxDrop), look.z);
    return { position: pos.toArray(), target: target.toArray() };
  }

  render(t: number) {
    const t0 = performance.now();
    this.update(t);
    const t1 = performance.now();
    if (this.cube) {
      // Отражения: сцена без персонажей и эффектов (слой 0) из точки кабины; среда на время съёмки снята.
      // Переснимаем, только когда изменился свет (подпись — округлённые силы ламп и свечение объектов — функция t,
      // кадр по-прежнему зависит только от t), PMREM — в один и тот же буфер (без новых текстур на кадр:
      // на SwiftShader пересъёмка каждый кадр через внутренний PMREM ломала контекст).
      const sig = this.lights.map((l) => Math.round(l.light.intensity * 4) / 4).join(",") + "|" + this.objects.map((o) => {
        const m = (o.prop?.object as any)?.children?.[0]?.material;
        return m && m.emissiveIntensity !== undefined ? Math.round(m.emissiveIntensity * 4) / 4 : "";
      }).join(",");
      if (sig !== this.cube.sig) {
        this.cube.sig = sig;
        const shown = Object.values(this.characters).map((c) => c.root).filter((r) => r.visible);
        for (const r of shown) r.visible = false;
        this.scene.environment = null;
        this.cube.cam.update(this.renderer, this.scene);
        this.cube.env = this.cube.pmrem.fromCubemap(this.cube.rt.texture, this.cube.env);
        for (const r of shown) r.visible = true;
      }
      this.scene.environment = this.cube.env!.texture;
    }
    if (this.post) this.post.render(this.camera, t, this.dof, this.focus);
    else this.renderer.render(this.scene, this.camera);
    if (this.overlays) this.overlays.draw(t);
    const t2 = performance.now();
    // Средняя яркость кадра по уменьшенной копии — проверка «чёрных» кадров (ждёт GPU: probe ≈ время отрисовки на видеокарте).
    const g = this.probe;
    g.drawImage(this.renderer.domElement, 0, 0, 27, 48);
    const px = g.getImageData(0, 0, 27, 48).data;
    let sum = 0;
    for (let i = 0; i < px.length; i += 4) sum += 0.2126 * px[i] + 0.7152 * px[i + 1] + 0.0722 * px[i + 2];
    // Время частей кадра (мс) — для --timing-log: update (позы, слой анимации), fx (из них 2D-эффекты), draw (отправка
    // кадра), probe (ожидание GPU и снимок яркости).
    const ms = { update: Math.round(t1 - t0), fx: Math.round(this.msAnim), draw: Math.round(t2 - t1), probe: Math.round(performance.now() - t2) };
    // Журнал кадра слоя анимации (линия действия, видимые 2D-эффекты) — только если слой их ведёт.
    const anim = this.anim.frameLog(t);
    return anim ? { t, luma: sum / (px.length / 4), anim, ms } : { t, luma: sum / (px.length / 4), ms };
  }

  /** Сведения для проверки сцены: где кто, габариты объектов на t. */
  /**
   * Видит ли камера героя: голова в кадре (NDC) и луч камера → центр головы не упирается в чужую вещь раньше героя
   * (частицы, свечения, лучи и поводок не считаются). blocker — имя первой помехи.
   */
  sightline(c: Character) {
    this.camera.updateMatrixWorld(true);
    const head = headCenter(c);
    const ndc = head.clone().project(this.camera);
    const inFrame = Math.abs(ndc.x) <= 1 && Math.abs(ndc.y) <= 1 && ndc.z < 1;
    const from = this.camera.position.clone();
    const dir = head.clone().sub(from);
    const dist = dir.length();
    const ray = new THREE.Raycaster(from, dir.normalize(), this.camera.near, dist);
    ray.camera = this.camera; // спрайты (ярлыки, частицы) без камеры луча падают
    const soft = new Set(["rain", "leash", "glow_disc", "sky", "spark_burst", "flame_jet", "credit_card", "token", "db_icon"]);
    const prim = new Map(this.objects.map((x) => [x.node as THREE.Object3D, x.spec.primitive || ""]));
    const solid = (o: THREE.Object3D) => {
      for (let p: THREE.Object3D | null = o; p; p = p.parent) {
        if (!p.visible) return false;
        if (p === c.root) return false;
        if (soft.has(prim.get(p) || "")) return false;
      }
      const m = o as THREE.Mesh;
      if (!m.isMesh || (m as any).isSprite) return false;
      const mat = m.material as THREE.Material;
      return !(mat && (mat as any).transparent && (mat as any).opacity < 0.6);
    };
    const hits = ray.intersectObjects(this.scene.children, true).filter((h) => solid(h.object));
    const hit = hits.find((h) => h.distance < dist - c.head.r * 1.2);
    let owner = "";
    if (hit) for (let p: THREE.Object3D | null = hit.object; p; p = p.parent) if (String(p.name).startsWith("obj:")) { owner = p.name; break; }
    return { inFrame, occluded: !!hit, blocker: hit ? owner || hit.object.name || "?" : null, dist: r3(dist) };
  }

  /**
   * Проникновения героя в мир (проверка клипа): лучи из центра его габарита на 85% полуразмера в ±x, ±z, вверх и вниз —
   * упёрлись в чужой твёрдый меш (мебель, пол, другой герой) → он «внутри». Плюс: габариты героев пересекаются
   * (сжатые на 15%), звенья поводка (без крайних) — внутри героя.
   */
  penetration(c: Character) {
    return this.penetrationOf(c.root, true);
  }

  /**
   * То же для любого узла (едущая машина, катящаяся крышка): лучи из центра его габарита на 85% полуразмера —
   * упёрлись в чужой твёрдый меш → вещь проходит сквозь мир. ``heroes`` — проверять и пересечение с героями/поводком.
   */
  penetrationOf(root: THREE.Object3D, heroes = false, skip: THREE.Object3D[] = []) {
    const c = { root } as Character;
    const out: string[] = [];
    const box = new THREE.Box3().setFromObject(c.root, true);
    const ctr = box.getCenter(new THREE.Vector3()), half = box.getSize(new THREE.Vector3()).multiplyScalar(0.5);
    const soft = new Set(["rain", "leash", "glow_disc", "sky", "spark_burst", "flame_jet", "credit_card", "token", "db_icon"]);
    const prim = new Map(this.objects.map((x) => [x.node as THREE.Object3D, x.spec.primitive || ""]));
    const solid = (o: THREE.Object3D) => {
      for (let p: THREE.Object3D | null = o; p; p = p.parent) {
        if (!p.visible || p === c.root || skip.includes(p) || soft.has(prim.get(p) || "")) return false;
      }
      const m = o as THREE.Mesh;
      return !!m.isMesh && !(m as any).isSprite && !((m.material as any)?.transparent && (m.material as any).opacity < 0.6);
    };
    const owner = (o: THREE.Object3D) => {
      for (let p: THREE.Object3D | null = o; p; p = p.parent) if (/^(obj:|critter:|kodex2:)/.test(String(p.name))) return p.name;
      return o.name || "?";
    };
    const dirs: [string, THREE.Vector3, number][] = [["+x", new THREE.Vector3(1, 0, 0), half.x], ["-x", new THREE.Vector3(-1, 0, 0), half.x],
      ["+z", new THREE.Vector3(0, 0, 1), half.z], ["-z", new THREE.Vector3(0, 0, -1), half.z], ["up", new THREE.Vector3(0, 1, 0), half.y],
      ["down", new THREE.Vector3(0, -1, 0), half.y]];
    for (const [name, d, len] of dirs) {
      const ray = new THREE.Raycaster(ctr, d, 0, len * 0.85);
      ray.camera = this.camera;
      const hit = ray.intersectObjects(this.scene.children, true).find((h) => solid(h.object));
      if (hit) out.push(`${name}:${owner(hit.object)}`);
    }
    const shrunk = (b: THREE.Box3, k: number) => {
      const cc = b.getCenter(new THREE.Vector3()), hh = b.getSize(new THREE.Vector3()).multiplyScalar(0.5 * k);
      return new THREE.Box3(cc.clone().sub(hh), cc.clone().add(hh));
    };
    if (!heroes) return out;
    const mine = shrunk(box, 0.85);
    for (const [id, o] of Object.entries(this.characters)) {
      if (o.root === root || !o.root.visible) continue;
      if (mine.intersectsBox(shrunk(new THREE.Box3().setFromObject(o.root, true), 0.85))) out.push(`hero:${id}`);
    }
    for (const ob of this.objects) {
      if (ob.spec.primitive !== "leash" || !ob.node.visible) continue;
      const links = (ob.prop?.object.children || []) as THREE.Object3D[];
      const inner = shrunk(box, 0.7);
      for (let i = 3; i < links.length - 3; i++) {
        const w = links[i].getWorldPosition(new THREE.Vector3());
        if (inner.containsPoint(w)) {
          out.push(`chain:${ob.spec.id}`);
          break;
        }
      }
    }
    return out;
  }

  inspect(t: number) {
    this.update(t);
    this.scene.updateMatrixWorld(true); // лучи проверок — по свежим матрицам всех вещей (первый кадр тоже)
    const dirv = this.camera.getWorldDirection(new THREE.Vector3());
    const out: Record<string, any> = { camera: this.camera.position.toArray(), cameraDir: dirv.toArray().map(r3), objects: {}, characters: {}, models: this.modelChoice };
    for (const o of this.objects) {
      o.node.updateMatrixWorld(true);
      const b = new THREE.Box3().setFromObject(o.node);
      out.objects[o.spec.id] = { min: b.min.toArray().map(r3), max: b.max.toArray().map(r3) };
      // Едущие вещи (ключи позиции) — не сквозь мир: свои прицепы (вещи-дети или с тем же «родителем») не считаются.
      if (o.node.visible && o.spec.keys?.some((k: any) => k.position) && (o.spec.model || ["mochi_user", "cylinder", "delivery_box"].includes(o.spec.primitive || ""))) {
        const mates = this.objects.filter((x) => x !== o && x.spec.keys === o.spec.keys).map((x) => x.node as THREE.Object3D);
        (out.objects[o.spec.id] as any).pen = this.penetrationOf(o.node, true, mates);
      }
    }
    for (const [id, c] of Object.entries(this.characters)) {
      const b = new THREE.Box3().setFromObject(c.root, true);
      out.characters[id] = { min: b.min.toArray().map(r3), max: b.max.toArray().map(r3), hand_r: c.boneWorld("hand_r").toArray().map(r3), hand_l: c.boneWorld("hand_l").toArray().map(r3), head: c.boneWorld("Head").toArray().map(r3),
        headCenter: headCenter(c).toArray().map(r3), headR: r3(c.head.r), shown: c.root.visible, sight: c.root.visible ? this.sightline(c) : null,
        pen: c.root.visible ? this.penetration(c) : [] };
    }
    // Проверка мешей «герой сквозь вещь/героя» (contacts.ts): spec.checks.contacts {chars, targets — id вещей или героев}.
    const cc = this.spec.checks?.contacts;
    if (cc) {
      const targetOf = (id: string) => this.objects.find((o) => o.spec.id === id)?.node || this.characters[id]?.root;
      out.contacts = {};
      for (const id of cc.chars?.length ? cc.chars : Object.keys(this.characters)) {
        // Проверяемый — герой или вещь (моти-юзер мем-серий — вещь mochi_user).
        const root = this.characters[id]?.root || this.objects.find((o) => o.spec.id === id)?.node;
        if (!root) continue;
        const tg = cc.targets.filter((x) => x !== id).map((x) => [x, targetOf(x)]).filter((x) => x[1]) as [string, THREE.Object3D][];
        out.contacts[id] = meshContacts(root, tg);
      }
    }
    // Где вещи в кадре (spec.checks.frame {objects}): габариты их мешей → NDC камеры [x0, y0, x1, y1] (−1…1), behind —
    // часть позади камеры. Для проверки «карточка целиком в безопасной зоне кадра».
    const fr = this.spec.checks?.frame;
    if (fr) {
      out.frame = {};
      this.camera.updateMatrixWorld(true);
      const inv = this.camera.matrixWorldInverse;
      const on = (o: THREE.Object3D) => { for (let p: THREE.Object3D | null = o; p; p = p.parent) if (!p.visible) return false; return true; };
      for (const id of fr.objects) {
        const o = this.objects.find((x) => x.spec.id === id);
        if (!o) continue;
        if (!on(o.node)) { out.frame[id] = { shown: false }; continue; }
        o.node.updateMatrixWorld(true);
        const b = [Infinity, Infinity, -Infinity, -Infinity];
        let behind = false;
        const v = new THREE.Vector3();
        o.node.traverse((m: any) => {
          if (!m.isMesh || !on(m) || !m.geometry) return;
          m.geometry.computeBoundingBox();
          const bb = m.geometry.boundingBox as THREE.Box3;
          for (let i = 0; i < 8; i++) {
            v.set(i & 1 ? bb.max.x : bb.min.x, i & 2 ? bb.max.y : bb.min.y, i & 4 ? bb.max.z : bb.min.z).applyMatrix4(m.matrixWorld);
            if (v.clone().applyMatrix4(inv).z > -this.camera.near) { behind = true; continue; }
            v.project(this.camera);
            b[0] = Math.min(b[0], v.x); b[1] = Math.min(b[1], v.y); b[2] = Math.max(b[2], v.x); b[3] = Math.max(b[3], v.y);
          }
        });
        out.frame[id] = { shown: true, behind, ndc: b.map(r3) };
      }
    }
    return out;
  }
}

const r3 = (v: number) => Math.round(v * 1000) / 1000;

/** Центр головы с причёской: по оси кости головы (к макушке) на head.up от кости. */
function headCenter(c: Character): THREE.Vector3 {
  const b = c.bones.Head;
  if (!b) return c.boneWorld("Head");
  const p = b.getWorldPosition(new THREE.Vector3());
  const q = b.getWorldQuaternion(new THREE.Quaternion());
  // Ось «вверх» головы в позе привязки — мировой +y; поворот кости от привязки поворачивает её.
  const bind = (b.userData.bindQuat as THREE.Quaternion | undefined) || q;
  const up = new THREE.Vector3(0, 1, 0).applyQuaternion(q.clone().multiply(bind.clone().invert()));
  return p.addScaledVector(up, c.head.up);
}

function depth(s: ObjectSpec, all: { spec: ObjectSpec }[]): number {
  let d = 0, cur: ObjectSpec | undefined = s;
  while (cur?.parent && d < 10) {
    d++;
    cur = all.find((x) => x.spec.id === cur!.parent)?.spec;
  }
  return d;
}

/** Камера тени направленного света — с шагом в тексель (стабильно даже если свет двигают). */
function snapShadow(d: THREE.DirectionalLight) {
  const cam = d.shadow.camera as THREE.OrthographicCamera;
  const texel = (cam.right - cam.left) / d.shadow.mapSize.x;
  const dir = d.target.position.clone().sub(d.position).normalize();
  const m = new THREE.Matrix4().lookAt(new THREE.Vector3(), dir, new THREE.Vector3(0, 1, 0));
  const inv = m.clone().invert();
  const p = d.target.position.clone().applyMatrix4(inv);
  p.x = Math.round(p.x / texel) * texel;
  p.y = Math.round(p.y / texel) * texel;
  const snapped = p.applyMatrix4(m);
  const delta = snapped.sub(d.target.position);
  d.target.position.add(delta);
  d.position.add(delta);
}

function applyMaterials(root: THREE.Object3D, mats: NonNullable<ObjectSpec["materials"]>) {
  root.traverse((c: any) => {
    if (!c.isMesh) return;
    for (const m of Array.isArray(c.material) ? c.material : [c.material]) {
      const o = mats[m.name] ?? mats["*"];
      if (!o) continue;
      const v = typeof o === "string" ? { color: o } : o;
      if (v.color && m.color) m.color.set(v.color);
      if (v.roughness !== undefined) m.roughness = v.roughness;
      if (v.metalness !== undefined) m.metalness = v.metalness;
      if (v.emissive && m.emissive) {
        m.emissive.set(v.emissive);
        m.emissiveIntensity = v.emissiveIntensity ?? 1;
      }
    }
  });
}

/** Манифест библиотеки вещей (models3d.ts) или null, если его нет (сцена строит вещи из запасных деталей). */
async function loadLibrary(warnings: string[]): Promise<Library | null> {
  try {
    const res = await fetch(LIB_ORIGIN + "manifest.json");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const m = await res.json();
    if (m?.version !== 1 || !m.models || !m.categories) throw new Error("не тот формат");
    return m as Library;
  } catch (e) {
    warnings.push(`библиотека моделей недоступна (${(e as Error).message}) — вещи из процедурных деталей`);
    return null;
  }
}

/** Мягкая «контактная» тень-пятно на полу (для предметов, где тень от ламп слабая). */
function blobShadow(p: Record<string, any>): Prop {
  const m = new THREE.Mesh(new THREE.PlaneGeometry(p.width ?? 0.5, p.depth ?? 0.5),
    new THREE.MeshBasicMaterial({ map: blobTexture(`rgba(0,0,0,${p.opacity ?? 0.45})`), transparent: true, depthWrite: false }));
  m.rotation.x = -Math.PI / 2;
  m.position.y = 0.002;
  m.renderOrder = 1;
  const g = new THREE.Group();
  g.add(m);
  return { object: g };
}

const engine = new Engine();
(window as any).__scene3d = {
  async load(spec: SceneSpec) {
    return engine.init(expandPresets(spec));
  },
  /** Справка по пресетам (каталог) и развёртка блока presets без рендера. */
  presets: () => presetCatalog(),
  expand: (spec: SceneSpec) => expandPresets(spec),
  render(t: number) {
    return engine.render(t);
  },
  inspect(t: number) {
    return engine.inspect(t);
  },
  warnings() {
    return engine.warnings;
  },
};

// Пример код-слоя assets/code_layers/type_machine → модуль для галереи шаблонов (frontend/src/motion/templates/typeMachine.ts).
// Страница правится в assets, потом `node node/gen-type-machine.mjs`; равенство проверяет node/motion-kinetic.test.mjs.
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const src = (ext) => readFileSync(join(ROOT, "assets", "code_layers", `type_machine.${ext}`), "utf8").replace(/\r\n/g, "\n");
const manifest = JSON.parse(src("json")).manifest;
writeFileSync(
  join(ROOT, "frontend", "src", "motion", "templates", "typeMachine.ts"),
  `// Собрано из assets/code_layers/type_machine.* командой node node/gen-type-machine.mjs — руками не править.
import type { CodeManifestProp } from "../types";

export const TYPE_MACHINE_MANIFEST: CodeManifestProp[] = ${JSON.stringify(manifest, null, 2)};

export const TYPE_MACHINE_HTML = ${JSON.stringify(src("html"))};
`,
);

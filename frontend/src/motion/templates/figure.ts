// Шаблоны объяснялок: формула, схема, график слоем figure (layers/figure.ts) — пишутся по шагам.
import { dur, durationParam, layer, type MotionTemplate, parseData, SOFT, str } from "./kit";

export const formulaCard: MotionTemplate = {
  id: "figure-formula",
  name: "Формула",
  category: "Инфографика",
  description: "Формула пишется по знакам: дробь и корень прорисовываются, ключевое — маркером",
  duration: 5,
  params: [
    { name: "title", label: "Подпись", type: "text", default: "Сложный процент" },
    { name: "tex", label: "Формула (TeX)", type: "text", default: "S = P\\left(1 + \\frac{r}{n}\\right)^{nt}" },
    durationParam(5),
  ],
  build(p, at) {
    const end = at + dur(p, 5);
    return {
      layers: [
        layer(
          "figure",
          { start: at, end, y: 0.4, name: "Формула", in: { type: "fade", duration: 0.25 }, out: { type: "fade", duration: 0.3 }, shadow: SOFT },
          { kind: "formula", title: str(p, "title", "Сложный процент") || undefined, tex: str(p, "tex", "S = P\\left(1 + \\frac{r}{n}\\right)^{nt}"), size: 110 },
        ),
      ],
    };
  },
};

export const diagramCard: MotionTemplate = {
  id: "figure-diagram",
  name: "Схема со стрелками",
  category: "Инфографика",
  description: "Блоки появляются по шагам, стрелки дорисовываются к следующим — сверху вниз или слева направо",
  duration: 6,
  params: [
    { name: "title", label: "Подпись", type: "text", default: "Как это работает" },
    { name: "steps", label: "Шаги через запятую", type: "text", default: "Идея, Сценарий, Озвучка, Монтаж" },
    { name: "direction", label: "Направление (tb — сверху вниз, lr — слева направо)", type: "select", default: "tb", options: ["tb", "lr"] },
    durationParam(6),
  ],
  build(p, at) {
    const end = at + dur(p, 6);
    const labels = str(p, "steps", "Идея, Сценарий, Озвучка, Монтаж")
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean)
      .slice(0, 12);
    const nodes = labels.map((label, i) => ({ id: `n${i + 1}`, label }));
    const edges = nodes.slice(1).map((n, i) => ({ from: nodes[i].id, to: n.id }));
    const tb = str(p, "direction", "tb") !== "lr";
    return {
      layers: [
        layer(
          "figure",
          { start: at, end, y: 0.42, name: "Схема", in: { type: "fade", duration: 0.25 }, out: { type: "fade", duration: 0.3 }, shadow: SOFT },
          { kind: "diagram", title: str(p, "title", "Как это работает") || undefined, nodes, edges, direction: tb ? "tb" : "lr", w: tb ? 860 : 1000, h: tb ? 1000 : 560 },
        ),
      ],
    };
  },
};

export const figureChart: MotionTemplate = {
  id: "figure-chart",
  name: "График объяснялки",
  category: "Инфографика",
  description: "Столбцы или линия растут по шагам — значения из параметров",
  duration: 5,
  params: [
    { name: "title", label: "Подпись", type: "text", default: "Сколько смотрят до конца" },
    { name: "chart", label: "Вид (bar — столбцы, line — линия, pie — пирог)", type: "select", default: "bar", options: ["bar", "line", "pie"] },
    { name: "labels", label: "Подписи через запятую", type: "text", default: "3 с, 10 с, 30 с, 60 с" },
    { name: "values", label: "Значения через запятую", type: "text", default: "92, 64, 38, 21" },
    durationParam(5),
  ],
  build(p, at) {
    const end = at + dur(p, 5);
    const chart = (["bar", "line", "pie"].includes(str(p, "chart", "bar")) ? str(p, "chart", "bar") : "bar") as "bar" | "line" | "pie";
    return {
      layers: [
        layer(
          "figure",
          { start: at, end, y: 0.42, name: "График", in: { type: "fade", duration: 0.25 }, out: { type: "fade", duration: 0.3 }, shadow: SOFT },
          {
            kind: "chart",
            chart,
            title: str(p, "title", "Сколько смотрят до конца") || undefined,
            data: parseData(str(p, "labels", "3 с, 10 с, 30 с, 60 с"), str(p, "values", "92, 64, 38, 21")),
            w: 900,
            h: chart === "pie" ? 1100 : 720,
          },
        ),
      ],
    };
  },
};

// Line illustrations drawn in code, so they follow the theme and each
// subject's colour. Every drawing is decoration: hidden from screen readers.

const ART_KINDS = [
  ["memory", /c\+\+|pointer|memory|\bc\b|assembly/],
  ["database", /database|dbms|sql|normali[sz]ation|\bdata\s?base/],
  ["network", /network|internet|protocol|tcp|web|cloud|distributed/],
  ["system", /operating|\bos\b|kernel|linux|scheduling|process|system/],
  ["tree", /structure|algorithm|tree|graph|stack|queue|discrete/],
  ["code", /python|java|script|program|code|software|oop|compiler/],
];

function artKind(subject) {
  const name = String(subject.name || "").toLowerCase();
  const text = name + " " + String(subject.description || "").toLowerCase();
  // The name decides first; the description only breaks ties.
  const match = ART_KINDS.find(([, pattern]) => pattern.test(name)) ||
    ART_KINDS.find(([, pattern]) => pattern.test(text));
  return match ? match[0] : "orbit";
}

function artCode() {
  const rows = [
    [106, 54, 44, 64], [118, 68, 28, 74], [118, 82, 58, 36], [118, 96, 36, 52],
  ];
  return [
    '<rect class="a-f a-s" x="92" y="16" width="150" height="110" rx="10"/>',
    '<circle class="a-d" cx="106" cy="29" r="2.5"/><circle class="a-m" cx="115" cy="29" r="2.5"/><circle class="a-m" cx="124" cy="29" r="2.5"/>',
    '<path class="a-l" d="M92 41h150"/>',
    rows.map(([x, y, first, second], index) =>
      '<rect class="a-d a-pulse" style="--d:' + index * 0.35 + 's" x="' + x +
      '" y="' + y + '" width="' + first + '" height="5" rx="2.5"/>' +
      '<rect class="a-m" x="' + (x + first + 6) + '" y="' + y + '" width="' +
      second + '" height="5" rx="2.5"/>').join(""),
    '<path class="a-s a-nudge-l" d="M60 46 42 64l18 18"/>',
    '<path class="a-s a-nudge-r" d="m274 46 18 18-18 18"/>',
    '<circle class="a-m" cx="22" cy="28" r="3"/><circle class="a-m" cx="304" cy="98" r="3"/>',
  ].join("");
}

function artMemory() {
  const cells = [0, 1, 2, 3, 4].map((index) =>
    '<rect class="' + (index === 2 ? "a-h a-s a-pulse" : "a-f a-s") +
    '" x="' + (66 + index * 38) + '" y="64" width="34" height="30" rx="6"/>' +
    '<text class="a-t" x="' + (83 + index * 38) + '" y="107">0x' +
    (0x1c + index * 4).toString(16).toUpperCase() + "</text>").join("");
  return [
    cells,
    '<rect class="a-f a-s" x="58" y="14" width="52" height="26" rx="7"/>',
    '<text class="a-t a-t-strong" x="84" y="31">*ptr</text>',
    '<path class="a-s a-flow" d="M110 27c40 0 49 8 49 31"/>',
    '<path class="a-s" d="m153 52 6 7 6-7"/>',
    '<rect class="a-f a-s" x="188" y="14" width="46" height="26" rx="7"/>',
    '<text class="a-t" x="211" y="31">&amp;x</text>',
    '<path class="a-l a-flow" d="M211 40v24"/>',
  ].join("");
}

function artTree() {
  const nodes = [
    [160, 22], [108, 56], [212, 56], [82, 92], [134, 92], [186, 92], [238, 92],
  ];
  const edges = [[0, 1], [0, 2], [1, 3], [1, 4], [2, 5], [2, 6]];
  const path = [0, 2, 5];
  return [
    edges.map(([from, to]) => {
      const lit = path.includes(from) && path.includes(to);
      return '<path class="' + (lit ? "a-s a-flow" : "a-l") + '" d="M' +
        nodes[from].join(" ") + "L" + nodes[to].join(" ") + '"/>';
    }).join(""),
    nodes.map(([x, y], index) => {
      const step = path.indexOf(index);
      return '<circle class="' +
        (step >= 0 ? "a-h a-s a-pulse" : "a-f a-s") + '" style="--d:' +
        Math.max(step, 0) * 0.45 + 's" cx="' + x + '" cy="' + y + '" r="9"/>';
    }).join(""),
    '<circle class="a-m" cx="28" cy="30" r="3"/><circle class="a-m" cx="296" cy="26" r="3"/>',
  ].join("");
}

function artDatabase() {
  const table = (x) => [
    '<rect class="a-f a-s" x="' + x + '" y="36" width="62" height="46" rx="7"/>',
    '<path class="a-l" d="M' + x + " 51h62M" + x + " 66h62M" + (x + 22) + ' 36v46"/>',
    '<rect class="a-d a-pulse" x="' + (x + 28) + '" y="56" width="26" height="5" rx="2.5"/>',
  ].join("");
  return [
    table(20), table(238),
    '<path class="a-l a-flow" d="M82 59h32M206 59h32"/>',
    '<path class="a-f a-s" d="M114 30v52c0 6 20.6 11 46 11s46-5 46-11V30"/>',
    '<ellipse class="a-h a-s" cx="160" cy="30" rx="46" ry="11"/>',
    '<path class="a-s" d="M114 56c0 6 20.6 11 46 11s46-5 46-11"/>',
    '<circle class="a-d a-pulse" cx="192" cy="48" r="2.5"/>',
    '<circle class="a-d a-pulse" style="--d:.5s" cx="192" cy="74" r="2.5"/>',
  ].join("");
}

function artNetwork() {
  const nodes = [
    [160, 56, 13], [70, 28, 8], [50, 90, 7], [116, 96, 6],
    [232, 24, 7], [268, 80, 9], [206, 100, 6], [300, 34, 5], [18, 52, 5],
  ];
  const edges = [
    [0, 1], [0, 3], [0, 4], [0, 5], [0, 6], [1, 2], [1, 8], [4, 7], [5, 7], [2, 3], [5, 6],
  ];
  return [
    edges.map(([from, to], index) =>
      '<path class="' + (from === 0 ? "a-s a-flow" : "a-l") + '" style="--d:' +
      index * 0.2 + 's" d="M' + nodes[from][0] + " " + nodes[from][1] + "L" +
      nodes[to][0] + " " + nodes[to][1] + '"/>').join(""),
    nodes.map(([x, y, radius], index) =>
      '<circle class="' + (index === 0 ? "a-h a-s" : "a-f a-s") +
      ' a-pulse" style="--d:' + index * 0.3 + 's" cx="' + x + '" cy="' + y +
      '" r="' + radius + '"/>').join(""),
    '<circle class="a-d" cx="160" cy="56" r="4"/>',
  ].join("");
}

function artSystem() {
  const pins = [0, 1, 2].map((index) => {
    const offset = 50 + index * 12;
    return "M" + (212 + offset - 38) + " 26v8M" + (212 + offset - 38) +
      " 86v8M206 " + offset + "h8M266 " + offset + "h8";
  }).join("");
  return [
    '<rect class="a-f a-s" x="36" y="18" width="150" height="108" rx="10"/>',
    '<circle class="a-d" cx="50" cy="31" r="2.5"/><circle class="a-m" cx="59" cy="31" r="2.5"/><circle class="a-m" cx="68" cy="31" r="2.5"/>',
    '<path class="a-l" d="M36 43h150"/>',
    '<path class="a-s" d="m52 56 8 7-8 7"/>',
    '<rect class="a-m" x="68" y="60" width="54" height="5" rx="2.5"/>',
    '<rect class="a-m" x="52" y="80" width="82" height="5" rx="2.5"/>',
    '<path class="a-s" d="m52 94 8 7-8 7"/>',
    '<rect class="a-d a-blink" x="68" y="97" width="9" height="9" rx="2"/>',
    '<path class="a-s" d="' + pins + '"/>',
    '<rect class="a-f a-s" x="214" y="34" width="52" height="52" rx="9"/>',
    '<rect class="a-h a-s a-pulse" x="228" y="48" width="24" height="24" rx="5"/>',
    '<path class="a-l a-flow" d="M186 72h20"/>',
  ].join("");
}

function artOrbit(hue) {
  const rings = [22, 40, 58];
  return [
    rings.map((radius) =>
      '<circle class="a-l" cx="160" cy="60" r="' + radius + '"/>').join(""),
    '<circle class="a-h a-s a-pulse" cx="160" cy="60" r="9"/>',
    rings.map((radius, index) => {
      const angle = ((hue + index * 115) % 360) * Math.PI / 180;
      const x = (160 + Math.cos(angle) * radius).toFixed(1);
      const y = (60 + Math.sin(angle) * radius).toFixed(1);
      return '<circle class="a-d a-pulse" style="--d:' + index * 0.4 +
        's" cx="' + x + '" cy="' + y + '" r="' + (5 - index) + '"/>';
    }).join(""),
    '<path class="a-l" d="M24 30h34M24 42h20M262 78h34M276 90h20"/>',
  ].join("");
}

// Returns the cover drawing for a subject as an SVG string.
function subjectArt(subject, hue) {
  const kind = artKind(subject);
  const body = {
    code: artCode,
    memory: artMemory,
    tree: artTree,
    database: artDatabase,
    network: artNetwork,
    system: artSystem,
    orbit: () => artOrbit(hue),
  }[kind]();
  return '<svg class="art art-' + kind +
    '" viewBox="0 0 320 112" preserveAspectRatio="xMidYMid slice" aria-hidden="true" focusable="false">' +
    body + "</svg>";
}

// Small drawings for the "how it works" steps and the sign-in panel.
const STEP_ART = {
  pick: '<svg class="art" viewBox="0 0 120 80" aria-hidden="true" focusable="false">' +
    '<rect class="a-f a-s" x="10" y="12" width="44" height="26" rx="6"/><rect class="a-h a-s a-pulse" x="62" y="12" width="48" height="26" rx="6"/>' +
    '<rect class="a-f a-s" x="10" y="44" width="52" height="26" rx="6"/><rect class="a-f a-s" x="70" y="44" width="40" height="26" rx="6"/>' +
    '<path class="a-d" d="m92 28 4 18 4-6 7-1z"/></svg>',
  open: '<svg class="art" viewBox="0 0 120 80" aria-hidden="true" focusable="false">' +
    '<path class="a-f a-s" d="M18 22a4 4 0 0 1 4-4h20l8 8h48a4 4 0 0 1 4 4v34a4 4 0 0 1-4 4H22a4 4 0 0 1-4-4z"/>' +
    '<rect class="a-h a-s a-pulse" x="32" y="36" width="56" height="8" rx="4"/><rect class="a-m" x="32" y="50" width="40" height="6" rx="3"/></svg>',
  read: '<svg class="art" viewBox="0 0 120 80" aria-hidden="true" focusable="false">' +
    '<path class="a-f a-s" d="M34 8h36l18 18v42a4 4 0 0 1-4 4H34a4 4 0 0 1-4-4V12a4 4 0 0 1 4-4z"/><path class="a-s" d="M70 8v18h18"/>' +
    '<rect class="a-m" x="40" y="36" width="36" height="5" rx="2.5"/><rect class="a-m" x="40" y="47" width="28" height="5" rx="2.5"/>' +
    '<circle class="a-h a-s" cx="88" cy="58" r="13"/><path class="a-s a-drop" d="M88 51v12m-5-5 5 5 5-5"/></svg>',
};

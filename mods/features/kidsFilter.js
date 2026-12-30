// KidsTubeFilter: filtro parental sobre as respostas do YouTube TV (InnerTube).
//
// Deve ser importado DEPOIS de adblock.js: o JSON.parse daqui envolve o do TizenTube,
// então vê as respostas já tratadas por ele.
//
// PoC: regras fixas de teste. Próximas etapas: regras por perfil vindas do servidor local,
// legendas manuais (não-ASR) e tela de perfis com PIN.

const TEST_RULES = [
  { pattern: 'peppa', regex: false }, // palavra de teste da PoC
];

const VIDEO_KEYS = ['tileRenderer', 'lockupViewModel', 'videoRenderer', 'compactVideoRenderer', 'gridVideoRenderer'];
const TEXT_KEYS = new Set(['simpleText', 'text', 'content', 'label', 'title']);

export function normalize(text) {
  return String(text).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
}

function escapeRegex(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

export function compileRules(rules) {
  return rules.map(({ pattern, regex }) => {
    if (regex) return { pattern, re: new RegExp(normalize(pattern)) };
    const words = normalize(pattern).split(/\s+/).filter(Boolean).map(escapeRegex);
    return { pattern, re: new RegExp('\\b' + words.join('\\s+') + '\\b') };
  });
}

export function findMatch(compiled, text) {
  if (!text) return null;
  const norm = normalize(text);
  for (const rule of compiled) {
    if (rule.re.test(norm)) return rule.pattern;
  }
  return null;
}

// Junta todo o texto visível de um card (título, canal, rótulo de acessibilidade).
export function collectText(node, out = [], depth = 0) {
  if (!node || depth > 12) return out;
  if (Array.isArray(node)) {
    for (const child of node) collectText(child, out, depth + 1);
  } else if (typeof node === 'object') {
    for (const [key, value] of Object.entries(node)) {
      if (typeof value === 'string') {
        if (TEXT_KEYS.has(key)) out.push(value);
      } else if (typeof value === 'object') {
        collectText(value, out, depth + 1);
      }
    }
  }
  return out;
}

function isVideoItem(item) {
  return item && typeof item === 'object' && VIDEO_KEYS.some((k) => item[k]);
}

// Percorre a resposta inteira e remove de qualquer lista os cards que casam com as regras.
export function filterTree(node, compiled, stats = { removed: [] }, depth = 0) {
  if (!node || typeof node !== 'object' || depth > 40) return stats;
  if (Array.isArray(node)) {
    for (let i = node.length - 1; i >= 0; i--) {
      const item = node[i];
      if (isVideoItem(item)) {
        const hit = findMatch(compiled, collectText(item).join(' \n '));
        if (hit) {
          node.splice(i, 1);
          stats.removed.push(hit);
          continue;
        }
      }
      filterTree(item, compiled, stats, depth + 1);
    }
  } else {
    for (const value of Object.values(node)) filterTree(value, compiled, stats, depth + 1);
  }
  return stats;
}

// Resposta do player: bloqueia a reprodução se título ou descrição casarem.
export function blockPlayer(r, compiled) {
  const details = r?.videoDetails;
  if (!details || !r.playabilityStatus) return null;
  const hit =
    findMatch(compiled, details.title) ||
    findMatch(compiled, details.shortDescription) ||
    findMatch(compiled, (details.keywords || []).join(' '));
  if (!hit) return null;
  r.playabilityStatus = {
    status: 'ERROR',
    reason: 'Conteúdo bloqueado',
    errorScreen: {
      playerErrorMessageRenderer: {
        reason: { simpleText: 'Conteúdo bloqueado' },
        subreason: { simpleText: 'Este vídeo não está liberado para este perfil.' },
      },
    },
  };
  r.streamingData = undefined;
  return hit;
}

export function processResponse(r, compiled) {
  if (!r || typeof r !== 'object') return;
  const blocked = blockPlayer(r, compiled);
  if (blocked) console.info('[KidsTubeFilter] reprodução bloqueada:', blocked);
  const stats = filterTree(r, compiled);
  if (stats.removed.length) console.info('[KidsTubeFilter] cards removidos:', stats.removed.length);
}

if (typeof window !== 'undefined' && !window.__kidsTubeFilter) {
  window.__kidsTubeFilter = true;
  const compiled = compileRules(TEST_RULES);
  const parse = JSON.parse;
  JSON.parse = function () {
    const r = parse.apply(this, arguments);
    try {
      processResponse(r, compiled);
    } catch (e) {
      console.error('[KidsTubeFilter] erro no filtro', e);
    }
    return r;
  };
}

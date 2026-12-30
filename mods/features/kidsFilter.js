// KidsTubeFilter: filtro parental sobre as respostas do YouTube TV (InnerTube).
//
// Funções puras (testadas em tests/kidsFilter.test.mjs) + o gancho no JSON.parse.
// Importar DEPOIS de adblock.js: este JSON.parse envolve o do TizenTube.

const VIDEO_KEYS = ['tileRenderer', 'lockupViewModel', 'videoRenderer', 'compactVideoRenderer', 'gridVideoRenderer'];
const TEXT_KEYS = new Set(['simpleText', 'text', 'content', 'label', 'title']);

export function normalize(text) {
  return String(text).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
}

function escapeRegex(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function phraseRegex(text) {
  const words = normalize(text).split(/\s+/).filter(Boolean).map(escapeRegex);
  return new RegExp('(^|[^a-z0-9])' + words.join('\\s+') + '($|[^a-z0-9])');
}

export function compileRules(rules) {
  const out = [];
  for (const { pattern, regex } of rules || []) {
    try {
      out.push({ pattern, re: regex ? new RegExp(normalize(pattern)) : phraseRegex(pattern) });
    } catch (e) {
      console.warn('[KidsTubeFilter] regra inválida ignorada:', pattern);
    }
  }
  return out;
}

// Política efetiva de um perfil (ou null = sem filtro, perfil Adulto).
export function buildPolicy(config, profile) {
  if (profile && profile.kind === 'adult') return null;
  const kids = (config?.profiles || []).filter((p) => p.kind === 'child');
  // Sem perfil escolhido ainda: o mais restrito (união das regras de todas as crianças).
  const chosen = profile ? [profile] : kids;
  const rules = [];
  const channels = [];
  const blockedVideos = new Set();
  let allowed = null;
  for (const p of chosen) {
    rules.push(...(p.rules || []));
    channels.push(...(p.channels || []));
    (p.blockedVideos || []).forEach((v) => blockedVideos.add(v));
    const set = new Set(p.allowedVideos || []);
    allowed = allowed ? new Set([...allowed].filter((v) => set.has(v))) : set;
  }
  const redirect = config?.redirectVideoId || null;
  const allowedVideos = allowed || new Set();
  if (redirect) allowedVideos.add(redirect); // o vídeo de substituição nunca é bloqueado (evita loop)
  if (redirect) blockedVideos.delete(redirect);
  return {
    blockedVideos,
    rules: compileRules(rules),
    channels: channels.map((c) => ({ pattern: c, re: phraseRegex(c), raw: c })),
    allowedVideos,
    redirectVideoId: redirect,
  };
}

export function findMatch(compiled, text) {
  if (!text) return null;
  const norm = normalize(text);
  for (const rule of compiled) {
    if (rule.re.test(norm)) return rule.pattern;
  }
  return null;
}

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

export function videoIdOf(item) {
  return (
    item?.tileRenderer?.contentId ||
    item?.tileRenderer?.onSelectCommand?.watchEndpoint?.videoId ||
    item?.lockupViewModel?.contentId ||
    item?.videoRenderer?.videoId ||
    item?.compactVideoRenderer?.videoId ||
    item?.gridVideoRenderer?.videoId ||
    null
  );
}

function isVideoItem(item) {
  return item && typeof item === 'object' && VIDEO_KEYS.some((k) => item[k]);
}

// Motivo do bloqueio de um texto (palavra ou canal), ou null.
export function verdict(policy, text, channelText) {
  const word = findMatch(policy.rules, text);
  if (word) return { reason: 'palavra', evidence: word };
  const chan = findMatch(policy.channels, channelText ?? text);
  if (chan) return { reason: 'canal', evidence: chan };
  return null;
}

export function filterTree(node, policy, stats = { removed: [] }, depth = 0) {
  if (!node || typeof node !== 'object' || depth > 40) return stats;
  if (Array.isArray(node)) {
    for (let i = node.length - 1; i >= 0; i--) {
      const item = node[i];
      if (isVideoItem(item)) {
        const vid = videoIdOf(item);
        if (vid && policy.blockedVideos?.has(vid)) {
          node.splice(i, 1);
          stats.removed.push({ videoId: vid, reason: 'vídeo bloqueado', evidence: vid });
          continue;
        }
        if (!(vid && policy.allowedVideos.has(vid))) {
          const v = verdict(policy, collectText(item).join(' \n '));
          if (v) {
            node.splice(i, 1);
            stats.removed.push({ videoId: vid, ...v });
            continue;
          }
        }
      }
      filterTree(item, policy, stats, depth + 1);
    }
  } else {
    for (const value of Object.values(node)) filterTree(value, policy, stats, depth + 1);
  }
  return stats;
}

// Resposta do player: devolve o motivo e impede a reprodução se casar.
export function blockPlayer(r, policy) {
  const details = r?.videoDetails;
  if (!details || !r.playabilityStatus) return null;
  const byId = policy.blockedVideos?.has(details.videoId) ? { reason: 'vídeo bloqueado', evidence: details.videoId } : null;
  if (!byId && policy.allowedVideos.has(details.videoId)) return null;
  const text = [details.title, details.shortDescription, (details.keywords || []).join(' ')].join(' \n ');
  const v = byId || verdict(policy, text, `${details.author || ''} ${details.channelId || ''}`) ||
    (findMatch(policy.channels, details.author) ? { reason: 'canal', evidence: details.author } : null);
  if (!v) return null;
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
  return { videoId: details.videoId, title: details.title, channel: details.author, ...v };
}

// Tempo de tela esgotado / fora do horário: só o vídeo de bloqueio pode tocar.
export function blockForTime(r, keepId, reason) {
  const details = r?.videoDetails;
  if (!details || !r.playabilityStatus || details.videoId === keepId) return false;
  r.playabilityStatus = {
    status: 'ERROR',
    reason: reason || 'Tempo esgotado',
    errorScreen: {
      playerErrorMessageRenderer: {
        reason: { simpleText: reason || 'Tempo esgotado' },
        subreason: { simpleText: 'Por hoje é só!' },
      },
    },
  };
  r.streamingData = undefined;
  return true;
}

// Legendas escritas por pessoas (ignora as automáticas, kind "asr").
export function manualCaptionTracks(r) {
  const tracks = r?.captions?.playerCaptionsTracklistRenderer?.captionTracks || [];
  return tracks.filter((t) => t.kind !== 'asr' && t.baseUrl);
}

const VTT_TIMING = /^\d{2}:\d{2}(:\d{2})?\.\d{3}\s+-->/;
export function vttToText(vtt) {
  const out = [];
  for (const raw of String(vtt).split('\n')) {
    const line = raw.trim();
    if (!line || line === 'WEBVTT' || /^(Kind|Language|NOTE)/.test(line) || VTT_TIMING.test(line) || /^\d+$/.test(line)) continue;
    const clean = line.replace(/<[^>]+>/g, '').trim();
    if (clean && out[out.length - 1] !== clean) out.push(clean);
  }
  return out.join(' ');
}

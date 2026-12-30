// KidsTubeFilter: aplica a política do perfil ativo às respostas do YouTube TV.
// Importar DEPOIS de adblock.js (envolve o JSON.parse do TizenTube).

import resolveCommand from '../resolveCommand.js';
import { blockForTime, blockPlayer, filterTree, findMatch, manualCaptionTracks, vttToText } from './kidsFilter.js';
import { getState, sendEvent, sendWatch } from './kidsState.js';

let lastRedirect = 0;

export function playRedirect() {
  const { policy } = getState();
  const id = policy?.redirectVideoId;
  if (!id || Date.now() - lastRedirect < 3000) return;
  lastRedirect = Date.now();
  setTimeout(() => {
    try {
      resolveCommand({ watchEndpoint: { videoId: id } });
    } catch (e) {
      console.error('[KidsTubeFilter] falha ao abrir o vídeo de substituição', e);
    }
  }, 300);
}

function report(hit, place) {
  sendEvent({
    video_id: hit.videoId || null,
    title: hit.title || null,
    channel: hit.channel || null,
    reason: hit.reason,
    evidence: hit.evidence,
    place,
  });
}

const checkedCaptions = new Set();

async function checkCaptions(r, policy) {
  const vid = r?.videoDetails?.videoId;
  if (!vid || checkedCaptions.has(vid) || policy.allowedVideos.has(vid)) return;
  checkedCaptions.add(vid);
  const tracks = manualCaptionTracks(r);
  if (!tracks.length) return;
  // português primeiro; no máximo 2 trilhas
  tracks.sort((a, b) => (b.languageCode || '').startsWith('pt') - (a.languageCode || '').startsWith('pt'));
  for (const track of tracks.slice(0, 2)) {
    try {
      const res = await fetch(track.baseUrl + '&fmt=vtt');
      if (!res.ok) continue;
      const hit = findMatch(policy.rules, vttToText(await res.text()));
      if (!hit) continue;
      if (getState().policy !== policy) return; // o perfil mudou no meio
      document.querySelector('video')?.pause();
      report({ videoId: vid, title: r.videoDetails.title, channel: r.videoDetails.author, reason: 'legenda', evidence: hit }, 'player');
      playRedirect();
      return;
    } catch (e) {
      console.warn('[KidsTubeFilter] legenda não verificada', e);
    }
  }
}

function processResponse(r) {
  if (!r || typeof r !== 'object') return;
  const { policy } = getState();
  if (!policy) return; // perfil Adulto: sem filtro
  if (policy.timeUp) {
    // tempo esgotado: qualquer vídeo vira o vídeo de bloqueio (sem aviso no Telegram)
    if (blockForTime(r, policy.redirectVideoId, policy.timeUp)) playRedirect();
    return;
  }
  const blocked = blockPlayer(r, policy);
  if (blocked) {
    console.info('[KidsTubeFilter] reprodução bloqueada:', blocked.reason, blocked.evidence);
    report(blocked, 'player');
    playRedirect();
    return;
  }
  if (r.videoDetails && r.playabilityStatus?.status === 'OK') {
    if (r.videoDetails.videoId !== policy.redirectVideoId) sendWatch(r.videoDetails);
    checkCaptions(r, policy);
  }
  const stats = filterTree(r, policy);
  if (stats.removed.length) console.info('[KidsTubeFilter] cards removidos:', stats.removed.length);
}

if (typeof window !== 'undefined' && !window.__kidsTubeFilter) {
  window.__kidsTubeFilter = true;
  const parse = JSON.parse;
  JSON.parse = function () {
    const r = parse.apply(this, arguments);
    try {
      processResponse(r);
    } catch (e) {
      console.error('[KidsTubeFilter] erro no filtro', e);
    }
    return r;
  };
}

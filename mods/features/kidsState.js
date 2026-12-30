// KidsTubeFilter: regras (do servidor, via serviço local da TV), perfil ativo e eventos.

import { buildPolicy } from './kidsFilter.js';

const SERVICE = 'http://localhost:8085/kids';
const CACHE_KEY = 'kidstube-config';
const listeners = [];

const state = {
  config: null,
  profile: null, // perfil escolhido na tela de perfis
  screen: null, // tempo de tela do perfil (o servidor decide: { allowed, reason, remainingMinutes, ... })
  policy: null,
};

function load() {
  try {
    state.config = JSON.parse(window.localStorage[CACHE_KEY] || 'null');
  } catch (e) {
    state.config = null;
  }
  recompute();
}

function recompute() {
  state.policy = state.config ? buildPolicy(state.config, state.profile) : buildPolicy({ profiles: [] }, state.profile);
  if (state.policy && state.profile?.kind === 'child' && state.screen && state.screen.allowed === false) {
    state.policy.timeUp = state.screen.reason || 'Tempo esgotado';
  }
  listeners.forEach((fn) => { try { fn(state); } catch (e) { console.error(e); } });
}

export function getState() {
  return state;
}

export function onStateChange(fn) {
  listeners.push(fn);
}

export function setProfile(profile) {
  state.profile = profile;
  state.screen = profile?.screen || null;
  recompute();
}

export async function refreshConfig() {
  try {
    const res = await fetch(`${SERVICE}/config`, { cache: 'no-store' });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const cfg = await res.json();
    if (!cfg || !Array.isArray(cfg.profiles)) throw new Error('config inválida');
    const changed = !state.config || cfg.version !== state.config.version;
    state.config = cfg;
    window.localStorage[CACHE_KEY] = JSON.stringify(cfg);
    if (state.profile) {
      // reaplica o perfil com as regras novas
      state.profile = cfg.profiles.find((p) => p.id === state.profile.id) || null;
      const before = state.screen?.allowed;
      if (state.profile?.screen) state.screen = state.profile.screen;
      if (state.screen?.allowed !== before) recompute();
    }
    if (changed) recompute();
    return true;
  } catch (e) {
    console.warn('[KidsTubeFilter] sem conexão com o servidor de regras; usando cópia local', e);
    return false;
  }
}

export function sendEvent(event) {
  const body = JSON.stringify({ profile: state.profile?.name || '(sem perfil)', ...event });
  fetch(`${SERVICE}/event`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body })
    .catch((e) => console.warn('[KidsTubeFilter] evento não enviado', e));
}

// Avisa o servidor de `seconds` de uso do perfil de criança e atualiza a situação do tempo de tela.
export async function sendUsage(seconds) {
  const profile = state.profile;
  if (!profile || profile.kind !== 'child') return null;
  try {
    const res = await fetch(`${SERVICE}/usage`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ profileId: profile.id, seconds }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const screen = await res.json();
    if (state.profile !== profile) return null; // trocou de perfil no meio
    const before = state.screen?.allowed;
    state.screen = screen;
    if (screen.allowed !== before) recompute();
    return screen;
  } catch (e) {
    console.warn('[KidsTubeFilter] tempo de tela não registrado', e);
    return null;
  }
}

// Histórico: registra no servidor o vídeo aberto num perfil de criança.
export function sendWatch(details) {
  const profile = state.profile;
  if (!profile || profile.kind !== 'child' || !details?.videoId) return;
  fetch(`${SERVICE}/watch`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ profileId: profile.id, videoId: details.videoId, title: details.title || null,
      channel: details.author || null, channelId: details.channelId || null }),
  }).catch((e) => console.warn('[KidsTubeFilter] histórico não registrado', e));
}

load();
refreshConfig();
setInterval(refreshConfig, 5 * 60 * 1000);

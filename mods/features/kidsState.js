// KidsTubeFilter: regras (do servidor, via serviço local da TV), perfil ativo e eventos.

import { buildPolicy } from './kidsFilter.js';

const SERVICE = 'http://localhost:8085/kids';
const CACHE_KEY = 'kidstube-config';
const listeners = [];

const state = {
  config: null,
  profile: null, // perfil escolhido na tela de perfis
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

load();
refreshConfig();
setInterval(refreshConfig, 5 * 60 * 1000);

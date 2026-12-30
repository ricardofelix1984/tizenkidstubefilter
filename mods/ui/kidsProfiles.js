// KidsTubeFilter: tela de perfis (crianças + Adulto com PIN de setas).
//
// Aparece ao abrir o app e após inatividade. Enquanto aberta, captura todas as teclas.
// Perfil de criança: Shorts desligados e menus do TizenTube (botões vermelho/verde) travados.
// Tempo de tela: a cada minuto de uso avisa o servidor; esgotado/fora do horário → só o vídeo de bloqueio.

import sha256 from '../tiny-sha256.js';
import { configWrite } from '../config.js';
import { getState, onStateChange, refreshConfig, sendUsage, setProfile } from '../features/kidsState.js';
import { playRedirect } from '../features/kidsHook.js';

const KEY = { LEFT: 37, UP: 38, RIGHT: 39, DOWN: 40, ENTER: 13, BACK: 10009, ESC: 27, BACKSPACE: 8, RED: 403, GREEN: 404 };
const COLORS = ['#e53935', '#8e24aa', '#1e88e5', '#43a047', '#fb8c00', '#00897b'];

let overlay = null;
let mode = 'profiles'; // 'profiles' | 'pin'
let focus = 0;
let pin = '';
let pinError = '';
let lastInput = Date.now();

function el(tag, style, text) {
  const e = document.createElement(tag);
  if (style) e.style.cssText = style;
  if (text !== undefined) e.textContent = text;
  return e;
}

function profilesList() {
  const cfg = getState().config;
  const list = cfg?.profiles?.length ? cfg.profiles : [];
  return list;
}

function render() {
  if (!overlay) return;
  overlay.textContent = '';
  const box = el('div', 'display:flex;flex-direction:column;align-items:center;gap:3vh');
  if (mode === 'profiles') {
    box.appendChild(el('div', 'font-size:5vh;font-weight:600', 'Quem está assistindo?'));
    const row = el('div', 'display:flex;gap:4vw;margin-top:4vh');
    const list = profilesList();
    if (!list.length) {
      box.appendChild(el('div', 'font-size:3vh;opacity:.8', 'Carregando perfis… (verifique a conexão com o servidor de regras)'));
    }
    list.forEach((p, i) => {
      const card = el('div', `display:flex;flex-direction:column;align-items:center;gap:2vh;padding:2vh;border-radius:2vh;` +
        `border:0.6vh solid ${i === focus ? '#fff' : 'transparent'};transform:scale(${i === focus ? 1.08 : 1});transition:transform .15s`);
      const avatar = el('div', `width:18vh;height:18vh;border-radius:50%;background:${p.kind === 'adult' ? '#424242' : COLORS[i % COLORS.length]};` +
        'display:flex;align-items:center;justify-content:center;font-size:9vh;font-weight:700', p.kind === 'adult' ? '🔒' : p.name.charAt(0).toUpperCase());
      card.appendChild(avatar);
      card.appendChild(el('div', 'font-size:3.5vh', p.name));
      if (p.kind === 'child' && p.screen && p.screen.allowed === false) {
        card.appendChild(el('div', 'font-size:2.2vh;color:#ffb74d', `⏱ ${p.screen.reason}`));
      }
      row.appendChild(card);
    });
    box.appendChild(row);
  } else {
    box.appendChild(el('div', 'font-size:4.5vh;font-weight:600', 'PIN do Adulto'));
    box.appendChild(el('div', 'font-size:3vh;opacity:.8', 'Digite a sequência com as setas do controle'));
    box.appendChild(el('div', 'font-size:6vh;letter-spacing:1.5vw;min-height:8vh', pin.replace(/./g, '•') || ' '));
    box.appendChild(el('div', 'font-size:2.6vh;color:#ff8a80;min-height:3vh', pinError));
    box.appendChild(el('div', 'font-size:2.4vh;opacity:.7;margin-top:2vh', 'OK: apagar  ·  Voltar: perfis'));
  }
  overlay.appendChild(box);
}

export function showProfiles() {
  refreshConfig().then(() => overlay && render());
  mode = 'profiles';
  focus = 0;
  pin = '';
  pinError = '';
  if (!overlay) {
    overlay = el('div', 'position:fixed;inset:0;z-index:2147483647;background:rgba(8,8,8,.97);color:#fff;' +
      'font-family:Roboto,Arial,sans-serif;display:flex;align-items:center;justify-content:center');
    overlay.id = 'kidstube-profiles';
    document.body.appendChild(overlay);
  }
  document.querySelector('video')?.pause();
  render();
}

function hideProfiles() {
  overlay?.remove();
  overlay = null;
}

const HANDOFF_KEY = 'kidstube-handoff';
const HANDOFF_MS = 60 * 1000;

// Perfil escolhido logo antes da recarga (uso único, expira em HANDOFF_MS).
function takeHandoff() {
  let data = null;
  try {
    data = JSON.parse(window.localStorage[HANDOFF_KEY] || 'null');
    delete window.localStorage[HANDOFF_KEY];
  } catch (e) { data = null; }
  if (!data || typeof data.at !== 'number' || Date.now() - data.at > HANDOFF_MS || Date.now() < data.at) return null;
  return profilesList().find((p) => p.id === data.id) || null;
}

function choose(profile) {
  setProfile(profile);
  // Shorts só para o Adulto
  configWrite('enableShorts', profile.kind === 'adult');
  hideProfiles();
  // a recarga abaixo zera o estado da página: guarda a escolha por alguns segundos para o start() reaplicar
  try { window.localStorage[HANDOFF_KEY] = JSON.stringify({ id: profile.id, at: Date.now() }); } catch (e) { /* sem storage */ }
  // recarrega a tela inicial para aplicar o filtro ao que já estava carregado
  if (location.hash !== '#/') location.hash = '#/';
  else location.reload();
}

const ARROW = { 37: 'L', 38: 'U', 39: 'R', 40: 'D' };

// O PIN do Adulto é uma sequência de setas (U/D/L/R). Libera assim que a sequência bate,
// sem precisar de OK; o servidor guarda sha256(salt + sequência).
function pinMatches() {
  const cfg = getState().config;
  const salt = cfg?.adultPin?.salt;
  const hash = cfg?.adultPin?.hash;
  return Boolean(salt && hash && pin.length >= 4 && sha256(salt + pin) === hash);
}

function onOverlayKey(code) {
  const list = profilesList();
  if (mode === 'profiles') {
    if (code === KEY.LEFT) focus = Math.max(0, focus - 1);
    else if (code === KEY.RIGHT) focus = Math.min(list.length - 1, focus + 1);
    else if (code === KEY.ENTER && list[focus]) {
      if (list[focus].kind === 'adult') {
        mode = 'pin';
        focus = 0;
        pin = '';
        pinError = '';
      } else {
        choose(list[focus]);
        return;
      }
    }
  } else {
    if (code === KEY.BACK || code === KEY.ESC) {
      mode = 'profiles';
      focus = Math.max(0, list.findIndex((p) => p.kind === 'adult'));
    } else if (code === KEY.ENTER) {
      pin = '';
      pinError = '';
    } else if (ARROW[code]) {
      const cfg = getState().config;
      if (!cfg?.adultPin?.hash) {
        pinError = 'PIN ainda não definido no painel';
      } else {
        pin += ARROW[code];
        pinError = '';
        const adult = list.find((p) => p.kind === 'adult');
        if (adult && pinMatches()) { choose(adult); return; }
        if (pin.length >= 12) { pin = ''; pinError = 'Sequência incorreta'; }
      }
    }
  }
  render();
}

function keyHandler(evt) {
  lastInput = Date.now();
  if (overlay) {
    evt.preventDefault();
    evt.stopImmediatePropagation();
    if (evt.type === 'keydown') onOverlayKey(evt.keyCode);
    return false;
  }
  // Criança (ou ninguém escolhido): menus do TizenTube travados, para não religar Shorts etc.
  const profile = getState().profile;
  if ((!profile || profile.kind !== 'adult') && (evt.keyCode === KEY.RED || evt.keyCode === KEY.GREEN)) {
    evt.preventDefault();
    evt.stopImmediatePropagation();
    return false;
  }
  return true;
}

// Captura na janela: roda antes dos ouvintes do TizenTube (no document) e do YouTube.
window.addEventListener('keydown', keyHandler, true);
window.addEventListener('keyup', keyHandler, true);
window.addEventListener('keypress', keyHandler, true);

// Inatividade: Adulto sem teclas por N min → perfis (mesmo com vídeo tocando, para não ficar liberado);
// criança: só se nada estiver tocando.
setInterval(() => {
  if (overlay) return;
  const minutes = getState().config?.inactivityMinutes || 30;
  if (Date.now() - lastInput < minutes * 60 * 1000) return;
  const profile = getState().profile;
  const playing = (() => { const v = document.querySelector('video'); return v && !v.paused && !v.ended; })();
  if (profile?.kind === 'adult' || !playing) showProfiles();
}, 30 * 1000);

// Tempo de tela (perfil de criança): conta o minuto se o app está visível e em uso
// (vídeo tocando ou tecla nos últimos 2 min). Com o tempo esgotado manda 0 s, só para saber
// se os pais liberaram mais tempo, e mantém o vídeo de bloqueio na tela.
const USAGE_TICK = 60 * 1000;
let warned = null;

function toast(text) {
  const t = el('div', 'position:fixed;top:5vh;right:4vw;z-index:2147483646;background:rgba(20,20,20,.92);color:#fff;' +
    'font:3vh Roboto,Arial,sans-serif;padding:2vh 3vw;border-radius:1.5vh;border:.4vh solid #ffb74d', text);
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 10 * 1000);
}

function videoPlaying() {
  const v = document.querySelector('video');
  return Boolean(v && !v.paused && !v.ended);
}

setInterval(async () => {
  const { profile, policy } = getState();
  if (!profile || profile.kind !== 'child' || overlay || document.hidden) return;
  const active = videoPlaying() || Date.now() - lastInput < 2 * 60 * 1000;
  const screen = await sendUsage(policy?.timeUp || !active ? 0 : USAGE_TICK / 1000);
  if (!screen) return;
  if (screen.allowed && screen.remainingMinutes <= 5 && warned !== profile.id) {
    warned = profile.id;
    toast(`⏱ Faltam ${screen.remainingMinutes} min de YouTube hoje`);
  }
  if (screen.allowed && screen.remainingMinutes > 5 && warned === profile.id) warned = null;
  if (getState().policy?.timeUp && !videoPlaying()) playRedirect(); // repete o vídeo de bloqueio
}, USAGE_TICK);

let wasTimeUp = false;
onStateChange((st) => {
  if (overlay) render();
  const timeUp = Boolean(st.policy?.timeUp);
  if (timeUp && !wasTimeUp) {
    console.info('[KidsTubeFilter] tempo de tela:', st.policy.timeUp);
    playRedirect();
  }
  wasTimeUp = timeUp;
});

function start() {
  const handed = takeHandoff();
  if (handed) {
    // volta da recarga feita pelo choose(): mantém o perfil, sem nova tela
    setProfile(handed);
    configWrite('enableShorts', handed.kind === 'adult');
    lastInput = Date.now();
    return;
  }
  // Shorts desligados até alguém escolher o Adulto
  configWrite('enableShorts', false);
  showProfiles();
}

if (document.body) start();
else document.addEventListener('DOMContentLoaded', start);

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { buildPolicy, compileRules, findMatch, filterTree, blockForTime, blockPlayer, manualCaptionTracks, normalize, vttToText } from '../mods/features/kidsFilter.js';

const tile = (title, channel = 'Canal', id = 'aaaaaaaaaaa') => ({
  tileRenderer: { contentId: id, metadata: { tileMetadataRenderer: { title: { simpleText: title }, lines: [{ lineRenderer: { items: [{ lineItemRenderer: { text: { runs: [{ text: channel }] } } }] } }] } } },
});
const shelf = (items) => ({ contents: { sectionListRenderer: { contents: [{ shelfRenderer: { content: { horizontalListRenderer: { items } } } }] } } });
const itemsOf = (r) => r.contents.sectionListRenderer.contents[0].shelfRenderer.content.horizontalListRenderer.items;

const CONFIG = {
  version: 3,
  redirectVideoId: 'LGoWms_eOJE',
  profiles: [
    { id: 1, name: 'A', kind: 'child', rules: [{ pattern: 'feio', regex: false }], channels: ['Canal Ruim'], allowedVideos: ['bbbbbbbbbbb'] },
    { id: 2, name: 'B', kind: 'child', rules: [{ pattern: 'chato', regex: false }], channels: [], allowedVideos: [] },
    { id: 3, name: 'Adulto', kind: 'adult' },
  ],
};

test('normaliza acentos e maiúsculas', () => {
  assert.equal(normalize('PALAVRÃO Ação'), 'palavrao acao');
});

test('adulto não tem filtro; sem perfil vale a união das crianças', () => {
  assert.equal(buildPolicy(CONFIG, CONFIG.profiles[2]), null);
  const strict = buildPolicy(CONFIG, null);
  assert.deepEqual(strict.rules.map((r) => r.pattern), ['feio', 'chato']);
  assert.ok(!strict.allowedVideos.has('bbbbbbbbbbb')); // liberado só para A não vale para "ninguém"
  assert.ok(strict.allowedVideos.has('LGoWms_eOJE'));
});

test('remove cards por palavra e por canal, respeitando os liberados', () => {
  const policy = buildPolicy(CONFIG, CONFIG.profiles[0]);
  const r = shelf([tile('Vídeo FEIO'), tile('ok', 'Canal Ruim', 'ccccccccccc'), tile('feio mas liberado', 'X', 'bbbbbbbbbbb'), tile('bonito', 'Canal Bom', 'ddddddddddd')]);
  const stats = filterTree(r, policy);
  assert.deepEqual(itemsOf(r).map((i) => i.tileRenderer.contentId), ['bbbbbbbbbbb', 'ddddddddddd']);
  assert.deepEqual(stats.removed.map((x) => x.reason).sort(), ['canal', 'palavra']);
});

test('regras de um filho não valem para o outro', () => {
  const r = shelf([tile('muito chato')]);
  filterTree(r, buildPolicy(CONFIG, CONFIG.profiles[0]));
  assert.equal(itemsOf(r).length, 1);
  filterTree(r, buildPolicy(CONFIG, CONFIG.profiles[1]));
  assert.equal(itemsOf(r).length, 0);
});

test('bloqueia o player por descrição e por canal; nunca o vídeo de substituição', () => {
  const policy = buildPolicy(CONFIG, CONFIG.profiles[0]);
  const desc = { playabilityStatus: { status: 'OK' }, streamingData: {}, videoDetails: { videoId: 'x1', title: 'ok', shortDescription: 'tem feio aqui', author: 'Y' } };
  assert.equal(blockPlayer(desc, policy).reason, 'palavra');
  assert.equal(desc.playabilityStatus.status, 'ERROR');
  const chan = { playabilityStatus: { status: 'OK' }, videoDetails: { videoId: 'x2', title: 'ok', shortDescription: '', author: 'Canal Ruim' } };
  assert.equal(blockPlayer(chan, policy).reason, 'canal');
  const redirect = { playabilityStatus: { status: 'OK' }, videoDetails: { videoId: 'LGoWms_eOJE', title: 'feio', shortDescription: '' } };
  assert.equal(blockPlayer(redirect, policy), null);
});

test('legendas: só as manuais e VTT vira texto', () => {
  const r = { captions: { playerCaptionsTracklistRenderer: { captionTracks: [{ kind: 'asr', baseUrl: 'u1', languageCode: 'pt' }, { baseUrl: 'u2', languageCode: 'pt' }] } } };
  assert.deepEqual(manualCaptionTracks(r).map((t) => t.baseUrl), ['u2']);
  assert.equal(vttToText('WEBVTT\n\n00:00:00.000 --> 00:00:01.000\n<c>olá</c> mundo\n\n00:00:01.000 --> 00:00:02.000\nolá mundo\n'), 'olá mundo');
});

test('lista herdada compila em JS e mantém os falsos positivos de fora', () => {
  const rules = compileRules(readFileSync(new URL('../regras/palavras-iniciais.txt', import.meta.url), 'utf8')
    .split('\n').map((l) => l.trim()).filter((l) => l && !l.startsWith('#'))
    .map((l) => (l.startsWith('re:') ? { pattern: l.slice(3), regex: true } : { pattern: l, regex: false })));
  assert.equal(rules.length, 40);
  for (const t of ['que PORRA é essa', 'foda-se', 'Filho da Puta', 'seu cuzão', 'fdp', 'seu idiota', 'vou te matar', 'muito sangue']) assert.ok(findMatch(rules, t), t);
  for (const t of ['o veado correu', 'a abelha pica', 'shitake', 'cacetinho', 'Mata Atlântica', 'matemática', 'mortadela']) assert.equal(findMatch(rules, t), null, t);
});

test('tempo esgotado: bloqueia qualquer vídeo, menos o de bloqueio', () => {
  const other = { playabilityStatus: { status: 'OK' }, streamingData: {}, videoDetails: { videoId: 'abc', title: 'desenho' } };
  assert.equal(blockForTime(other, 'LGoWms_eOJE', 'Fora do horário'), true);
  assert.equal(other.playabilityStatus.status, 'ERROR');
  assert.equal(other.streamingData, undefined);
  const redirect = { playabilityStatus: { status: 'OK' }, videoDetails: { videoId: 'LGoWms_eOJE' } };
  assert.equal(blockForTime(redirect, 'LGoWms_eOJE'), false);
  assert.equal(redirect.playabilityStatus.status, 'OK');
  assert.equal(blockForTime({ contents: {} }, 'LGoWms_eOJE'), false);
});

test('lista de conteúdo sexual: pega as variações e deixa o conteúdo infantil passar', () => {
  const rules = compileRules(readFileSync(new URL('../regras/palavras-sexuais.txt', import.meta.url), 'utf8')
    .split('\n').map((l) => l.trim()).filter((l) => l && !l.startsWith('#'))
    .map((l) => (l.startsWith('re:') ? { pattern: l.slice(3), regex: true } : { pattern: l, regex: false })));
  assert.ok(rules.length >= 50);
  for (const t of ['vídeo de SEXO', 'dança sensual', 'como transar', 'filme +18', 'conteúdo 18+', 'Pornografia',
    'mulher nua', 'menina peladinha', 'ereção', 'punheta', 'masturbação', 'tesão', 'tarado', 'Wesley Safadão',
    'garota de programa', 'stripper', 'sexy girl', 'Educação sexual', 'onlyfans', 'proibido para menores']) {
    assert.ok(findMatch(rules, t), t);
  }
  for (const t of ['Pintinho amarelinho', 'Pica-Pau', 'pelada no campinho', 'receita gostosa de bolo', 'piranha no rio',
    'sexta-feira', 'Essex', 'transamazônica', 'transporte', 'nuvem', 'nuance', 'rua da praia', 'eu não sei', 'perereca pulando',
    'Moby Dick', 'o galo cocoricó', 'em 2018+ jogos', '+180 km', 'pomar', 'tarefa', 'safari',
    'peito de frango', 'eleição', 'nunca']) {
    assert.equal(findMatch(rules, t), null, t);
  }
});

test('vídeo bloqueado pelo id: some dos cards e do player, mesmo sem palavra', () => {
  const cfg = { redirectVideoId: 'LGoWms_eOJE', profiles: [{ id: 1, name: 'A', kind: 'child', rules: [], channels: [],
    allowedVideos: ['vid00000001'], blockedVideos: ['vid00000001', 'LGoWms_eOJE'] }] };
  const policy = buildPolicy(cfg, cfg.profiles[0]);
  assert.ok(!policy.blockedVideos.has('LGoWms_eOJE'));
  const r = { playabilityStatus: { status: 'OK' }, streamingData: {}, videoDetails: { videoId: 'vid00000001', title: 'desenho' } };
  assert.equal(blockPlayer(r, policy).reason, 'vídeo bloqueado');
  const tree = { items: [{ tileRenderer: { onSelectCommand: { watchEndpoint: { videoId: 'vid00000001' } }, metadata: { tileMetadataRenderer: { title: { simpleText: 'ok' } } } } }] };
  const stats = filterTree(tree, policy);
  assert.equal(stats.removed.length, 1);
});

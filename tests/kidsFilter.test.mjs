import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { compileRules, findMatch, filterTree, blockPlayer, normalize } from '../mods/features/kidsFilter.js';

const tile = (title, channel = 'Canal') => ({
  tileRenderer: { metadata: { tileMetadataRenderer: { title: { simpleText: title }, lines: [{ lineRenderer: { items: [{ lineItemRenderer: { text: { runs: [{ text: channel }] } } }] } }] } } },
});

test('normaliza acentos e maiúsculas', () => {
  assert.equal(normalize('PALAVRÃO Ação'), 'palavrao acao');
});

test('remove cards da busca e das prateleiras', () => {
  const rules = compileRules([{ pattern: 'peppa', regex: false }]);
  const r = { contents: { sectionListRenderer: { contents: [{ shelfRenderer: { content: { horizontalListRenderer: { items: [tile('Peppa Pig episódio'), tile('Mundo Bita'), tile('Desenho', 'PEPPA oficial')] } } } }] } } };
  const stats = filterTree(r, rules);
  const items = r.contents.sectionListRenderer.contents[0].shelfRenderer.content.horizontalListRenderer.items;
  assert.equal(items.length, 1);
  assert.equal(stats.removed.length, 2);
});

test('lockupViewModel também é filtrado', () => {
  const rules = compileRules([{ pattern: 'feio', regex: false }]);
  const r = { items: [{ lockupViewModel: { metadata: { lockupMetadataViewModel: { title: { content: 'Muito FEIO' } } } } }, { lockupViewModel: { metadata: { lockupMetadataViewModel: { title: { content: 'Bonito' } } } } }] };
  filterTree(r, rules);
  assert.equal(r.items.length, 1);
});

test('bloqueia o player por descrição', () => {
  const rules = compileRules([{ pattern: 'palavrão', regex: false }]);
  const r = { playabilityStatus: { status: 'OK' }, streamingData: {}, videoDetails: { title: 'ok', shortDescription: 'tem palavrao aqui' } };
  assert.equal(blockPlayer(r, rules), 'palavrão');
  assert.equal(r.playabilityStatus.status, 'ERROR');
  assert.equal(r.streamingData, undefined);
});

test('não mexe em player limpo', () => {
  const rules = compileRules([{ pattern: 'feio', regex: false }]);
  const r = { playabilityStatus: { status: 'OK' }, videoDetails: { title: 'bonito', shortDescription: '' } };
  assert.equal(blockPlayer(r, rules), null);
  assert.equal(r.playabilityStatus.status, 'OK');
});

test('lista herdada compila em JS e mantém os falsos positivos de fora', () => {
  const rules = compileRules(readFileSync(new URL('../regras/palavras-iniciais.txt', import.meta.url), 'utf8')
    .split('\n').map((l) => l.trim()).filter((l) => l && !l.startsWith('#'))
    .map((l) => (l.startsWith('re:') ? { pattern: l.slice(3), regex: true } : { pattern: l, regex: false })));
  assert.equal(rules.length, 34);
  for (const t of ['que PORRA é essa', 'foda-se', 'Filho da Puta', 'seu cuzão', 'fdp']) assert.ok(findMatch(rules, t), t);
  for (const t of ['o veado correu', 'a abelha pica', 'shitake', 'cacetinho', 'disputa de rima']) assert.equal(findMatch(rules, t), null, t);
});

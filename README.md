# KidsTubeFilter

Filtro parental **dentro do YouTube da TV Samsung QN90B**: um módulo do [TizenBrew](https://github.com/reisxd/TizenBrew) altera a interface oficial do YouTube para TV, no mesmo estilo do [TizenTube](https://github.com/reisxd/TizenTube). Sucessor do projeto YoutubeBlockForKids, encerrado porque o modelo de download não permitia busca livre.

## Requisitos
- **Busca livre**, sem depender de download: é o próprio YouTube.
- **Um perfil por criança**, cada um com as suas regras.
- **Bloqueio por título, descrição e legenda escrita.** Só legendas manuais contam; as automáticas (ASR) são ignoradas.
- **Sem Shorts.**
- **Perfil Adulto com PIN**, que desliga o filtro para navegar livremente.

## Arquitetura (proposta)
- **Módulo na TV (JS)**:
  - intercepta as respostas JSON do YouTube TV;
  - esconde os cards cujo título casa com as regras e remove as prateleiras e a aba de Shorts;
  - no play, lê a descrição e as legendas manuais do player e, se casar, mostra a tela "conteúdo bloqueado";
  - tem a tela de perfis, com PIN para o perfil Adulto.
- **Servidor de regras** (na rede local):
  - entrega as regras de cada perfil para o módulo;
  - recebe o registro de bloqueios;
  - tem o painel dos pais e os avisos no Telegram.

## Código
- **Fork do [TizenTube](https://github.com/reisxd/TizenTube)** (GPL-3.0; remote `upstream`). O que mantém: bloqueio de anúncios, SponsorBlock e o restante do TizenTube.
- `mods/features/kidsFilter.js`: o filtro. Ele envolve o `JSON.parse` depois do TizenTube e:
  - remove os cards cujo texto casa com as regras;
  - troca a resposta do player por um erro **"Conteúdo bloqueado"** quando o título, a descrição ou as tags casam.
- Shorts desligados por padrão (`enableShorts: false` em `mods/config.js`).
- Build: `npm run build` (gera `dist/userScript.js` e `dist/service.js`). Testes: `npm test`.
- **`dist/` é versionado**, porque o TizenBrew carrega o módulo do GitHub público pelo jsDelivr (`gh/ricardofelix1984/tizenkidstubefilter`). O GitLab é o repositório principal. Para publicar a `main` no GitHub, rode `scripts/publicar-github.sh`. O token fica no `.secrets.env`. O script envia só uma foto da árvore atual, sem o histórico do GitLab, recusa publicar se encontrar dado pessoal e limpa o cache do jsDelivr.
- Para atualizar com o upstream: `git fetch upstream && git merge upstream/main`.

## Plano
1. **Prova de conceito**: instalar o TizenBrew e o TizenTube na QN90B e fazer um módulo mínimo que esconde da busca um vídeo com uma palavra de teste.
2. Filtro por descrição e legenda manual no play, mais a tela de bloqueio.
3. Perfis e PIN.
4. Servidor de regras, painel e Telegram.

## Reaproveitado do YoutubeBlockForKids
- `regras/palavras-iniciais.txt`: 34 regras, revisadas contra falsos positivos ("veado", "pica", "rola", "shitake"). Atenção: a regra `[ __ ]` só valia para legenda automática, que agora fica de fora.


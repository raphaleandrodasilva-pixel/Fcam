# FLUXO_2D.md: CAM 2D com fluxo inspirado no Fusion

Para o opencode. Base: repositório Fcam (commit 295af8c) e os PDFs de referência.
Manter o visual atual. Uma etapa por vez, cada uma com testes.

## Etapa 0: corrigir o contorno 2D (antes de tudo)
Em `generate_contour_toolpath`:
1. Nenhum `rapid` abaixo do plano de retração. Descer em avanço até a rampa.
2. No primeiro passe, começar em `ramp_pts[0]`.
3. Rampa ao longo do percurso ou em zigue-zague curto, sem se afastar do contorno.
4. Usar `geometry.direction`. Com M3, concordante: externo horário, interno anti-horário.
5. Usar a altura `feed` para sair do rápido; não chegar em rápido no topo.

## Fluxo comum a todas as operações
Setup -> escolher a estratégia no botão/menu -> Ferramenta -> Geometria -> Alturas ->
Passes -> Ligações -> OK gera a trajetória.

- Painel continua aberto durante a seleção no modelo (hoje ele fecha e reabre).
- Cada clique atualiza a lista e a prévia.
- Seta no contorno mostra lado e sentido; clicar na seta inverte.
- Trocar de ferramenta recarrega os dados de corte.
- Campos com dica ao passar o mouse.
- Só mostrar campos que afetam a trajetória. Opção sem efeito fica oculta.
- Operação: OK, gerada, desatualizada, aviso, erro, com a mensagem visível.
- Ajustes automáticos (ex.: subir retração) viram aviso, nunca em silêncio.
- Menu do botão direito: editar, duplicar (Ctrl+D), regenerar, excluir.
- Duplicar e trocar só a geometria deve funcionar.

## Etapa 1: Facear
- Geometria automática: topo do bruto até o topo do modelo, sem clique obrigatório.
- Passes: direção do passe, passo lateral, sobremetal axial, múltiplas profundidades.
- Ferramenta entra e sai por fora do bruto.

## Etapa 2: Contorno 2D
- Seleção por cadeia: clicar numa aresta completa o contorno; várias cadeias por operação.
- Contornos abertos e fechados; cada cadeia no seu nível Z.
- Múltiplas profundidades, passes de desbaste e acabamento (hoje os campos existem:
  conferir se geram movimento).
- Compensação: no CAM, G41/G42, desgaste.
- Chanfro: mesma base, com offset da ponta da ferramenta.

## Etapa 3: Cavidade 2D
- Selecionar face do fundo ou contorno; respeitar ilhas.
- Passo lateral, sobremetal radial e axial, entrada em hélice ou rampa.
- Recusar com mensagem se a ferramenta não couber.

## Etapa 4: Furação
- Clicar numa face cilíndrica; opção "selecionar mesmo diâmetro".
- Profundidade vinda da geometria; opção de a ponta atravessar o fundo.
- Ciclos: furar, quebra-cavaco, pica-pau, roscar.

## Etapa 5: Simular e pós
- Simular a trajetória com a ferramenta antes de liberar o G-code.
- Pós Fanuc só depois das etapas 0 a 4. Operação com erro ou desatualizada não sai.

## Depois
2D Adaptive, mandrilamento (bore) e modelos de operações (templates).

## Testes obrigatórios
- Nenhum rápido abaixo da retração.
- Rampa desce gradualmente em todos os passes.
- Sentido muda com concordante/discordante.
- Trajetória não invade o contorno nem as ilhas (distância >= raio + sobremetal).
- Ferramenta maior que o espaço gera erro, não trajetória.

## Referências
- MFG226547L (Kevin Lee): p. 3-13, fluxo, 5 abas, duplicar, furação, templates.
- Autodesk Fusion 360 CAM: p. 14-16 e 20-36, tipos de operação, abas, face, contorno, pocket.
- MFG321728 (Paul Clauss): p. 16, avisos e erros.

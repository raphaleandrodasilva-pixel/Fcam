# LACUNAS_2D.md: plano do que falta em relação ao Fusion

Base: commit fec3aaa (operações e parâmetros). Para o opencode.
Antes de tudo: corrigir o pós (G43 H e compensação dupla).
Ordem: pós, depois Lote 0 (fronteiras), depois A, B, C, D, E.
Um lote por vez, com testes e um commit. Conferir no código antes de criar: algum item pode existir em parte.
Todo campo novo precisa afetar a trajetória.

## Estratégias que não existem
| Estratégia | Para que serve |
|---|---|
| 2D Adaptive | desbaste com carga constante |
| Bore | alargar furo/rebaixo em hélice |
| Circular | furo ou pino redondo |
| Thread (fresamento de rosca) | rosca interna e externa |
| Trace | seguir aresta 3D |
| Engrave | gravação de texto com fresa em V |

## Lote 0: fronteiras de usinagem (fazer antes dos outros)
Hoje não há fronteira selecionável. Facear usa o retângulo do bruto; Cavidade usa o maior
contorno fechado como parede e aceita uma só por operação.
- Aba Geometria: "Fronteira" = Bruto ou Seleção (faces, arestas ou sketch).
- "Posição da ferramenta" = Dentro, Centro ou Fora, mais offset adicional.
- Facear: recortar os passes pela fronteira; respeitar bruto cilíndrico.
- Cavidade: várias cavidades na mesma operação, cada uma com suas ilhas (pelo aninhamento).
- Nunca descartar contorno ou laço em silêncio: mostrar aviso.
- Validar passo lateral menor que o diâmetro; sem sobra no centro nem em volta das ilhas.
- Fronteira desenhada no viewport com cor própria.
- Testes: duas cavidades, cavidade com ilha, facear com fronteira menor que o bruto,
  cobertura da área.
- Depois: cavidade aberta.

## Lote A: passes e ligações (vale para todas)
- Passes de acabamento no fundo, separados dos radiais; passe de mola (repetir o acabamento).
- Múltiplas profundidades: passe de acabamento em Z, ordem por profundidade ou por cavidade.
- Passes radiais de desbaste (quantidade e passo).
- Permanecer abaixo (keep tool down), com distância máxima e altura de levantamento.
- Raio e ângulo de varredura do lead separados; lead vertical.
- Posição de entrada escolhida também para rampa e furos de pré-furação.
- Tolerância e suavização; saída em arco G2/G3 (hoje o pós só emite G1).

## Lote B: contorno
- Abas de fixação (tabs): quantidade ou posição, largura, altura, forma.
- Inclinação (taper) nas paredes.
- Extensão tangencial em contornos abertos.
- Usinagem de sobra (rest machining).

## Lote C: cavidade e facear
- Cavidade: passo lateral máximo e mínimo, morph/espiral, seleção do bruto, sobra.
- Facear: ângulo do passe, extensão além do bruto, passe só num sentido.

## Lote D: furação
- Ordem dos furos (menor caminho).
- Temporização no fundo, alargar, mandrilar, escarear.
- Modelos (spot + furo + rosca) reutilizáveis.

## Lote E: novas estratégias
Ordem: Bore, Circular, Thread, Trace/Engrave, Adaptive (a mais difícil, por último).

## Origem
Abas, tipos de operação, duplicar e templates estão nos PDFs (MFG226547L p. 3-13;
Autodesk Fusion 360 CAM p. 14-36). Vários parâmetros detalhados vêm do conhecimento
geral do Fusion, não dos PDFs: conferir na ajuda do Fusion antes de implementar.

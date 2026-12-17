# USINAGEM_3D_TORNO.md: fresamento 3D e torneamento no Fcam

Base: commit fec3aaa. Para o opencode.

## Regras
- Fazer depois do pós corrigido e do Lote 0 (fronteiras) do LACUNAS_2D.md.
- Código novo em módulos próprios (`fcam/lathe/`, `fcam/mill3d/`); não aumentar o `toolpath.py`.
- Uma etapa por vez, com testes e um commit. Todo campo da tela precisa afetar a trajetória.
- Manter o visual atual e as abas Ferramenta, Geometria, Alturas, Passes, Ligações.
- Nunca gerar percurso parcial em silêncio: erro ou aviso claro.

---

# Parte 1: Torno

Hoje existem só as identidades `lathe_face`, `lathe_profile`, `lathe_groove` e `lathe_thread`
(sem geração), `StockDiameter`, `ChuckPlane` e `OperationType = Turning`.
Não há ferramenta de torno na biblioteca, e o pós é só de fresamento.

## T1: base
**Setup (Turning)**
- v1: eixo da peça paralelo ao Z global. Se não estiver, mostrar erro.
- Zero na face da peça, sobre o eixo. Z+ se afasta da placa.
- Bruto: diâmetro, comprimento, sobremetal na face. Placa: `ChuckPlane`. Plano seguro em X e Z.

**Coordenadas do percurso:** `x` = raio, `z` = eixo, `y` = 0. O diâmetro só aparece no pós.
Novos movimentos: `arc_cw` e `arc_ccw` com `i` e `k` (em raio).

**Ferramentas de torno** (`models.py` e editor)
- Tipos: externo, interno (barra), canal, corte, rosca, broca de centro.
- Campos: forma do inserto, ângulo de ponta, raio de ponta, ângulo de posição, mão,
  orientação da ponta (1 a 9, padrão Fanuc), largura (canal/corte), comprimento e
  diâmetro mínimo (barra interna), número T e corretor.
- Corte: velocidade constante (m/min) ou RPM, RPM máximo, avanço em mm/rot, profundidade de corte.

**Perfil**
- Cortar o sólido por um meio-plano que contém o eixo e ordenar as arestas em (raio, z).
- Guardar retas e arcos como primitivas, sem transformar em polilinha.
- Se a peça não for de revolução (rasgo, furo transversal), avisar.
- Geometria: escolher início e fim do trecho no modelo, com extensão em cada ponta.

## T2: facear e perfil externo
**Facear:** passes em X do diâmetro do bruto até abaixo do centro (no mínimo o raio de ponta).

**Desbaste externo**
1. Perfil limite = perfil final + sobremetal em X e em Z.
2. Níveis de raio, do bruto até o limite, pela profundidade de corte.
3. Cada passe vai em direção à placa (Z-) até cruzar o limite.
4. Saída a 45 graus, recuo em rápido até o Z inicial, próximo nível.
5. Passe final de semiacabamento seguindo o limite.
6. v1: rebaixos (perfil que diminui e volta a subir) não são usinados; avisar.

**Acabamento:** seguir o perfil com entrada e saída tangentes.

**Raio de ponta** (o CAM calcula; G41/G42 é opção posterior)
- Deslocar o perfil pelo raio `r` para obter o centro da ponta.
- Programar a ponta imaginária: orientação 3 (externo) = centro + (X -r, Z -r);
  orientação 2 (interno) = centro + (X +r, Z -r).

**Segurança:** nada em Z menor que `ChuckPlane` + folga; rápido nunca atravessa o bruto restante.

## T3: interno e furação no centro
- `lathe_drill` (furo no eixo) e `lathe_bore` (perfil interno, mesma lógica com X crescendo).
- Validar diâmetro mínimo e balanço da barra contra o furo existente.

## T4: canal e corte
- Canal: mergulhos com sobreposição, depois acabamento das paredes e do fundo.
  Opção de quebra-cavaco e tempo no fundo.
- Corte (`lathe_partoff`): posição Z, passar do centro, reduzir avanço no final.

## T5: rosca
- Externa e interna: passo, diâmetro, comprimento, entradas, passadas vazias.
- Altura do filete ISO: externa 0,6134 x P; interna 0,5413 x P.
- Sempre em RPM fixo (G97), com folga de aceleração antes da rosca.

## T6: pós Fanuc de torno (arquivo separado do de fresa)
```
%
O1001
G21 G18 G40 G80 G99
G28 U0 W0
T0101
G50 S2500
G96 S180 M03
M08
G00 X52.0 Z2.0
G01 Z-30.0 F0.2
...
M09
M05
G28 U0 W0
M30
%
```
- X sempre em diâmetro. Arcos G02/G03 com I e K (I em raio) ou R.
- Rosca: G76 em duas linhas. Exemplo M10x1,5:
  `G76 P010060 Q100 R0.05` e `G76 X8.16 Z-20.0 P920 Q300 F1.5`
- Ciclos G71/G70 só depois que os movimentos explícitos estiverem validados.
- Conferir os códigos no manual do seu comando antes de rodar na máquina.

**Viewport e simulação:** desenhar o percurso no plano do torno e conferir rápido dentro do bruto.

---

# Parte 2: Fresamento 3D

## Dependência: OpenCamLib (LGPL 2.1)
- Calcula onde a ferramenta encosta numa malha STL (drop-cutter e waterline).
- Ubuntu: `sudo apt install python3-opencamlib` (FreeCAD instalado pelo apt).
- `pip install opencamlib` só tem pacote pronto até o Python 3.11.
- AppImage ou Snap usam outro Python: conferir no console do FreeCAD com `import opencamlib`
  (ou `import ocl`, conforme o pacote).
- Import protegido: sem a biblioteca, mostrar aviso e manter o 2D funcionando.

Uso testado (pip, Python 3.11):
```python
import opencamlib as ocl
surf = ocl.STLSurf()
surf.addTriangle(ocl.Triangle(ocl.Point(*a), ocl.Point(*b), ocl.Point(*c)))

pdc = ocl.PathDropCutter()
pdc.setSTL(surf)
pdc.setCutter(ocl.BallCutter(6, 20))        # diâmetro, comprimento
pdc.setSampling(0.2)
pdc.setZ(z_min)                             # altura mínima
path = ocl.Path()
path.append(ocl.Line(ocl.Point(0, y, 0), ocl.Point(100, y, 0)))
pdc.setPath(path)
pdc.run()
pontos = [(p.x, p.y, p.z) for p in pdc.getCLPoints()]   # z = ponta da ferramenta

wl = ocl.Waterline()
wl.setSTL(surf)
wl.setCutter(ocl.BallCutter(6, 20))
wl.setSampling(0.2)
wl.setZ(z)
wl.run()
lacos = wl.getLoops()
```

## D1: base
- Malha: `shape.tessellate(tolerancia)`, deslocada para o WCS do setup.
- Ferramentas: reta `CylCutter`, esférica `BallCutter`, toroidal `BullCutter(d, raio, comp)`.
- Sobremetal `s` (mesmo valor em XY e Z):
  - esférica: `BallCutter(D+2s)`; toroidal: `BullCutter(D+2s, r+s)`; reta: `BullCutter(D+2s, s)`
  - drop-cutter: Z real = Z calculado + s
  - waterline: calcular em z - s e gravar em z
- Fronteira do Lote 0 (dentro, centro, fora) e faixa de altura topo/fundo.

## D2: Paralelo (acabamento)
- Passo, ângulo, zigue-zague ou um sentido, tolerância.
- Ligações: recuo até a altura segura ou permanecer abaixo quando o trajeto for seguro.
- Primeira estratégia a entregar.

## D3: Contorno 3D (waterline)
- Níveis em Z; inclinação mínima e máxima para limitar às paredes.
- Ordenar laços por nível, respeitando concordante/discordante.

## D4: Desbaste por níveis
- Para cada Z: região = fronteira/bruto menos a seção da peça com sobremetal.
- Limpar com offsets (aceitar várias regiões e ilhas) e rampa helicoidal na entrada.
- Depois: trajetória adaptativa. O CAM do FreeCAD já tem `area.Adaptive2d`; ver como
  `Path/Op/Adaptive.py` chama antes de usar.

## D5: depois
Horizontal (faces planas), Scallop, Pencil, usinagem de sobra.

## Limite a declarar na tela
O OpenCamLib protege a parte de corte, não o suporte nem a haste. Até existir a checagem,
avisar quando a profundidade passar do comprimento de corte da ferramenta.

---

# Testes mínimos
| Etapa | Teste |
|---|---|
| T2 | eixo escalonado: nenhum ponto dentro do perfil + sobremetal; X do G-code = 2 x raio |
| T2 | raio de ponta num cone e num arco, comparando com o cálculo manual |
| T5 | G76 do M10x1,5 igual ao exemplo |
| D1 | rampa z = x/2, fresa esférica D6: em x = 0, ponta em z = 0,354; reta D6: z = 1,5 |
| D2/D3 | tronco de pirâmide: sem invasão, laços fechados |
| D4 | cavidade com ilha: sem invasão e sem sobra acima do sobremetal |

# Ordem
T1, T2, D1, D2, D3, T3, T4, T5, D4, D5. O pós de torno (T6) entra junto com T2 e cresce a cada etapa.

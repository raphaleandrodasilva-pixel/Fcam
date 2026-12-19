# Como desenvolver um pós-processador no FCam

O FCam tem **pós-processadores próprios**. Eles **não** seguem o padrão de
script do FreeCAD CAM (`nome_post.py` com `export(objectslist, filename, argstring)`).
Os pós leem direto a trajetória neutra do FCam. Antes de escrever qualquer
linha, validam:

- o status da operação;
- as ligações (links);
- a emissão;
- o WCS.

GRBL, LinuxCNC e Mach3/Mach4 foram adaptados dos scripts do FreeCAD para
dialetos nativos:

| dialeto | o que muda |
|---|---|
| `grbl` | sem `%`/O e sem G43; troca manual vira M00; furação expandida em G00/G01; sem G41/G42 nem macho |
| `linuxcnc` | O vira comentário; macho rígido via G33.1 K; sem G76 |
| `mach` | O vira comentário; macho G84/G74 flutuante; sem G76 |

Torno e fio usam o pós Fanuc de `fcam/lathe/post.py` / `fcam/wire/post.py`, traduzido por
`_finish_lathe` / `_finish_wire` em `fcam/post.py`:

| perfil | o que muda |
|---|---|
| `siemens_iso_lathe` | G291 no início; G04 X em segundos (G76 em duas linhas mantido) |
| `mazak_eia_lathe` | igual ao Fanuc (rascunho) |
| `okuma_lathe` | G95; T020302 (corretor + nº + raio de ponta); sem G28/G54; G04 F; G76 bloqueado (rascunho) |
| `fagor_8065_lathe` | %NOME, G71, T n D n, G95, G192 S, sem G28, G04 K; G76 bloqueado (rascunho) |
| `agiecharmilles_cut` | ISO de fio Fanuc; bloqueia conicidade acima de `max_taper` (30°) (rascunho) |

O id antigo `heidenhain` aponta para `heidenhain_klartext`. A ponte para
scripts do FreeCAD (`engine: "freecad"`, `fcam/post_freecad.py`) continua
existindo para perfis que a usem, mas nenhum perfil embutido depende dela.

---

## 1. Arquitetura

| Arquivo | Papel |
|---|---|
| `fcam/post_profiles.py` | Catálogo de perfis (`PROFILES`, `PROFILE_ORDER`), perfis do usuário (JSON), opções, extensão de arquivo |
| `fcam/post.py` | Pós nativo ISO (Fanuc), dialetos (`_finish_iso`), ciclos de furação (`_drill_cycle_lines`), programa de uma operação (`fanuc_gcode`) e composto (`fanuc_program`) |
| `fcam/post_heidenhain.py` | Exemplo de **motor próprio**: traduz a seção ISO interna para Klartext |
| `fcam/post_freecad.py` | Ponte para scripts de pós do FreeCAD CAM |
| `fcam/post_manager.py` | Tela "Pós-processadores" (árvore tipo de máquina → fabricante → perfil; perfis do usuário) |
| `fcam/post_validation.py` | Capacidades por família (códigos de ciclo aceitos etc.) |
| `fcam/lathe/post.py`, `fcam/wire/post.py` | Pós de torno e de fio (Fanuc) |
| `tests/test_post_dialects.py` | Testes dos dialetos, das opções do usuário e do tradutor Klartext |

Como uma operação vira programa:

```
Setup.PostProcessor (id do perfil)
        │
        ▼
post_profiles.profile_for_setup(setup)  ──►  perfil (dict)
        │
        ├─ engine "native"     → post.fanuc_gcode / fanuc_program
        │                         └─ _drill_cycle_lines(..., profile)   (ciclos por dialeto)
        │                         └─ _finish_iso(lines, profile)        (dialeto + opções)
        ├─ engine "heidenhain" → post_heidenhain.heidenhain_gcode / heidenhain_program
        └─ engine "freecad"    → post_freecad (script do FreeCAD)
```

A seção de cada operação (troca de ferramenta, movimentos e ciclos) vem de
`post._operation_section()`. É **um único lugar** com todas as validações.
Motores novos devem reaproveitá-la em vez de ler a trajetória por conta própria.

---

## 2. Campos de um perfil

```python
"meu_id": {
    "id": "meu_id",
    "label": "Fabricante Modelo (fresamento)",   # aparece no Setup e no gerenciador
    "manufacturer": "Fabricante",               # agrupa na árvore do gerenciador
    "controller": "Comando / formato",
    "dialect": "fanuc",        # variação de sintaxe (ver seção 3)
    "engine": "native",        # native | heidenhain | freecad | <novo motor>
    "script": "",              # só para engine "freecad": nome do script
    "families": ("milling",),  # milling | turning | wire  (tipo de máquina)
    "units": ("mm", "in"),
    "wcs_rotation": True,      # aceita WCS rotacionado (compensado em coordenadas)
    "tilt": False,             # planos inclinados (G68.2 etc.): ainda não
    "arcs": ("G17", "G18", "G19"),
    "cycles": True,            # emite ciclos fixos de furação
    "verified": True,          # True = conferido no manual oficial; False = RASCUNHO
    "source": "Manual XYZ, capítulo N",   # de onde veio cada regra
    "description": "Resumo do que muda em relação ao Fanuc.",
}
```

Se o perfil for de fresamento ISO, comece com `dict(_ISO_MILL, **{...})`.

**Regra:** só marque `verified: True` quando as regras tiverem sido conferidas no
manual oficial do comando. Sem manual, deixe `verified: False` e escreva
"RASCUNHO" no `label`. O gerenciador mostra o aviso.

---

## 3. Caso A — comando ISO parecido com Fanuc (dialeto)

Exemplos: Mitsubishi, Mazak EIA, Siemens em modo ISO, Okuma.

1. **Perfil:** crie a entrada em `PROFILES` com `"dialect": "meu_dialeto"` e
   coloque o id em `PROFILE_ORDER`.
2. **Cabeçalho, troca, WCS, rodapé:** em `post._finish_iso()`, adicione um
   `elif dialect == "meu_dialeto":` que reescreve as linhas que o pós Fanuc
   emite. Os formatos dessas linhas são conhecidos e estáveis:
   - `%` e `O0001 (comentário)`
   - `G21 G17 G40 G49 G80 G90 G94` (cabeçalho de modais)
   - `T05 M06`, `G43 H05`, `S1200 M03`, `M08`
   - `G54` … `G59`, `G54.1 P1`
   - `G91 G28 Z0`, `G90`, `M30`

   Exemplos já prontos:
   - Mazak troca `T05 M06` por `T05 T00 M06`;
   - Okuma troca `G43 H05` por `G56 H05` e `G54` por `G15 H1`;
   - Siemens tira o `%` e coloca `G291`.
3. **Ciclos de furação:** em `post._drill_cycle_lines()`, ajuste o que mudar:
   - roscamento síncrono: Fanuc/Siemens usam `M29 S`, Mitsubishi `,R1 F=passo`, Mazak `H100 F=passo`;
   - códigos de ciclo e palavras extras.
   O agrupamento por plano R, G98/G99 e G80 já é feito ali.
4. **Recurso não suportado:** levante `PostError("mensagem clara")`.
   Nunca emita algo de que não tem certeza. Exemplo: o Okuma recusa roscamento.
5. **Extensão do arquivo:** se não for `.nc`, inclua o dialeto em
   `post_profiles.file_extension()`.

---

## 4. Caso B — linguagem própria (motor novo)

Exemplos: Heidenhain Klartext (já feito), Siemens nativo (`CYCLE81…`).

Siga o modelo de `fcam/post_heidenhain.py`:

1. Crie `fcam/post_<nome>.py` com quatro funções:
   - `<nome>_gcode(operation, *, program_number, comment, wcs, unit, safe_z, strict_links, name=None)`
   - `<nome>_program(operations_list, *, job, ...)`
   - `write_<nome>_gcode(operation, path, **kw)`
   - `write_<nome>_program(ops, path, **kw)`
2. Pegue a seção validada de cada operação com
   `post._operation_section(op, idx, ...)` e **traduza** as linhas ISO internas.
   O conjunto de linhas é pequeno:
   - `G00`/`G01 X Y Z F`
   - `G02`/`G03 X Y Z I J F`, com I/J relativos ao ponto inicial; `G18`/`G19` vêm como prefixo
   - `G04 P<ms>`
   - `G41`/`G42 Dnn` e `G40`
   - `Tnn M06`, `G43 Hnn`, `S.. M03/M04`
   - `M08`/`M09`/`M05`
   - WCS
   - comentários `( )`
3. **Ciclos de furação:** em `_drill_cycle_lines()`, crie um ramo para o
   dialeto que emita linhas marcadas com `@HH ` (bloco pronto) ou `@HHC `
   (continuação sem número de bloco). O tradutor as copia sem alterar.
   Use o mesmo prefixo, ou crie o seu.
4. Linha que o tradutor não conhece → `PostError` (nunca descarte em silêncio).
5. Ligue o motor em `post.py`. Nos quatro pontos de entrada
   (`fanuc_gcode`, `write_gcode`, `fanuc_program`, `write_program`), siga o padrão:
   ```python
   if _profile.get("engine") == "<nome>":
       from . import post_<nome>
       return post_<nome>.<nome>_gcode(operation, ...)
   ```
6. Perfil com `"engine": "<nome>"` e `"dialect": "<nome>"`.

---

## 5. Perfis do usuário (sem programar)

Pela tela **Pós-processadores**, o usuário duplica um perfil e personaliza:

- nome, fabricante, máquina e comando;
- linhas extras no cabeçalho e antes do fim;
- retorno `G91 G28 Z0` ligado ou desligado;
- código de fim;
- numeração `N` e incremento;
- roscamento rígido ou flutuante.

Os perfis ficam salvos em `<dados do usuário FreeCAD>/Fcam/post_profiles.json`.
Para testar, a variável `FCAM_USER_DIR` troca a pasta. Cada perfil tem
`id: "user_<n>"`, `base: <id embutido>` e `options` (chaves de
`OPTION_DEFAULTS`). Para criar uma opção nova:

1. Acrescente a chave e o valor padrão em `OPTION_DEFAULTS`.
2. Aplique a opção em `_finish_iso()` (e no motor próprio, se fizer sentido).
3. Coloque o campo na tela, em `PostManagerDialog`.

---

## 6. Testes obrigatórios

1. **Unitários**, em `tests/test_post_dialects.py`, sem documento do FreeCAD:
   - `_drill_cycle_lines(..., profile=pp.get_profile("meu_id"))`: ciclos;
   - `_finish_iso(linhas, perfil)`: cabeçalho, troca, WCS e fim;
   - motor próprio: alimente o tradutor com linhas ISO e confira os blocos.
2. **Suítes completas** (comandos no README / `docs/WINDOWS.md`): núcleo,
   `ui_smoke` e e2e. Nunca rode duas instâncias do FreeCAD ao mesmo tempo.
3. **Na máquina:** o primeiro programa de cada perfil vai para o simulador do
   comando ou roda em vazio, com a ferramenta afastada. Peça para o operador um
   programa que já roda na máquina e compare:
   - cabeçalho;
   - troca de ferramenta;
   - fim do programa;
   - um ciclo de furação.

---

## 7. Referências

Manuais em `docs/` (não versionados): Heidenhain TNC 640 (Klartext e ISO),
Mitsubishi M800/M80, Mazak Mazatrol Matrix (EIA/ISO e Mazatrol), Siemens
840D/828D (ISO Milling e ISO Turning) e Fanuc Manual Guide i.

Para consultar, converta em texto e procure o código do ciclo:

```bash
pdftotext -layout docs/<manual>.pdf /tmp/manual.txt && grep -n "G84" /tmp/manual.txt
```

Ainda falta:

- **Okuma:** manual de programação OSP. O perfil atual é rascunho.
- **Heidenhain:** manual de **ciclos** do TNC 640, para confirmar os
  parâmetros Q dos ciclos 201, 202, 203 e 207.
- **Siemens nativo:** manual de ciclos Sinumerik (`CYCLE81…CYCLE84`), para
  criar um motor próprio.

Registre no campo `source` do perfil o manual e o capítulo de cada regra.

# FCam no Windows — checklist de adaptação

O desenvolvimento principal é no Ubuntu (FreeCAD snap). O workbench é Python puro
sobre a API do FreeCAD (Part/OCCT, Qt, Coin), usa `pathlib`/`tempfile` e abre
arquivos com `encoding` explícito, então deve funcionar no Windows. Nunca foi
testado lá; estes são os pontos a conferir.

## 1. Instalação
- Copiar (ou clonar) a pasta do repositório para a pasta `Mod` do usuário do FreeCAD.
  O caminho base aparece no console Python do FreeCAD com `App.getUserAppDataDir()`;
  a pasta `Mod` fica dentro dele. Nome da pasta: `Fcam2`.
- Reiniciar o FreeCAD e escolher a bancada FCam.

## 2. Diagnóstico (primeiro passo)
- Rodar **FCam → Diagnóstico** (ou Preferências → FCam → botão de diagnóstico).
- Ele grava `fcam_diagnostico.txt` em `App.getUserAppDataDir()` com OK / FALHOU / AVISO
  para versões, módulos (`area.Adaptive2d`), booleanas, sólidos da ferramenta,
  preferências e itens da interface (Tasks, overlay, menu de contexto, seleção, Std_Measure).
- Corrigir só o que aparecer como FALHOU/AVISO.

## 3. Pontos conhecidos
- **`reload_fcam.py`** (macro "recarrega"): tem caminho fixo do Linux
  (`/home/rafa/My_apps/Fcam2`). Trocar pelo caminho do Windows ou derivar do
  próprio arquivo (`Path(__file__)`).
- **OpenCamLib (3D)**: `fcam/mill3d/base.py` testa a biblioteca em subprocesso usando
  `python3`/`/usr/bin/python3`/`sys.executable`. No Windows `python3` pode não existir
  (ou ser o atalho da Microsoft Store) e `sys.executable` pode ser o `FreeCAD.exe`.
  Se falhar, a OCL é só desligada (há fallback), mas vale ajustar a busca do executável.
- **Interface**: overlay do painel de Relatório (ribbon.py, poll de tarefas), eventos
  Coin do mouse (Verificar posição, escolha de ponto no 3D) — devem funcionar igual,
  conferir na prática.

## 4. Testes
Os comandos de teste usam `freecad.cmd` (snap). No Windows o equivalente é o
`FreeCADCmd.exe` da instalação, por exemplo:

```
set FCAM_ROOT=<pasta do repositório>
"C:\Program Files\FreeCAD 1.1\bin\FreeCADCmd.exe" -c "import sys; sys.path.insert(0, r'<pasta do repositório>'); exec(open(r'<pasta do repositório>\tests\run_all.py', encoding='utf-8').read())"
```

- Core: `tests/run_all.py` (esperado: todos OK).
- Interface: `tests/ui_smoke.py` com `QT_QPA_PLATFORM=offscreen` (esperado: `UI EDITORS OK`).
- Rodar um FreeCAD de teste por vez.

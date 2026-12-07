# AERO

Ferramentas offline e receive-only de análise de vídeo/rede, simulação didática e visão computacional local para AERO/T6. A implementação de referência para voos nesta fase é exclusivamente simulada. O AERO Control Center não abre câmera ao vivo, não usa rede e não aciona motores físicos.

## Control Center Linux/Windows

Requer Python 3.10+ com Tkinter instalado pelo sistema e dependências de `requirements.txt`. No Linux Debian/Ubuntu, instale o pacote Tk do Python pelo gerenciador da distribuição se necessário. Não é preciso baixar modelo para abrir a UI: sem os arquivos de modelo ela mantém câmeras sintéticas e informa que YOLOX está indisponível.

```sh
python -m venv .aero-venv
. .aero-venv/bin/activate
python -m pip install -r requirements.txt
python aero_control_center.py
```

No Windows PowerShell use `py -3 -m venv .aero-venv`, `.\.aero-venv\Scripts\python.exe -m pip install -r requirements.txt` e `.\.aero-venv\Scripts\python.exe aero_control_center.py`. O fluxo experimental de ingestão recebe arquivos gravados, não abre câmera/dispositivo. A UI separa dados sintéticos de vídeo selecionado.

O ambiente 3D aceita clique para inserir waypoint, rolagem para zoom e arraste com botão direito para rotação e inclinação. O editor permite alterar, excluir e reordenar pontos; alterações invalidam o plano anterior. A aba Gráficos mostra altitude, velocidade, bateria, erro espacial em relação ao plano e confiança visual. “Executar SIM”, “Assistência” e “Emergência SIM” atuam somente no simulador. “Configurar SIM” ajusta vento, rajadas, sensores, obstáculos, latência, perda/falha de comunicação e gravação; aplicar reinicia apenas a simulação local.

Gravações sintéticas usam 640×360 e 24 FPS por padrão, configuráveis no painel. Cada MP4 tem um `.telemetry.json` com timestamps e telemetria por quadro. Arquivos locais podem ser reproduzidos com pausa e busca; vídeos sem manifesto são identificados como sem telemetria. Gravações, screenshots e histórico são escritos em `resultados/`, ignorado pelo Git. Exportações de missão são JSON.

Em janelas menores, a coluna direita possui rolagem. Para medir taxa real de quadros, CPU e RAM de uma gravação local no Linux/X11, use `DISPLAY=:1 python aero_ui_benchmark.py --duration 6 --fps 30 --width 1280 --height 720`. O FPS do arquivo MP4 é nominal; consulte `observed_fps` e os intervalos dos timestamps no relatório JSON para a cadência observada.

## Visão, modelos e dados

YOLOX local é opcional, CPU-only e gratuito. Obtenha explicitamente com `python baixar_modelo_objetos.py`; o download valida SHA-256 e armazena pesos locais não versionados. Veja licenças e limitações em [MODELOS.md](MODELOS.md). A odometria monocular em `aero_visual_odometry.py` estima movimento relativo/direção, não posição absoluta ou escala métrica. Procedência e licença do vídeo TUM usado nesta sessão estão em [DATASETS.md](DATASETS.md). As avaliações quantitativas estão em [VO_EVALUATION.md](VO_EVALUATION.md) e [DETECTION_EVALUATION.md](DETECTION_EVALUATION.md). O detector é executado em uma thread de CPU separada, com descarte de quadros obsoletos.

O código `studio_visao.py` mantém a estabilização óptica existente; reconstrução estéreo experimental segue em `aero_recon.py` e exige calibração/matrizes fornecidas. Nenhum desses recursos estabelece segurança física.

## Simulação

`aero_voo.py` contém o modelo didático anterior. O modelo novo tem 6DoF e oito estilos cinematográficos. A Fase 03 inclui PID adaptativo experimental para manutenção de posição, retorno, pouso e parada de emergência simulados. O teste de estresse reproduzível é `python aero_stress.py --count 300 --seed 20261207`. Aproximações, resultados e pendências estão em [PROJECT_STATE.md](PROJECT_STATE.md). Não interprete unidades ou telemetria simuladas como medições físicas.

## Rede Windows

`diagnosticar_rede_windows.ps1` é somente leitura. `restaurar_rede_windows.ps1` exige um snapshot explícito, delegando ao restaurador existente `rede_aero.ps1`. Os scripts não são executados automaticamente. Não rode `rede_aero.ps1 -Modo Aplicar` sem revisar o snapshot e confirmar os parâmetros para aquela máquina. O problema histórico de internet ainda requer logs do Windows para identificar causa.

## Testes e validação de campo

```sh
python -m unittest discover -v
```

`test_capturar.ps1` é exclusivo Windows. Teste futuro passivo de câmera/rede e critérios de aprovação estão em [PLANO_TESTE_CAMPO.md](PLANO_TESTE_CAMPO.md). Nesta fase não se conecta ao drone nem se habilitam motores.

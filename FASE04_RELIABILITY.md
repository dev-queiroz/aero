# AERO — Fase 04: integração e confiabilidade

Base de trabalho: commit `e32478f8d9c0fd18ed4246495320575688811ee7`. Resultados desta fase são de Linux, OpenCV, dados locais ou simulação; não constituem evidência de voo.

## Colisões reproduzidas

A análise do relatório da Fase 03 reproduziu as 13 interseções virtuais. Todas ocorriam porque o gerador colocava uma esfera de raio 0,45 m em posições aleatórias, inclusive sobre trajetórias cinematográficas. Os índices e sementes originais foram: 8/553029816, 23/435261288, 28/665369319, 34/271666167, 62/1489767991, 84/1920371353, 131/396210403, 151/1543599204, 169/36701110, 210/428079410, 222/1140986342, 237/1161867728 e 274/354815562. O simulador marcava e encerrava colisões; não existia replanejamento em torno de obstáculos.

A simulação agora usa a massa informada para o T6 (0,113 kg). O arrasto translacional padrão foi reduzido de 0,18 para 0,018 N·s/m para preservar a ordem do amortecimento anterior com a nova massa; isso é uma hipótese de engenharia, não uma medição. Inércia diagonal (0,025/0,025/0,045 kg·m²), arrasto angular, limites de força/torque, vento e bateria continuam estimativas. Não há modelo validado de rotores, empuxo, contato ou dinâmica do T6.

Com essa configuração revisada, três lotes independentes de 300 missões, com `dt=0,02 s`, rajadas, vento, ruído, deriva, latência, perda de pacotes, falha de comunicação e obstáculos, produziram:

| Semente do lote | Completas | Colisões em interseções nominais | Colisões inesperadas | Falhas de comunicação observadas | Pousos simulados controlados | Incompletas | Parede |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 20261207 | 266 | 12 | 0 | 22 | 22 | 0 | 3,95 s |
| 42 | 257 | 21 | 0 | 22 | 22 | 0 | 3,99 s |
| 20261208 | 255 | 24 | 0 | 21 | 21 | 0 | 4,28 s |

As 23 falhas de link configuradas em cada lote não significam que 23 foram atingidas: 1, 1 e 2 missões, respectivamente, terminaram antes do instante de falha. Cada colisão observada teve caminho sem obstáculo que atravessava a esfera configurada. As sementes e configurações completas por execução ficam nos JSONs locais ignorados em `resultados/control-center/phase4-stress-*.json`; recrie os lotes com `./.aero-venv/bin/python aero_stress.py --count 300 --seed <semente> --output <arquivo.json>`.

Doze dos 13 eventos originais se repetiram no lote 20261207; o evento do índice 131/396210403 deixou de ocorrer com a massa/arrasto padrão revisados. Os demais seguem como cenários de colisão esperada, porque o planejador não evita obstáculos. Isto corrige a classificação e a reprodução da causa; não afirma que colisões de rota foram eliminadas.

## Resposta simulada a falha de comunicação

Antes desta fase, o simulador cortava os comandos e abortava a missão, mas deixava o veículo cair sob gravidade. Agora a perda persistente de link trava os comandos recebidos, escolhe uma coluna de pouso fora dos obstáculos, desloca-se lateralmente quando necessário e só então executa uma descida limitada. A velocidade vertical de contato é registrada antes do limitador de solo para não transformar uma queda rápida em pouso seguro por artefato numérico.

Nos três lotes, 65 falhas foram efetivamente observadas (22 + 22 + 21); todas tiveram pouso controlado segundo o critério sintético de velocidade vertical ≤0,35 m/s e nenhuma colisão durante o failsafe. A lógica é um controlador idealizado do próprio simulador, não um failsafe do T6 e não foi validada em voo.

## Fontes de vídeo e visão

- O Control Center mantém o modo sintético e agora lê vídeos locais e JPEGs da pasta extraída do AERO Studio/PCAP com timestamps relativos, sem enviar pacotes.
- Webcam local abre somente após o operador informar um índice OpenCV. Leitura e recepção usam worker separado e fila de um quadro mais recente. Testes usam uma fonte falsa; nenhuma webcam real foi aberta nesta sessão.
- No Windows, o adaptador T6 reutiliza `aero_studio.Source.live` e sua verificação `guard_live`. A UI exige uma sessão existente e confirmação, pede apenas vídeo por UDP/8080 e oferece troca entre os dois perfis já usados pelo Studio. Vídeo real é rotulado `T6_VIDEO`, não recebe telemetria sintética e não possui caminho de comando de voo. Iniciar a rota exige Windows, sessão supervisionada e regras existentes; nada foi conectado no Linux.
- O replay PCAP foi exercitado com dois JPEGs e manifestos sintéticos de teste. O fluxo de rede real e a interoperabilidade ao vivo da nova UI continuam sem teste nesta bancada.
- O assistente OpenCV gera um tabuleiro SVG A4, avalia cantos/cobertura/nitidez, calcula erro de reprojeção e persiste parâmetros por câmera. Cinco testes passaram com dados sintéticos. Não há calibração de câmera física; escala de cena monocular e posição absoluta continuam desconhecidas.

## Segurança Windows

`assistente_bancada_windows.ps1` reúne inventário passivo de adaptadores/câmeras, diagnóstico de rede sem sondagem externa, abertura de captura gravada e coleta de evidências sem sobrescrever uma pasta preenchida. Testes estáticos verificam que seu código executável não contém comandos de alteração de interface, rota, DNS ou firewall nem inicia modo ao vivo. `pwsh`/Windows não estão instalados nesta bancada; validação PowerShell e integração ao vivo continuam pendentes. Nenhum script de rede foi executado e nenhuma configuração do host foi alterada.

## Regressão e desempenho

A suíte completa passou após as mudanças (número e comando registrados em `PROJECT_STATE.md`). A UI Tk/X11 foi capturada em [phase4-control-center.png](resultados/control-center/phase4-control-center.png), 1540×970. O benchmark X11 simulado de 4 s a 640×360 e 24 FPS solicitados mediu 21,19 FPS observados, intervalo mediano 45,16 ms, p95 52,50 ms, 0 descartes, CPU 68,2% de um núcleo, RSS amostrado máximo 264,4 MB e pico inicial do processo 947,5 MB. O fluxo continua sem 24 FPS sustentados nesse perfil; valores dependem desta máquina e não são embarcados.

## Segurança e limites

Nenhuma hélice, motor, transmissor de voo ou conexão física foi habilitada. O Control Center não alterou rede. Nenhuma compra ou serviço pago foi usado. Obstáculos continuam sem rota de desvio; falha de comunicação/failsafe e massa/arrasto ainda são somente simulações. O adaptador ao vivo, webcam, calibração física, perfil Windows, análise de protocolo 8090 em captura presente e diagnóstico de rede histórica exigem arquivos ou equipamento Windows/T6 indisponíveis aqui.

# Fase 07 — Estabilização do vídeo real T6

Data da bancada: 2026-12-07. Base: `ae56d56`. Ensaios somente de vídeo; quatro hélices removidas. O canal de voo permaneceu bloqueado. Ethernet do Linux, firewall e firmware não foram alterados.

## Diagnóstico e correções

- A origem da interrupção após reiniciar o relay foi localizada no Android: `DatagramSocket.send()` tentou realizar bind implícito após a associação do socket à rede Wi-Fi e registrou `SocketException: already bound` ao enviar `Bv`. O auxiliar também podia reutilizar uma `BridgeActivity` antiga ao iniciar outra sessão.
- O socket agora recebe bind local explícito em porta efêmera antes de `Network.bindSocket()`. A nova sessão aplica `am force-stop` somente ao app auxiliar AERO antes de configurar o ADB reverse; não toca no app do fabricante, Wi-Fi global ou rotas do aparelho.
- O Android registra contadores agregados de datagramas/bytes, tamanho máximo e tempo máximo de encaminhamento por janela de 5 s. O Linux conta bytes TCP, datagramas/bytes UDP reconstituídos, quadros JPEG válidos/inválidos e substituições na fila latest-frame. Imagens não são escritas no log.
- O Control Center agora consulta e desenha a câmera em loop Tk leve separado do ciclo de telemetria/cena de 80 ms. A fila continua limitada ao quadro mais recente. A alteração evita que o redesenho do cockpit imponha o limite de 12,5 atualizações/s ao vídeo.

## Resultados físicos observados

- Câmera 240×320 (matriz OpenCV H×W 320×240): **918 quadros em 60,03 s = 15,29 FPS**; P95 entre chegadas 119,7 ms. Sem JPEG inválido e sem acúmulo visível. A cadência é compatível com a referência anterior de aproximadamente 15 FPS, com jitter medido.
- Câmera 640×480 (H×W 480×640): **1.326 quadros em 60,01 s = 22,10 FPS**; P95 entre chegadas 58,6 ms, próxima da referência anterior de aproximadamente 22 FPS.
- Na janela principal, os totais cumulativos de UDP observados no Android e no Linux diferiram por no máximo um datagrama durante a leitura simultânea (9.071 vs. 9.070); esse datagrama estava em trânsito entre snapshots. Nenhum quadro JPEG foi rejeitado. Maior datagrama observado: 1.480 bytes. O máximo medido para encaminhar um datagrama por TCP foi 4 ms. Isso localiza o problema reproduzido no ciclo de bind/reconexão Android, e não numa fila crescente ou fragmentador TCP/Linux.
- **10/10 trocas consecutivas** foram aprovadas somente após receber uma imagem com a dimensão oposta esperada. Recuperação: **0,53–0,83 s**. Um ensaio rápido inicial consumiu quadros ainda na fila e foi descartado como evidência; o ensaio válido drenou a fila e exigiu a resolução-alvo.
- Control Center real: **243 atualizações de quadro**, janela de aproximadamente 13 s; gravação pela própria estação: **133 quadros**, 640×480, média codificada **18,8 FPS** em 7,07 s, arquivo MP4V de 1.939.420 bytes, 133 quadros correspondentes no sidecar e fonte `T6_ANDROID_USB`. Releitura do MP4 decodificou os 133 quadros. A fonte reportou 22,23 FPS e gap P95 54,9 ms nesse ensaio. A janela teve cerca de 10 atualizações/s do ciclo pesado de telemetria; a câmera é renderizada pelo timer separado.
- Gravador de ponte direta adicional: **223 quadros recebidos** em 10 s, MP4 640×480/20 FPS com 223 quadros decodificados e nenhum descarte no worker. Esse arquivo é uma evidência local, não foi incluído no Git.
- Reconexão após encerrar a sessão, relançar o app e reabrir o ADB reverse foi exercitada pela gravação integrada e pelas 10 mudanças. O app termina com `Bw`, fecha sockets e remove o reverse; na sessão seguinte obtém o primeiro quadro novamente.
- A repetição pós-correção das duas janelas longas foi abortada ao o proprietário informar que a bateria estava descarregando. No encerramento não havia serviço AERO ativo nem ADB reverse; o Android já não apresentava rota para `192.168.4.153`. Não foram feitas novas solicitações ao T6 depois desse aviso. As janelas 60 s acima são do primeiro relay instrumentado; a build com bind explícito foi validada depois por 10 alternâncias e pela integração/MP4 do Control Center.

## Visão em imagens reais e limites

As capturas disponíveis não são adequadas para medir qualidade perceptiva: quadro principal analisado tinha luminância média **6,75/255**, desvio padrão 8,10 e **0 keypoints ORB**; dois quadros reais da câmera inferior tinham médias 1,29/0,81, desvios 0,86/0,72 e 0 keypoints ORB. Portanto, NanoDet CPU foi executado no quadro principal apenas como verificação de caminho (31,69 ms, 0 detecções), e não como avaliação de precisão/recall. Lucas–Kanade sobre o par inferior teve 300 pontos propostos, 0 inliers, confiança 0 e estimativa rejeitada. O detector ArUco/AprilTag estava disponível, mas encontrou 0 marcadores porque não havia fiducial visível. Não se infere movimento, escala, altitude, distância ou qualidade física a partir desses quadros. Nova validação perceptiva depende de iluminação adequada, textura visível e marcador físico conhecido no campo de visão.

## Evidências locais ignoradas pelo Git

- `resultados/studio/t6-video-stability.jsonl`: stream por 120 s e contadores de chegada Linux.
- `resultados/studio/t6-camera-switches.jsonl`: solicitações e respostas das trocas.
- `resultados/studio/t6-recording.jsonl` e `t6-real-bridge-recording.mp4`/sidecar: gravação via fonte direta.
- `resultados/studio/control-center-live.jsonl` e `resultados/control-center/replay-1796683039542627952.mp4`/sidecar + diretório `_frames`: execução/MP4 da interface integrada.
- Logs `AERO-VIDEO-BRIDGE` do Android: contadores da janela UDP e encaminhamento.

Os arquivos de mídia não são versionados para evitar publicar imagens físicas do ambiente. O relatório e os códigos de teste estão no Git.

## Limitações e fila

1. Repetir visão computacional com cena bem iluminada e com textura; incluir um ArUco/AprilTag impresso de dimensão medida. As imagens atuais permitem apenas validar rejeição de baixa confiança.
2. Medir registro simultâneo dos timestamps de captura do T6 e recepção fim a fim; o firmware/protocolo observado não forneceu timestamp de captura confiável. As latências reportadas aqui são intervalos de chegada e tempo de encaminhamento, não latência óptica fim a fim.
3. Identificar fisicamente qual resolução corresponde a cada lente; “principal/inferior” segue a atribuição operacional da bancada, baseada na seleção observada, ainda sem validação visual sob boa iluminação.
4. A ponte continua restrita a vídeo; nenhuma conexão ou ensaio de controle de voo foi realizado.

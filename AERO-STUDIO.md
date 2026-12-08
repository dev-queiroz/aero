# AERO Studio

O Studio abre no Windows com `AERO-Studio.cmd`. **Abrir captura** aceita uma pasta `bancada\recepcao` com `quadros.csv` e as pastas de JPEG do AERO. A janela trabalha com o quadro mais recente para evitar acumular atraso. Os indicadores são resolução decodificada, FPS recebido e p95 do intervalo entre quadros. Fotos e MP4 são salvos em `resultados/studio/`.

## Ao vivo

Com o T6 fixo na bancada, quatro hélices removidas, supervisão presencial e WiFi_CAM fechado, execute a partir da pasta do projeto:

```powershell
.\AERO-Studio.cmd -AoVivo -SemHelices
```

O Windows pede elevação para criar regras temporárias. O lançador confirma AX201, SSID, BSSID, IP de origem, rota direta e as regras efetivas antes do envio. Bloqueia TCP e UDP exceto 8080 para o T6 durante o uso. **Iniciar vídeo** envia `Bv` e abre uma janela de até 90 s. A reconexão opcional só tenta uma vez após interrupção de um fluxo já estabelecido. A seleção usa `By` com confirmação pela resolução e intervalo mínimo entre solicitações. O Studio não contém emissor de comandos de voo. **Parar** fecha o receptor e a gravação; desligue fisicamente o T6 se ele continuar transmitindo. As regras temporárias são removidas ao fechar o Studio.

## Lentes, gravação e visão

- **Identificação física:** cubra uma lente por vez sem mover o T6 e observe qual fonte muda. Escolha *Frontal* ou *Inferior* e clique **Identificar lente atual**. O mapeamento é salvo em `studio-lentes.json`, com o nome escolhido pelo operador. As resoluções observadas nesta unidade foram 640×480 e 240×320.
- **Foto / MP4:** a saída usa a imagem exibida, incluindo efeitos selecionados. O MP4 usa MP4V a 20 quadros/s e ajusta a sequência ao tempo dos quadros recebidos. Se a resolução muda ou a recepção sofre uma interrupção longa, o arquivo é fechado. Comece outro MP4 para a fonte seguinte.
- **YOLO local:** YOLOX-Tiny ONNX com OpenCV DNN, classe e confiança. O processamento roda em segundo plano e os IDs são atribuídos pela sobreposição entre detecções sucessivas da mesma classe. IDs podem trocar depois de oclusão ou cruzamento. Nenhum dado de imagem é enviado a serviços externos.
- **Estabilizar:** suavização de movimento em imagem com fluxo óptico e transformação afim, sem atuar no drone. O resultado depende de iluminação e pontos rastreáveis.

## Evidência

O modelo vem da distribuição oficial YOLOX, SHA-256 `427cc366d34e27ff7a03e2899b5e3671425c262ea2291f88bb942bc1cc70b0f7`. OpenCV 5.1.0.95 e NumPy 2.5.5 foram instalados no ambiente AERO existente. O Studio foi exercitado com JPEGs reais gravados do T6 em 640×480. A interface processou os quadros, gravou e reabriu MP4 e salvou foto. Detecção e rastreamento foram verificados também em imagens de referência. A primeira sessão ao vivo da interface e o mapeamento físico das lentes seguem sem validação. [YOLOX](https://github.com/Megvii-BaseDetection/YOLOX/releases/tag/0.1.1rc0) · [Evidências de validação](resultados/studio-validacao/)

## Control Center: fontes integradas

O Control Center aceita vídeo local, uma pasta extraída pelo caminho PCAP do Studio (`quadros.csv` e JPEGs), uma webcam local escolhida pelo índice, a câmera sintética e, no Windows, o receptor ao vivo do Studio. Replay de PCAP mantém os timestamps relativos e não envia pacotes. Webcam e vídeo T6 usam uma fila de quadro mais recente em worker separado. O processamento é local; vídeo recebido não cria telemetria física.

Para integrar o receptor ao vivo, inicie a sessão supervisionada pelo procedimento acima. No Studio, use **Parar** para fechar o receptor do Studio, mantendo a janela e o launcher da sessão abertos para conservar a guarda ativa. No Control Center, selecione o JSON `sessao-*.json` em `resultados/studio/` e confirme a solicitação. O Control Center reutiliza `Source.live` e `guard_live`: `Bv` inicia o serviço e `By` pode trocar o perfil validado de câmera, ambos em UDP/8080. As regras da sessão bloqueiam UDP/8090 e TCP para o endereço do T6. Não há interface ou adaptador de comando de voo no Control Center. Fechar o Studio encerra a sessão e retira suas regras temporárias; encerre também o receptor do Control Center antes disso.

Esta ponte foi testada por importação, contratos de fila, validação da sessão e recusa no Linux. Não foi testada em Windows, AX201 ou T6 nesta bancada; a validade das regras de sessão ao iniciar uma segunda aplicação não foi confirmada em campo. Não inicie duas recepções simultâneas.

### Android por ADB USB no Linux

O Control Center oferece **Vídeo real T6 via Android USB · UDP 8080**. Conecte o Android ao Wi-Fi do T6, mantenha o USB ADB autorizado e confirme a remoção das quatro hélices. O auxiliar (`lab-usb`) liga o socket UDP exclusivamente à rede Wi-Fi com rota para o T6; `adb reverse` leva o relay TCP ao listener Linux em `127.0.0.1`. O stream preserva cada datagrama UDP e somente aceita `Bv`, `By`, `Bw` para T6:8080 e quadros recebidos de T6:8080. O processo não altera a rota global do Android ou as interfaces do Linux. UDP/8090 e comandos de voo não existem no relay.

Na validação em 2026-12-07, o Linux recebeu quadros reais de **640×480** e **240×320** (quadro OpenCV do segundo perfil tem forma H×W=320×240). O Control Center alternou o perfil ao enviar `By` e gravou MP4 decodificável com manifesto `T6_ANDROID_USB` (10 quadros, 240×320, 5,24 FPS nominais na breve janela após troca; há também uma gravação anterior de 22 quadros a 15 FPS). A taxa da rajada direta variou e a recepção parou após a troca; vídeo contínuo sustentado não foi confirmado. Não há timestamp de captura na fonte, então latência fim a fim não foi medida. YOLOX CPU carregou e não marcou objetos no quadro testado (88,3 ms; sem rótulos não há métrica de precisão); fluxo óptico/odometria rejeitaram o par real por baixa textura. Ver as evidências locais ignoradas pelo Git em `resultados/t6-real/` e `resultados/control-center/`.

Para parar, feche o Control Center ou pressione o botão **Parar relay** no auxiliar. O host envia `Bw`, solicita a parada do serviço e remove somente seu mapeamento ADB reverse. Se a inicialização falhar, feche e reinicie a fonte pelo Control Center; não use captura de tela como substituto de vídeo bruto. Vídeo real não fornece telemetria de voo nem escala métrica, e testes de deslocamento manual conhecido / identificação física das lentes ainda estão pendentes.

### Revalidação física Linux — 2026-12-08

Na bancada USB/ADB autorizada, o relay recebeu quadros por 60 s em cada perfil: 640×480 **1.327 quadros/22,09 FPS, gap P95 49,95 ms**; 240×320 **914 quadros/15,21 FPS, gap P95 110,8 ms**. Dez mudanças de perfil seguidas foram confirmadas pela resolução nova em 0,542–0,900 s. Foram gravados dois MP4 temporizados por chegada, ambos reabertos com sucesso (1.201 quadros/60,05 s cada). Contadores JPEG inválido: zero; contador da fila latest-frame: 11 no ensaio conjunto; perdas UDP e latência de captura não são mensuráveis com o protocolo validado até agora. Nenhum motor foi acionado. Os números, a análise perceptiva e a limitação de identificação das lentes estão em [FASE07_VIDEO_REAL.md](FASE07_VIDEO_REAL.md).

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

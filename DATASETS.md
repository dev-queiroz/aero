# Dados de referência e licenças

## TUM RGB-D Freiburg1 XYZ

Esta sessão processou somente o vídeo RGB público `rgbd_dataset_freiburg1_xyz-rgb.avi` e consultou o arquivo de ground truth disponibilizado pela TUM. Os dois arquivos foram armazenados em `resultados/datasets/tum-freiburg1-xyz/`, diretório ignorado pelo Git. O clipe declara 798 quadros, 640×480 a 30 FPS; os 798 foram decodificados.

A TUM identifica o conjunto RGB-D como CC BY 4.0 (salvo subconjuntos com indicação própria). Ao redistribuir dados, respeite a licença e atribua: “Sturm et al., A Benchmark for the Evaluation of RGB-D SLAM Systems, IROS 2012, TUM RGB-D dataset”. Esta sessão não redistribui os arquivos. Confira os termos e os formatos no site oficial antes de reutilização.

- Dados e termos: https://cvg.cit.tum.de/data/datasets/rgbd-dataset
- Download do vídeo: https://cvg.cit.tum.de/rgbd/dataset/freiburg1/rgbd_dataset_freiburg1_xyz-rgb.avi
- Formatos e calibração: https://cvg.cit.tum.de/data/datasets/rgbd-dataset/file_formats
- SHA-256 do vídeo usado: `1820b52939af2a2e7afdf78f6398cfbc7816399c8809b3836a9ba8da9bef8022`
- SHA-256 do ground truth: `aac0319a6ef4e1cdf61e779d2152b95aa7e9f7b1749d6d18717b43ddabffede2`

### Resultado exploratório, sem avaliação de precisão

No vídeo RGB, fluxo óptico foi amostrado a cada 10 quadros e teve confiança mediana 0,190 (escala interna 0–1). ORB + correspondência + RANSAC/recoverPose forneceu 75 pares válidos de 79 amostrados. O estimador reporta apenas movimento relativo/direção: a câmera monocular não estabelece escala métrica nem posição absoluta. Não foi feita associação temporal rigorosa entre o AVI e ground truth, nem avaliação de erro de trajetória; portanto esses números medem somente execução e rejeição/aceitação do pipeline.

## Imagens para detecção

Não foi baixado conjunto de imagens rotuladas para avaliação do detector. COCO class names acompanham o modelo OpenCV Zoo; a licença dos nomes não concede direitos sobre imagens. Open Images V6 declara CC BY 4.0 para anotações, mas cada imagem pode ter licença e atribuição próprias. Verifique cada imagem antes de obtê-la ou reutilizá-la.

## Fase 06 — detecção Open Images V7

A amostra e os hashes/atribuições por imagem estão descritos em [`DETECTION_EVALUATION.md`](DETECTION_EVALUATION.md); os arquivos continuam locais e ignorados. O manifesto congelado usa 20 imagens de validação, quatro classes e 25 caixas. A origem lista CC BY 2.0 para imagens e CC BY 4.0 para anotações, mas adverte que é preciso conferir o status individual. O conjunto Open Images V6 continua como referência histórica neste documento; a avaliação da Fase 06 usa V7.

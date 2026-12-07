# Avaliação local do detector (Fase 03)

## Amostra e direitos

Foram usadas 20 imagens do conjunto de **validação** Open Images V7: cinco selecionadas
para cada uma das classes `person`, `car`, `dog` e `cat`, totalizando 25 caixas
avaliadas. A ordenação é SHA-256 do ID da imagem. A amostra é pequena e composta por
classes escolhidas; não representa a precisão do modelo em todas as 80 classes COCO
nem em vídeo aéreo. O manifesto [aero_detection_sample.json](aero_detection_sample.json)
fixa IDs, SHA-256 de cada imagem, autor, URL original, URL de origem e caixas anotadas.

Os metadados oficiais listam **CC BY 2.0** para cada imagem escolhida, e as respectivas
páginas Flickr originais exibiam essa mesma licença na verificação desta sessão. Foram
descartadas páginas indisponíveis e uma cuja licença atual divergia do CSV oficial.
As anotações são **CC BY 4.0** (Google LLC). O site oficial alerta que não garante a
licença real de cada foto; os direitos podem mudar. As imagens ficam apenas no
diretório local ignorado pelo Git e não são redistribuídas. O manifesto conserva
atribuição e origem para nova auditoria.

- Descrição, licenças e ressalva do Open Images: https://storage.googleapis.com/openimages/web/factsfigures_v7.html
- Arquivos oficiais de validação, caixas e classes: https://storage.googleapis.com/openimages/web/download_v7.html
- Hospedagem CVDF das imagens: https://github.com/cvdfoundation/open-images-dataset

As caixas Open Images usam coordenadas normalizadas. A avaliação usa quatro nomes COCO
correspondentes diretamente a `Person`, `Car`, `Dog` e `Cat`; caixas de grupo e
representações gráficas (`IsGroupOf`/`IsDepiction`) não foram incluídas. Predições de
outras classes são ignoradas. Outras categorias não são avaliadas nem tratadas como
negativas, e caixas ignoradas podem contribuir para aparentes falsos positivos.

## Reprodução

Com o modelo local já baixado por `baixar_modelo_objetos.py`:

```sh
.aero-venv/bin/python aero_detection_dataset.py \
  --fixed-manifest aero_detection_sample.json \
  --output-dir resultados/datasets/openimages-v7-detector
.aero-venv/bin/python aero_detection_eval.py \
  --manifest aero_detection_sample.json \
  --image-root resultados/datasets/openimages-v7-detector \
  --output resultados/datasets/openimages-v7-detector/report.json
```

`aero_detection_dataset.py --per-class 5` refaz a seleção inicial a partir dos três
CSV oficiais; `--fixed-manifest` é a forma de reproduzir a amostra congelada. Os
arquivos de imagem e o relatório de execução ficam em `resultados/`, ignorado pelo
Git. O avaliador verifica SHA-256 dos pixels antes de medir.

## Métricas e resultado observado

Uma predição conta como verdadeiro positivo se tiver a mesma classe e IoU ≥ 0,5 com
uma caixa de referência ainda não correspondida. Cada caixa pode produzir no máximo
um acerto. Predições extras contam como falsos positivos e caixas sem correspondência,
como falsos negativos. Precisão = TP/(TP+FP), recall = TP/(TP+FN). São médias micro
das quatro classes. O limiar de confiança é o limiar fixo do detector (`0,35`); não
há curva de precisão/recall ou mAP. FPS mede inferência sequencial em CPU com uma
thread OpenCV; dois aquecimentos não entram na medição. Carregamento do modelo e
leitura das imagens também ficam fora do FPS de inferência.

| Classe | TP | FP | FN | Precisão | Recall |
| --- | ---: | ---: | ---: | ---: | ---: |
| person | 3 | 21 | 3 | 0,125 | 0,500 |
| car | 4 | 1 | 3 | 0,800 | 0,571 |
| dog | 4 | 1 | 1 | 0,800 | 0,800 |
| cat | 6 | 1 | 1 | 0,857 | 0,857 |
| **Micro** | **17** | **24** | **8** | **0,415** | **0,680** |

Execução desta bancada: **3,50 FPS de inferência**, latência mediana **283,9 ms**
e p95 **298,2 ms**, com 20 imagens, AMD Ryzen 5 4600G, OpenCV 5.1.0 e modelo
YOLOX INT8 de SHA-256 `dcaae0aaa2fea4167f89235ee340eb869d3707b25712218d4c7ce921ac90e2ba`.
Estes tempos dependem do processador, das versões
OpenCV/ONNX e da carga concorrente. O JSON local registra versões, hash do modelo,
contagens por imagem e tempos. A amostra é pequena; não há intervalo de confiança
nem garantia de desempenho em cenas de voo.

## Fase 06: mAP e NanoDet

O avaliador foi ampliado com AP interpolada em 101 pontos para IoU 0,50 e mAP de 0,50:0,95 (passo 0,05), e o mesmo manifesto/licenças Open Images V7 foi usado nos dois modelos. No limiar fixo 0,35 e mesmas 20 imagens/25 caixas: YOLOX P/R 0,415/0,680, mAP50/50:95 0,601/0,459, 3,37 FPS, mediana/P95 291,8/315,3 ms, RSS atual 259,0 MB. NanoDet P/R 0,375/0,600, mAP50/50:95 0,544/0,348, 31,53 FPS, mediana/P95 31,9/33,0 ms, RSS atual 177,3 MB. Relatórios completos locais: `phase6-yolox-final.json` e `phase6-nanodet-final.json` no diretório ignorado da amostra.

Estas são métricas exploratórias com amostra reduzida e classes selecionadas; não representam a distribuição completa do dataset nem objetos de câmera aérea. AP/mAP usa apenas as detecções acima do limiar de saída 0,35 do modelo, portanto é truncado e não comparável a avaliação que varre scores até zero. Scores são ordenadores não calibrados. O índice de score não foi interpretado como probabilidade. NanoDet weights e scripts da pasta OpenCV Zoo estão sob Apache 2.0; pesos são baixados somente por ação explícita e ficam fora do Git. Ver `MODELOS.md` e `docs/FASE06_PERCEPTUAL_RELIABILITY.md` para limitações de detecção temporal e protocolo de reprodução.

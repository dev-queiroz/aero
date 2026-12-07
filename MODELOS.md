# Local object model

The Control Center runs OpenCV DNN on CPU and accepts simulated frames or user-selected
recorded files only. Model files stay under ignored `modelos/` and are never uploaded to
Git.

```sh
python baixar_modelo_objetos.py
```

This explicit command fetches OpenCV Zoo YOLOX INT8 ONNX and the COCO class names, then
verifies their SHA-256 values. The model lives in OpenCV Zoo's `object_detection_yolox`
directory; its model README states that directory files are Apache-2.0 licensed. The
YOLOX code repository is Apache-2.0 as well. Open Images and TUM dataset references are
listed below; this session uses deterministic synthetic images and does not redistribute
third-party image files.

- OpenCV Zoo YOLOX model and license: https://github.com/opencv/opencv_zoo/tree/main/models/object_detection_yolox
- OpenCV Zoo YOLOX CPU example: https://github.com/opencv/opencv_zoo/blob/main/models/object_detection_yolox/README.md
- TUM RGB-D dataset (CC BY 4.0 except noted subsets): https://cvg.cit.tum.de/data/datasets/rgbd-dataset
- Open Images V7: https://storage.googleapis.com/openimages/web/factsfigures_v7.html . Its
  annotations use CC BY 4.0, but individual image licenses/attribution must be checked
  before downloading or reusing each image.

The existing `yolox_tiny.onnx` remains supported for backwards compatibility. The
OpenCV Zoo ONNX weights run with the OpenCV CPU backend. Synthetic inference confirms
that loading and CPU execution work; accuracy on people, animals, vehicles, and objects
must be assessed on properly licensed labeled media before use.

## Fase 06 — alternativa NanoDet e avaliação

`baixar_modelo_nanodet.py` oferece download explícito do NanoDet do OpenCV Zoo; tamanho e SHA são validados. O arquivo fica local/ignorado em `modelos/nanodet/`. A inferência usa OpenCV DNN CPU. A avaliação `aero_detection_eval.py` aceita `--model yolox|nanodet`, um manifesto COCO-like e reporta precision/recall/mAP50/mAP50:95, latência, FPS e memória.

Na amostra local de 20 imagens da validação Open Images V7 (25 caixas, threshold 0,35), YOLOX atingiu P=0,415, R=0,680, mAP50=0,602, mAP50:95=0,459; latência mediana/P95 291,8/315,3 ms e RSS atual 259,0 MB. NanoDet atingiu P=0,375, R=0,600, mAP50=0,544, mAP50:95=0,348; 31,9/33,0 ms e RSS atual 177,3 MB. São métricas de uma amostra pequena e não generalizam para cenas do T6. Scores são rankings nativos, não probabilidades calibradas; AP/mAP foi calculado nas saídas acima do corte 0,35 e é truncado, logo não comparável a benchmarks sem esse corte. Ver `docs/FASE06_PERCEPTUAL_RELIABILITY.md` para limites e reprodução.

Um motivo sintético de fundo abstrato reproduziu falsos positivos “umbrella”: YOLOX 2/4 quadros vazios e NanoDet 5/4 (o segundo é contagem por imagem, podendo haver múltiplas caixas); isso não identifica a causa do antigo quadro específico, que não está disponível. Persistência temporal reduz detecções isoladas, mas a filtragem não substitui calibração nem ground truth temporal.

- NanoDet OpenCV Zoo: https://github.com/opencv/opencv_zoo/tree/main/models/object_detection_nanodet
- Licença declarada no diretório do modelo: https://github.com/opencv/opencv_zoo/blob/main/models/object_detection_nanodet/LICENSE

Open Images V7 lista imagens como CC BY 2.0 e licenças das anotações como CC BY 4.0; a origem alerta que não garante o status de cada imagem. O manifesto inclui autor/URL/licença por item e as imagens selecionadas foram conferidas antes do download. Fonte oficial: https://storage.googleapis.com/openimages/web/factsfigures_v7.html.

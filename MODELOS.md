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
- Open Images V6: https://storage.googleapis.com/openimages/web/download_v6.html . Its
  annotations use CC BY 4.0, but individual image licenses/attribution must be checked
  before downloading or reusing each image.

The existing `yolox_tiny.onnx` remains supported for backwards compatibility. The
OpenCV Zoo ONNX weights run with the OpenCV CPU backend. Synthetic inference confirms
that loading and CPU execution work; accuracy on people, animals, vehicles, and objects
must be assessed on properly licensed labeled media before use.

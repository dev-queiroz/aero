"""Lightweight OpenCV DNN detectors loaded only when explicitly requested."""

from pathlib import Path

import cv2
import numpy as np


class NanoDetCPU:
    """OpenCV Zoo NanoDet-Plus CPU detector; scores are uncalibrated rankings."""

    def __init__(self, model_path, labels_path, threshold=.35, nms=.6):
        self.model_path = Path(model_path)
        self.classes = Path(labels_path).read_text(encoding="utf-8").splitlines()
        if not self.model_path.is_file() or len(self.classes) != 80:
            raise FileNotFoundError("NanoDet ONNX and 80 COCO labels are required")
        self.strides, self.input_size, self.reg_max = (8, 16, 32, 64), 416, 7
        self.threshold, self.nms = float(threshold), float(nms)
        self.mean = np.array([103.53, 116.28, 123.675], np.float32).reshape(1, 1, 3)
        self.std = np.array([57.375, 57.12, 58.395], np.float32).reshape(1, 1, 3)
        self.project = np.arange(8, dtype=np.float32)
        self.net = cv2.dnn.readNet(str(self.model_path))
        self.net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
        # OpenCV DNN's default target is CPU; avoid setPreferableTarget on
        # OpenCV 5's graph engine, which emits an unsupported-target warning.
        self.anchors = []
        for stride in self.strides:
            side = self.input_size // stride
            y, x = np.mgrid[:side, :side]
            self.anchors.append(np.column_stack(((x.ravel() + .5) * stride - .5,
                                                  (y.ravel() + .5) * stride - .5)))

    @staticmethod
    def _letterbox(image, size):
        height, width = image.shape[:2]
        scale = min(size / width, size / height)
        resized_w, resized_h = int(round(width * scale)), int(round(height * scale))
        resized = cv2.resize(image, (resized_w, resized_h), interpolation=cv2.INTER_AREA)
        left, top = (size - resized_w) // 2, (size - resized_h) // 2
        canvas = np.zeros((size, size, 3), dtype=np.uint8)
        canvas[top:top + resized_h, left:left + resized_w] = resized
        return canvas, (scale, left, top, width, height)

    def detect(self, frame):
        if not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or frame.ndim != 3:
            raise ValueError("NanoDet expects a uint8 BGR frame")
        rgb, meta = self._letterbox(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB), self.input_size)
        scale, left, top, width, height = meta
        normalized = (rgb.astype(np.float32) - self.mean) / self.std
        self.net.setInput(cv2.dnn.blobFromImage(normalized))
        outputs = self.net.forward(self.net.getUnconnectedOutLayersNames())
        boxes, scores = [], []
        # OpenCV Zoo's exported ONNX groups the three classification maps first,
        # then the three regression maps (the public wrapper interleaves pairs).
        levels = len(outputs) // 2
        for stride, cls, reg, anchor in zip(self.strides, outputs[:levels],
                                             outputs[levels:], self.anchors):
            cls = cls.squeeze(0) if cls.ndim == 3 else cls
            reg = reg.squeeze(0) if reg.ndim == 3 else reg
            dist_logits = reg.reshape(-1, self.reg_max + 1)
            dist_logits = np.exp(dist_logits - dist_logits.max(axis=1, keepdims=True))
            distances = (dist_logits / dist_logits.sum(axis=1, keepdims=True)) @ self.project
            distances = distances.reshape(-1, 4) * stride
            if len(cls) > 1000:
                keep = np.argpartition(cls.max(axis=1), -1000)[-1000:]
                cls, distances, anchor = cls[keep], distances[keep], anchor[keep]
            boxes.append(np.column_stack((anchor[:, 0] - distances[:, 0],
                                          anchor[:, 1] - distances[:, 1],
                                          anchor[:, 0] + distances[:, 2],
                                          anchor[:, 1] + distances[:, 3])))
            scores.append(cls)
        boxes, scores = np.concatenate(boxes), np.concatenate(scores)
        class_ids, confidence = scores.argmax(axis=1), scores.max(axis=1)
        selected = np.flatnonzero(confidence >= self.threshold)
        output = []
        for class_id in np.unique(class_ids[selected]):
            ids = selected[class_ids[selected] == class_id]
            xywh = []
            for index in ids:
                x1, y1, x2, y2 = boxes[index]
                x1, x2 = np.clip((np.array([x1, x2]) - left) / scale, 0, width)
                y1, y2 = np.clip((np.array([y1, y2]) - top) / scale, 0, height)
                xywh.append([float(x1), float(y1), float(x2 - x1), float(y2 - y1)])
            keep = cv2.dnn.NMSBoxes(xywh, confidence[ids].tolist(), self.threshold, self.nms)
            for position in np.asarray(keep).reshape(-1):
                box = tuple(int(round(value)) for value in xywh[int(position)])
                output.append((box, self.classes[int(class_id)], float(confidence[ids[int(position)]])))
        return output

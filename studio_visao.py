"""Local YOLOX, image-space tracking, stabilization and MP4 output."""

from collections import deque
from pathlib import Path

import cv2
import numpy as np

MODELOS = Path(__file__).parent / "modelos"


class Yolox:
    def __init__(self, model_dir=MODELOS):
        model_dir = Path(model_dir)
        self.labels = (model_dir / "coco.names").read_text(encoding="utf-8").splitlines()
        model = model_dir / "object_detection_yolox_2022nov_int8bq.onnx"
        if not model.is_file():
            model = model_dir / "yolox_tiny.onnx"
        self.net = cv2.dnn.readNetFromONNX(str(model))
        self.net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
        self.size = 640 if model.name.startswith("object_detection_yolox") else 416
        grids, strides = [], []
        for stride in (8, 16, 32):
            space = np.arange(self.size // stride)
            x, y = np.meshgrid(space, space)
            grids.append(np.stack((x, y), axis=-1).reshape(-1, 2))
            strides.append(np.full((x.size, 1), stride))
        self.grid, self.strides = np.concatenate(grids), np.concatenate(strides)

    def detect(self, frame):
        height, width = frame.shape[:2]
        scale = self.size / max(height, width)
        small = cv2.resize(frame, (max(1, int(width * scale)), max(1, int(height * scale))))
        canvas = np.full((self.size, self.size, 3), 114, dtype=np.uint8)
        canvas[:small.shape[0], :small.shape[1]] = small
        self.net.setInput(cv2.dnn.blobFromImage(canvas))
        rows = self.net.forward()[0]
        confidence = rows[:, 4:5] * rows[:, 5:]
        classes = confidence.argmax(axis=1)
        scores = confidence[np.arange(len(rows)), classes]
        keep = scores >= .35
        if not keep.any():
            return []
        centers = (rows[keep, :2] + self.grid[keep]) * self.strides[keep] / scale
        sizes = np.exp(np.clip(rows[keep, 2:4], -12, 12)) * self.strides[keep] / scale
        xy = np.maximum(centers - sizes / 2, 0)
        br = np.minimum(centers + sizes / 2, (width, height))
        boxes = np.column_stack((xy, br - xy)).astype(int)
        classes, scores = classes[keep], scores[keep]
        output = []
        for cls in np.unique(classes):
            indexes = np.flatnonzero((classes == cls) & (boxes[:, 2] > 0) & (boxes[:, 3] > 0))
            if len(indexes):
                selected = cv2.dnn.NMSBoxes(boxes[indexes].tolist(), scores[indexes].tolist(), .35, .45)
                for index in np.asarray(selected, dtype=int).ravel():
                    i = indexes[index]
                    output.append((tuple(map(int, boxes[i])), self.labels[cls], float(scores[i])))
        return output


def overlap(a, b):
    x = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    y = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    intersection = x * y
    return intersection / max(1, a[2] * a[3] + b[2] * b[3] - intersection)


class Tracker:
    def __init__(self):
        self.previous = {}
        self.ident = 0

    def update(self, boxes):
        old = dict(self.previous)
        self.previous = {}
        for box, label, score in sorted(boxes, key=lambda item: -item[2]):
            matches = [(overlap(box, element[0]), key) for key, element in old.items()
                       if label == element[1]]
            strength, key = max(matches, default=(0, 0))
            if strength > .25:
                del old[key]
            else:
                self.ident += 1
                key = self.ident
            self.previous[key] = (box, label, score)
        return self.previous


class Stabilizer:
    def __init__(self):
        self.previous = None
        self.residual = np.zeros(3)

    def apply(self, frame):
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        previous, self.previous = self.previous, gray
        if previous is None or previous.shape != gray.shape:
            self.residual[:] = 0
            return frame
        points = cv2.goodFeaturesToTrack(previous, 90, .02, 14)
        if points is None or len(points) < 8:
            self.residual[:] = 0
            return frame
        moved, good, _ = cv2.calcOpticalFlowPyrLK(previous, gray, points, None)
        if moved is None or good is None or np.count_nonzero(good) < 8:
            self.residual[:] = 0
            return frame
        mask = good.ravel() == 1
        transform, inliers = cv2.estimateAffinePartial2D(points[mask], moved[mask])
        if transform is None or inliers is None or np.count_nonzero(inliers) < 8:
            self.residual[:] = 0
            return frame
        angle = np.arctan2(transform[1, 0], transform[0, 0])
        h, w = gray.shape
        change = np.array([transform[0, 2], transform[1, 2], angle])
        cap = np.array([w * .035, h * .035, .06])
        if np.any(np.abs(change) > cap * 2):
            self.residual[:] = 0
            return frame
        self.residual = np.clip(.75 * (self.residual + change), -cap, cap)
        dx, dy, turn = self.residual
        warp = cv2.getRotationMatrix2D((0, 0), np.degrees(turn), 1)
        warp[:, 2] -= [dx, dy]
        return cv2.warpAffine(frame, warp, (w, h), borderMode=cv2.BORDER_REFLECT)


class Recorder:
    def __init__(self, path, frame, fps=20):
        h, w = frame.shape[:2]
        self.size = (w, h)
        self.writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, self.size)
        if not self.writer.isOpened():
            self.writer.release()
            raise OSError("Codec MP4 indisponível.")
        self.fps = fps
        self.start = None
        self.written = 0
        self.last = None

    def write(self, frame, at):
        if frame.shape[:2][::-1] != self.size:
            raise ValueError("A resolução mudou. Inicie outro MP4.")
        if self.start is None:
            self.start = at
        desired = round((at - self.start) * self.fps)
        if desired - self.written > self.fps:
            raise ValueError("Recepção interrompida. Inicie outro MP4.")
        while self.written < desired:
            self.writer.write(self.last)
            self.written += 1
        if self.written == desired:
            self.writer.write(frame)
            self.written += 1
        self.last = frame

    def close(self):
        self.writer.release()

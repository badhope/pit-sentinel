from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import cv2
import numpy as np


@dataclass
class HomographyCalibration:
    """Map image foot points to ground-plane metres with a 4-point homography."""

    image_points: list[tuple[float, float]]
    world_points: list[tuple[float, float]]
    homography: np.ndarray

    @classmethod
    def from_points(
        cls,
        image_points: Sequence[tuple[float, float]],
        world_points: Sequence[tuple[float, float]],
    ) -> "HomographyCalibration":
        if len(image_points) != 4 or len(world_points) != 4:
            raise ValueError("homography needs exactly 4 image points and 4 world points")
        src = np.asarray(image_points, dtype=np.float32).reshape(4, 1, 2)
        dst = np.asarray(world_points, dtype=np.float32).reshape(4, 1, 2)
        h = cv2.getPerspectiveTransform(src, dst)
        return cls(list(image_points), list(world_points), h)

    @staticmethod
    def bbox_foot_point(bbox: Sequence[float]) -> tuple[float, float]:
        x1, _, x2, y2 = bbox
        return ((x1 + x2) / 2.0, y2)

    def to_world(self, bbox: Sequence[float]) -> tuple[float, float]:
        px, py = self.bbox_foot_point(bbox)
        pt = np.asarray([[[px, py]]], dtype=np.float32)
        out = cv2.perspectiveTransform(pt, self.homography)[0, 0]
        return float(out[0]), float(out[1])

    def to_image(self, world_xy: tuple[float, float]) -> tuple[float, float]:
        inv = np.linalg.inv(self.homography)
        pt = np.asarray([[[world_xy[0], world_xy[1]]]], dtype=np.float32)
        out = cv2.perspectiveTransform(pt, inv)[0, 0]
        return float(out[0]), float(out[1])

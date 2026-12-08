import json
import os
from pathlib import Path

import numpy as np
from PIL import Image

from backend.discovery.homepage.profiles import unit_vector

IMAGE_MODEL_ID = "Qdrant/clip-ViT-B-32-vision"
IMAGE_MODEL_REVISION = "e0c24ed0fa57fa3e4f97f30de74c51d944036ace"
IMAGE_MODEL_VERSION = f"{IMAGE_MODEL_ID}@{IMAGE_MODEL_REVISION}:rgb224-v1"
IMAGE_DIMENSIONS = 512


def preprocess_image(image: Image.Image, config: dict) -> np.ndarray:
    edge = config["size"]["shortest_edge"]
    scale = edge / min(image.size)
    width, height = (max(edge, int(side * scale)) for side in image.size)
    crop_width, crop_height = config["crop_size"]["width"], config["crop_size"]["height"]
    left, top = (width - crop_width) // 2, (height - crop_height) // 2
    rgb = image.convert("RGB").resize((width, height), Image.Resampling(config["resample"]))
    pixels = np.asarray(rgb.crop((left, top, left + crop_width, top + crop_height)), dtype=np.float32)
    pixels *= config["rescale_factor"]
    pixels -= np.asarray(config["image_mean"], dtype=np.float32)
    pixels /= np.asarray(config["image_std"], dtype=np.float32)
    return np.ascontiguousarray(pixels.transpose(2, 0, 1)[None, ...])


class ClipImageEncoder:
    def __init__(self, *, download: bool = False) -> None:
        from huggingface_hub import hf_hub_download
        from onnxruntime import InferenceSession, SessionOptions

        cache = os.environ.get("EMARKET_CLIP_CACHE", str(Path(__file__).resolve().parents[3] / ".cache" / "clip"))
        options = dict(repo_id=IMAGE_MODEL_ID, revision=IMAGE_MODEL_REVISION, cache_dir=cache,
                       local_files_only=not download, token=False)
        config = Path(hf_hub_download(filename="preprocessor_config.json", **options))
        self.config = json.loads(config.read_text(encoding="utf-8"))
        model = hf_hub_download(filename="model.onnx", **options)
        session_options = SessionOptions()
        session_options.intra_op_num_threads = min(4, os.cpu_count() or 1)
        session_options.inter_op_num_threads = 1
        self.session = InferenceSession(model, sess_options=session_options, providers=["CPUExecutionProvider"])
        inputs = self.session.get_inputs()
        if (len(inputs) != 1 or inputs[0].name != "pixel_values" or inputs[0].type != "tensor(float)"
                or len(inputs[0].shape) != 4 or any(
                    isinstance(actual, int) and actual != expected
                    for actual, expected in zip(inputs[0].shape[-3:], (3, 224, 224), strict=True)
                )):
            raise ValueError("Unexpected CLIP model input")
        self.input_name = inputs[0].name
        projected = [output.name for output in self.session.get_outputs()
                     if len(output.shape) == 2 and output.shape[-1] == IMAGE_DIMENSIONS]
        if len(projected) != 1:
            raise ValueError("Expected one projected CLIP image output")
        self.output_name = projected[0]

    def encode(self, image: Image.Image) -> list[float]:
        pixels = preprocess_image(image, self.config)
        (encoded,) = self.session.run([self.output_name], {self.input_name: pixels})
        vector = unit_vector(encoded[0], dimensions=IMAGE_DIMENSIONS)
        if vector is None:
            raise ValueError("CLIP returned an invalid image vector")
        return vector.tolist()

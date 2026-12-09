"""Pinned local MiniLM and MobileNet CPU feature extraction."""

import hashlib
import os

from .evidence import PHOTO_SIZE

MODEL_HASHES = {
    "minilm.onnx": "b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21",
    "mobilenet.onnx": "90cb348a77b4a95fabc2f73cd002a77e2f2b40517b9dfdf27cc987108937f509",
    "tokenizer.json": "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
}
CATEGORY_DESCRIPTIONS = {
    "Bottle": "A reusable water bottle, drink flask, tumbler or thermos container.",
    "Electronics": "An electronic device such as a laptop, charging adapter, camera or wireless earphones.",
    "Wallet": "A wallet, billfold, money purse or cardholder used to carry cash and cards.",
    "ID": "An identification badge, student ID, access pass or card holder on a lanyard.",
    "Book": "A book, textbook, spiral notebook, journal or written planner.",
    "Accessory": "A personal accessory such as a folding umbrella, scarf, spectacles, watch or keys.",
    "Bag": "A bag, backpack, gym duffel, fabric tote or satchel for carrying belongings.",
}


class Encoders:
    identifier = "minilm-1110a243-mobilenet-90cb348a"

    def __init__(self, path):
        os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        for name, expected in MODEL_HASHES.items():
            with (path / name).open("rb") as stream:
                digest = hashlib.sha256()
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            if digest.hexdigest() != expected:
                raise ValueError(f"{name} does not match the pinned model checksum.")
        ort.disable_telemetry_events()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        self.np = np
        self.language = ort.InferenceSession(str(path / "minilm.onnx"), sess_options=options,
                                              providers=["CPUExecutionProvider"])
        self.vision = ort.InferenceSession(str(path / "mobilenet.onnx"), sess_options=options,
                                            providers=["CPUExecutionProvider"])
        self.tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=128)
        grid = ((np.arange(16, 240, dtype=np.float32) + 0.5) * PHOTO_SIZE / 256) - 0.5
        self.low = np.floor(grid).astype(np.int32)
        self.high = self.low + 1
        self.weight = (grid - self.low).astype(np.float32)
        self.image_mean = np.asarray([0.485, 0.456, 0.406], dtype=np.float32)
        self.image_std = np.asarray([0.229, 0.224, 0.225], dtype=np.float32)
        self.categories = {category: self.text(description) for category, description in CATEGORY_DESCRIPTIONS.items()}

    def unit(self, vector):
        norm = self.np.linalg.norm(vector)
        if not self.np.isfinite(norm) or norm <= 1e-8:
            raise RuntimeError("The encoder returned an invalid embedding.")
        return [round(float(value), 5) for value in (vector / norm)]

    def text(self, sentence):
        tokens = self.tokenizer.encode(sentence)
        inputs = {name: self.np.array([values], dtype=self.np.int64) for name, values in (
            ("input_ids", tokens.ids), ("attention_mask", tokens.attention_mask), ("token_type_ids", tokens.type_ids),
        )}
        features = self.language.run(None, inputs)[0][0]
        vector = self.np.average(features, axis=0, weights=tokens.attention_mask)
        return self.unit(vector)

    def image(self, rgb):
        np = self.np
        square = np.frombuffer(rgb, dtype=np.uint8).reshape(PHOTO_SIZE, PHOTO_SIZE, 3).astype(np.float32)
        horizontal = square[:, self.low] * (1 - self.weight[None, :, None]) + square[:, self.high] * self.weight[None, :, None]
        vertical = horizontal[self.low] * (1 - self.weight[:, None, None]) + horizontal[self.high] * self.weight[:, None, None]
        normalized = (vertical / 255 - self.image_mean) / self.image_std
        pixels = np.ascontiguousarray(normalized.transpose(2, 0, 1)[None])
        return self.unit(self.vision.run(None, {"input": pixels})[0][0])

    def suggest_category(self, item, appearance):
        vector = self.text(f"{item}. {appearance}")
        ordered = sorted((sum(left * right for left, right in zip(vector, prototype, strict=True)), category)
                         for category, prototype in self.categories.items())
        score, category = ordered[-1]
        return category if score >= 0.43 and score - ordered[-2][0] >= 0.04 else "Other"

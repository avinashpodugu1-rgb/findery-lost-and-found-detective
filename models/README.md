# Pretrained model provenance

Both released ONNX artifacts run locally on CPU. Findery checks their SHA-256 digests in `findery/encoders.py` before loading. See the accompanying Apache 2.0 license.

| Asset | Upstream source | Use and changes |
|---|---|---|
| `minilm.onnx`, `tokenizer.json` | [Sentence Transformers all-MiniLM-L6-v2, revision 1110a24](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/tree/1110a243fdf4706b3f48f1d95db1a4f5529b4d41) | Upstream quint8 AVX2 export and tokenizer, renamed where applicable. Masked mean pooling and normalization produce a 384-dimensional description embedding. |
| `mobilenet.onnx` | [ONNX Model Zoo MobileNetV2 INT8, revision b5c248f](https://huggingface.co/onnxmodelzoo/mobilenetv2-12-int8/tree/b5c248f66acc836ca8893c58229b00d2520c388b), [model preprocessing notes](https://github.com/onnx/models/blob/main/validated/vision/classification/mobilenet/README.md) | Extracted the graph from `input` to `472_quantized` using ONNX 1.21.0. Added `DequantizeLinear` with the original pooling scale and zero point, yielding a 1,280-dimensional pooled vector before the classifier. |

Model training data and capabilities are described by their upstream publishers. The image encoder supplies a similarity signal. It can rank visually similar belongings together, including distinct items of the same model or color. Proof questions and staff handoff decide ownership.

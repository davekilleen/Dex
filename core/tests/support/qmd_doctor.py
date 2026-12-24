"""The "model cache" line `qmd doctor` prints, recorded from qmd 2.9.0 on a scratch home."""

_EMBEDDING = "embedding: hf:ggml-org/embeddinggemma-300M-GGUF/embeddinggemma-300M-Q8_0.gguf"
_OTHERS = (
    "generation: hf:tobil/qmd-query-expansion-1.7B-gguf/qmd-query-expansion-1.7B-q4_k_m.gguf; "
    "reranking: hf:ggml-org/Qwen3-Reranker-0.6B-Q8_0-GGUF/qwen3-reranker-0.6b-q8_0.gguf"
)

ALL_MODELS = "✓ model cache: 3 active models are downloaded and valid GGUF"
NO_MODELS = f"⚠ model cache: missing 3/3: {_EMBEDDING}; {_OTHERS}. Next: run `qmd pull`"
ONLY_EMBEDDING = f"⚠ model cache: missing 2/3: {_OTHERS}. Next: run `qmd pull`"

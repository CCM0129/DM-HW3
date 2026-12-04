"""vLLM runner: Qwen3-8B (FP8), thinking off, temperature 0, JSON-schema constrained output."""
from __future__ import annotations

import json
import re
import time

def output_schema(n_cands: int) -> dict:
    """Exactly 10 {"id": candidate number 1..n_cands, "reason": short text}."""
    return {
        "type": "array", "minItems": 10, "maxItems": 10,
        "items": {"type": "object",
                  "properties": {"id": {"type": "integer", "minimum": 1, "maximum": n_cands},
                                 "reason": {"type": "string", "maxLength": 200}},
                  "required": ["id", "reason"], "additionalProperties": False},
    }


def _sampling_params(max_tokens: int, seed: int, n_cands: int):
    from vllm import SamplingParams
    kw = dict(temperature=0.0, max_tokens=max_tokens, seed=seed)
    schema = output_schema(n_cands)
    try:                                              # vLLM >= 0.10.2
        from vllm.sampling_params import StructuredOutputsParams
        return SamplingParams(structured_outputs=StructuredOutputsParams(json=schema), **kw)
    except ImportError:                               # older vLLM
        from vllm.sampling_params import GuidedDecodingParams
        return SamplingParams(guided_decoding=GuidedDecodingParams(json=schema), **kw)


class LLMRanker:
    def __init__(self, model: str = "Qwen/Qwen3-8B-FP8", max_model_len: int = 16384,
                 gpu_memory_utilization: float = 0.90, seed: int = 42):
        from vllm import LLM
        self.llm = LLM(model=model, max_model_len=max_model_len, seed=seed,
                       gpu_memory_utilization=gpu_memory_utilization)
        self.tok = self.llm.get_tokenizer()
        self.seed = seed

    def count_tokens(self, text: str) -> int:
        return len(self.tok.encode(text, add_special_tokens=False))

    def chat_text(self, system: str, user: str) -> str:
        return self.tok.apply_chat_template(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            tokenize=False, add_generation_prompt=True, enable_thinking=False)

    def rank(self, system: str, prompts: list[str], n_cands: int,
             max_tokens: int = 1024) -> tuple[list[dict], float]:
        """One batched vLLM call over all prompts. Returns (outputs, wall-clock seconds)."""
        texts = [self.chat_text(system, p) for p in prompts]
        t0 = time.time()
        outs = self.llm.generate(texts, _sampling_params(max_tokens, self.seed, n_cands))
        sec = time.time() - t0
        res = []
        for o in outs:
            raw = o.outputs[0].text
            res.append({"raw": raw, "items": parse_items(raw),
                        "prompt_tokens": len(o.prompt_token_ids),
                        "output_tokens": len(o.outputs[0].token_ids)})
        return res, sec


def parse_items(raw: str) -> list[dict] | None:
    """Parse the JSON list; None if it is not valid JSON (counted as invalid output)."""
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, list):
        return None
    return [x for x in data if isinstance(x, dict) and isinstance(x.get("id"), int)]

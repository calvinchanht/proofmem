# Third-party notices for comparative research

The clean public research/evaluation surface contains original comparison notes, benchmark harnesses, aggregate measurements, source-contract metadata, and one small benchmark fixture derived from third-party projects and datasets. It does **not** vendor the compared projects' source trees, the full benchmark datasets, model weights, or hosted-service credentials.

These notices document the exact upstream revisions used for the committed comparative evidence. They do not choose or imply the license for this project's own source code; that is a separate owner release decision.

## Graphiti OSS

Comparison evidence inspects `getzep/graphiti` at commit `021d3a57d511f21b10adaf7fa923bd5c1fce5e9d` (Graphiti 0.29.3 / MCP server 1.0.2). That pinned repository revision is licensed under Apache License 2.0 (`LICENSE` Git blob `5feb0d9d299a1107adfa8331306b13cc0eff2d78`). No Graphiti source tree is bundled in this clean export.

Source: https://github.com/getzep/graphiti

## Letta OSS

Comparison evidence inspects `letta-ai/letta` at commit `1131535716e8a31c9a437f8695e25ac98f203a24` (Letta 0.16.8). That pinned repository revision is licensed under Apache License 2.0 (`LICENSE` Git blob `f75c3422907f55d71685ae59afdc28498cde5a40`). No Letta source tree is bundled in this clean export.

Source: https://github.com/letta-ai/letta

## Mem0 OSS

Comparison and lifecycle-state evidence inspects `mem0ai/mem0` at commit `c427a453a89c5a3fee73cdb2e4c4df6a651e1692` (Mem0 2.0.18). That pinned repository revision is licensed under Apache License 2.0 (`LICENSE` Git blob `d20d5102c3cf97ecbee54afd65893de4a11d26fe`). No Mem0 source tree is bundled in this clean export.

Source: https://github.com/mem0ai/mem0

## Memora

Oracle-state evaluation evidence uses `geniesinc/Memora` at commit `a6493188efc836d6511ed5e4163fe3ba87da30ff`. That pinned repository revision is licensed under Apache License 2.0 (`LICENSE` Git blob `261eeb9e9f8b2b4b0d119366dda99c6fd7d35c64`). No Memora source tree or full Memora corpus is bundled in this clean export.

Source: https://github.com/geniesinc/Memora

## LongMemEval and LongMemEval-S cleaned

Retrieval and temporal-evaluation evidence uses `xiaowu0162/LongMemEval` at commit `9e0b455f4ef0e2ab8f2e582289761153549043fc`, licensed under the MIT License. The exact cleaned dataset input is Hugging Face `xiaowu0162/longmemeval-cleaned` revision `98d7416c24c778c2fee6e6f3006e7a073259d48f`, whose dataset card declares `mit`. Its `longmemeval_s_cleaned.json` LFS SHA-256 is `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`, matching the frozen evaluation input.

The full dataset is **not** bundled. `evals/m17_temporal_failure_fixture_v1.json` retains 34 benchmark question strings verbatim for a bounded temporal-failure regression fixture; those 34/34 strings match the exact frozen dataset. The following MIT notice is therefore carried with the public comparative-research surface.

Source repository: https://github.com/xiaowu0162/LongMemEval

Dataset: https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned

### MIT License notice

MIT License

Copyright (c) 2024 Di Wu

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## LoCoMo

The LoCoMo retrieval-control evidence uses `snap-research/locomo` at pinned commit `3eb6f2c585f5e1699204e3c3bdf7adc5c28cb376` / tree `cab0c7a94159ac541050229f59c28c08ce7d56a9`. The upstream release records the material under **CC BY-NC 4.0**; the pinned upstream license-file SHA256 is `41003d4a74749c0220e33dd415042164b5a1093ed401f36277234f772d22d3d0`. The exact benchmark dataset SHA256 used by the recorded evaluation is `79fa87e90f04081343b8c8debecb80a9a6842b76a7aa537dc9fdf651ea698ff4`.

The LoCoMo dataset is **not** bundled in the clean public export. Reproduction requires a separately obtained local copy matching that exact hash. The current clean export also omits the committed per-question derived LoCoMo row files while redistribution treatment remains separately reviewed. This notice records provenance and upstream terms; it does not make a legal conclusion about derived-data redistribution.

Source: https://github.com/snap-research/locomo

## Other referenced tools and models

Some benchmark notes name third-party Python packages, embedding models, or hosted projects used operationally during evaluation. The clean export does not bundle those packages, model weights, or service data. Their names remain provenance for reproducibility, not redistributed artifacts.

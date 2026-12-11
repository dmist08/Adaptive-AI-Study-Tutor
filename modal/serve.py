"""Serve the pinned gpt-oss-20b weights behind an OpenAI-compatible API."""

import os
import subprocess

import modal

MODEL = "openai/gpt-oss-20b"
REVISION = "d666cf3b67006cf8227666739edf25164aaffdeb"
PORT = 8000

app = modal.App("tutor-llm")
cache = modal.Volume.from_name("tutor-llm-weights", create_if_missing=True)
image = (
    modal.Image.from_registry("nvidia/cuda:13.0.3-devel-ubuntu22.04", add_python="3.12")
    .entrypoint([])
    .uv_pip_install("vllm==0.35.0")
    .env({"HF_HOME": "/cache/huggingface", "VLLM_CACHE_ROOT": "/cache/vllm"})
)


@app.function(
    image=image,
    gpu="L40S",
    cpu=4,
    memory=8192,
    volumes={"/cache": cache},
    secrets=[modal.Secret.from_name("tutor-llm")],
    min_containers=0,
    max_containers=1,
    scaledown_window=300,
    timeout=1800,
)
@modal.concurrent(max_inputs=4)
@modal.web_server(port=PORT, startup_timeout=900)
def serve():
    key = os.environ["MODAL_LLM_API_KEY"]
    if not key:
        raise RuntimeError("The tutor-llm secret must contain an API key.")

    subprocess.Popen(
        [
            "vllm", "serve", MODEL,
            "--revision", REVISION,
            "--host", "0.0.0.0",
            "--port", str(PORT),
            "--max-model-len", "16384",
            "--max-num-seqs", "16",
            "--gpu-memory-utilization", "0.90",
            "--structured-outputs-config.backend", "xgrammar",
            "--reasoning-parser", "openai_gptoss",
        ],
        env={**os.environ, "VLLM_API_KEY": key},
    )

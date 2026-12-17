"""A minimal OpenAI-compatible chat server for the CPU study (PREREGISTRATION.md, D2).

    .venv-cpu/bin/python finetune/serve_cpu.py --port 8000

Serves the base model as "base" and each finished cross-validation adapter as "fold{k}"
(finetune/cv/fold{k}/lora/adapter). Greedy decoding, one request at a time. The rootcause
`openai-compat` provider calls it, so the benchmark grader grades every answer.
"""

import argparse
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import BASE_REVISION

ROOT = Path(__file__).resolve().parent


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default="Qwen/Qwen2.5-0.5B-Instruct")
    ap.add_argument("--cv", type=Path, default=ROOT / "cv")
    ap.add_argument("--revision", default=BASE_REVISION, help="Hub commit of --base.")
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args()

    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    torch.manual_seed(0)
    tok = AutoTokenizer.from_pretrained(args.base, revision=args.revision)
    model = AutoModelForCausalLM.from_pretrained(
        args.base, revision=args.revision, dtype=torch.float32
    )
    adapters = sorted(p for p in args.cv.glob("fold*/lora/adapter") if p.is_dir())
    names = ["base"]
    if adapters:
        from peft import PeftModel

        first = adapters[0].parent.parent.name
        model = PeftModel.from_pretrained(model, str(adapters[0]), adapter_name=first)
        names.append(first)
        for path in adapters[1:]:
            name = path.parent.parent.name
            model.load_adapter(str(path), adapter_name=name)
            names.append(name)
    model.eval()
    lock = threading.Lock()
    print(f"serving {names} on :{args.port}", flush=True)

    def complete(name: str, messages: list[dict], max_tokens: int) -> tuple[str, int, int]:
        ids = tok.apply_chat_template(
            messages, add_generation_prompt=True, return_tensors="pt", return_dict=True
        )
        with lock, torch.inference_mode():
            kwargs = dict(max_new_tokens=max_tokens, do_sample=False, pad_token_id=tok.eos_token_id)
            if name == "base" and len(names) > 1:
                with model.disable_adapter():
                    out = model.generate(**ids, **kwargs)
            else:
                if len(names) > 1:
                    model.set_adapter(name)
                out = model.generate(**ids, **kwargs)
        n_in = ids["input_ids"].shape[1]
        text = tok.decode(out[0][n_in:], skip_special_tokens=True)
        return text, n_in, out.shape[1] - n_in

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if self.path.rstrip("/") == "/v1/models":
                self._send(200, {"data": [{"id": n, "object": "model"} for n in names]})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path.rstrip("/") != "/v1/chat/completions":
                self._send(404, {"error": "not found"})
                return
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if body.get("model") not in names:
                self._send(404, {"error": f"unknown model {body.get('model')!r}"})
                return
            started = time.time()
            text, n_in, n_out = complete(
                body["model"], body["messages"], int(body.get("max_tokens", 64))
            )
            self._send(
                200,
                {
                    "id": f"cpu-{int(started * 1000)}",
                    "object": "chat.completion",
                    "model": body["model"],
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": text},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": n_in, "completion_tokens": n_out},
                },
            )

        def log_message(self, fmt: str, *a: object) -> None:
            pass

    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()

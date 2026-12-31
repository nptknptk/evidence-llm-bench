"""Optional local context validation before any inference requests."""

from pathlib import Path


def load_tokenizer(directory):
    if not Path(directory).is_dir():
        raise ValueError("--tokenizer must point to a local directory")
    try:
        from transformers import AutoTokenizer

        return AutoTokenizer.from_pretrained(
            str(Path(directory).resolve()), local_files_only=True, trust_remote_code=False
        )
    except ImportError as exc:
        raise ValueError("Install transformers and jinja2 for token validation") from exc
    except Exception as exc:
        raise ValueError("Cannot load local tokenizer") from exc


def check_budget(args, prompts):
    directory = getattr(args, "tokenizer", None)
    limit = getattr(args, "context_window", None)
    if directory is None and limit is None:
        return None
    if directory is None or limit is None or limit < 1:
        raise ValueError("Supply both --tokenizer and a positive --context-window")
    if len(args.model) != 1:
        raise ValueError("Token validation requires one model per run")
    tokenizer = load_tokenizer(directory)
    counts = {}
    for cid, messages in prompts.items():
        try:
            ids = tokenizer.apply_chat_template(
                messages, tokenize=True, add_generation_prompt=True, return_dict=False
            )
            if not isinstance(ids, list) or not ids or not all(type(i) is int for i in ids):
                raise ValueError("Expected token IDs")
        except Exception as exc:
            raise ValueError(f"{cid}: cannot tokenize using the local chat template") from exc
        counts[cid] = len(ids)
        if len(ids) + args.max_tokens > limit:
            raise ValueError(
                f"{cid}: {len(ids)} prompt + {args.max_tokens} reserved tokens "
                f"exceed context window {limit}"
            )
    return {
        "context_window": limit,
        "prompt_tokens": counts,
        "tokenizer_class": type(tokenizer).__name__,
    }

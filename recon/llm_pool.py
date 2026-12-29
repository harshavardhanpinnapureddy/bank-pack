"""Ask a language model several independent questions at once, within a deadline."""

import queue
import threading
import time

from .settings import LLM_MAX_TOKENS, LLM_MODEL, LLM_WORKERS


def ask_all(questions, llm, deadline):
    """questions: key -> arguments for llm.complete. Returns key -> reply, where it worked."""
    if llm is None or not questions:
        return {}
    todo, done = queue.SimpleQueue(), queue.SimpleQueue()
    for item in questions.items():
        todo.put(item)

    def work():
        while time.monotonic() < deadline:
            try:
                key, arguments = todo.get_nowait()
            except queue.Empty:
                return
            try:
                reply = llm.complete(model=LLM_MODEL, max_tokens=LLM_MAX_TOKENS, **arguments)
            except Exception:       # no key, budget spent, network: carry on without this one
                reply = ""
            done.put((key, reply))

    # Daemon threads: a stuck request must not hold up the result.
    for _ in range(min(LLM_WORKERS, len(questions))):
        threading.Thread(target=work, daemon=True).start()
    replies = {}
    for _ in questions:
        try:
            key, reply = done.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            break
        if reply:
            replies[key] = reply
    return replies

#!/usr/bin/env python3
"""Multi-thread LTM retrieval: seed memories in thread A/B, query in thread C."""
from __future__ import annotations

import json
import sys
import time
import uuid

import httpx

BASE = "http://127.0.0.1:3000"
USER_ID = f"ltm-multi-{uuid.uuid4().hex[:12]}"
REFLECTION_WAIT = 45


def main() -> int:
    headers = {"X-User-Id": USER_ID}
    errors: list[str] = []

    with httpx.Client(base_url=BASE, timeout=180.0) as client:
        print(f"USER_ID={USER_ID}")

        r = client.post(
            "/api/auth/login",
            json={"user_id": USER_ID, "display_name": "LTM Multi-thread Tester"},
        )
        if r.status_code != 200:
            return fail(errors, f"login: {r.status_code} {r.text}")

        thread_facts = client.post(
            "/api/threads/", headers=headers, json={"title": "Seed facts"}
        ).json()["thread_id"]
        thread_prefs = client.post(
            "/api/threads/", headers=headers, json={"title": "Seed prefs"}
        ).json()["thread_id"]
        thread_quiz = client.post(
            "/api/threads/", headers=headers, json={"title": "LTM quiz (new thread)"}
        ).json()["thread_id"]

        seeds = [
            (
                thread_facts,
                "Please remember permanently: my dog's name is Bruno and I am allergic to shellfish.",
            ),
            (
                thread_prefs,
                "Remember this preference: whenever I ask for code samples, always provide Go and TypeScript.",
            ),
        ]
        for tid, msg in seeds:
            r = client.post(
                f"/api/threads/{tid}/chat", headers=headers, json={"message": msg}
            )
            print(f"SEED {tid[-8:]}:", r.status_code, r.json().get("reply", "")[:120])
            if r.status_code != 200:
                errors.append(f"seed chat failed: {r.text}")
            time.sleep(1)

        print(f"Waiting {REFLECTION_WAIT}s for memory reflection...")
        time.sleep(REFLECTION_WAIT)

        r = client.get("/api/memory/", headers=headers)
        if r.status_code != 200:
            return fail(errors, f"list memory: {r.status_code}")
        buckets = r.json()
        counts = {k: len(v) for k, v in buckets.items()}
        print("Memory counts:", json.dumps(counts, indent=2))
        for bucket in ("semantic", "profile", "procedural"):
            if not buckets.get(bucket):
                errors.append(f"no {bucket} memories after reflection")

        probes = [
            (
                "dog",
                "What is my dog's name? Answer from your long-term memory only.",
                lambda t: "bruno" in t.lower(),
            ),
            (
                "allergy",
                "What food allergy do you have stored for me?",
                lambda t: "shellfish" in t.lower(),
            ),
            (
                "code-langs",
                "For code samples, which two languages should you use for me?",
                lambda t: "go" in t.lower() and "typescript" in t.lower(),
            ),
        ]
        for label, message, pred in probes:
            r = client.post(
                f"/api/threads/{thread_quiz}/chat",
                headers=headers,
                json={"message": message},
            )
            reply = r.json().get("reply", "") if r.status_code == 200 else r.text
            ok = r.status_code == 200 and pred(reply)
            print(f"[{'PASS' if ok else 'FAIL'}] {label}:", reply[:220])
            if not ok:
                errors.append(f"{label}: {reply[:300]!r}")

    if errors:
        print("\nERRORS:")
        for e in errors:
            print(" -", e)
        return 1
    print("\nOK: multi-thread LTM retrieval passed")
    return 0


def fail(errors: list[str], msg: str) -> int:
    errors.append(msg)
    print("ERRORS:", msg)
    return 1


if __name__ == "__main__":
    sys.exit(main())
#!/usr/bin/env python3
"""One-off E2E memory flow against local API."""
from __future__ import annotations

import json
import sys
import time
import uuid

import httpx

BASE = "http://127.0.0.1:3000"
USER_ID = f"memory-e2e-{uuid.uuid4().hex[:12]}"


def main() -> int:
    headers = {"X-User-Id": USER_ID}
    errors: list[str] = []

    with httpx.Client(base_url=BASE, timeout=120.0) as client:
        print(f"USER_ID={USER_ID}")

        r = client.post(
            "/api/auth/login",
            json={"user_id": USER_ID, "display_name": "Memory E2E Tester"},
        )
        print("POST /api/auth/login", r.status_code, r.text[:200])
        if r.status_code != 200:
            errors.append(f"login failed: {r.status_code} {r.text}")
            return report(errors)

        thread_ids: list[str] = []
        for title in ("Profile & facts", "Episodes & habits"):
            r = client.post("/api/threads/", headers=headers, json={"title": title})
            print("POST /api/threads/", r.status_code, r.text[:200])
            if r.status_code != 200:
                errors.append(f"create thread failed: {r.text}")
                return report(errors)
            thread_ids.append(r.json()["thread_id"])

        conversations: list[tuple[str, str]] = [
            (
                thread_ids[0],
                "Hi! I'm Priya Sharma, 31, living in Seattle. I work as a platform engineer at a health-tech company. Remember this about me.",
            ),
            (
                thread_ids[0],
                "A few durable facts: my cat is named Miso, I'm allergic to penicillin, and my favorite language for side projects is Rust.",
            ),
            (
                thread_ids[0],
                "I prefer short answers with bullet points when I ask technical questions.",
            ),
            (
                thread_ids[0],
                "Thanks — can you repeat what you know about me so far?",
            ),
            (
                thread_ids[1],
                "Last Tuesday our Kubernetes upgrade caused a 45-minute outage because a CRD webhook timed out. I led the rollback and wrote the postmortem.",
            ),
            (
                thread_ids[1],
                "Going forward: whenever I ask you to explain something, start with a one-sentence analogy, then numbered steps.",
            ),
            (
                thread_ids[1],
                "Yesterday I finished onboarding a new junior engineer — we pair-debugged a race condition in our payment worker for two hours.",
            ),
            (
                thread_ids[1],
                "What work patterns should you remember from our chats?",
            ),
        ]

        for i, (tid, msg) in enumerate(conversations, 1):
            r = client.post(
                f"/api/threads/{tid}/chat",
                headers=headers,
                json={"message": msg},
            )
            snippet = r.text[:180].replace("\n", " ")
            print(f"CHAT {i}/{len(conversations)}", r.status_code, snippet)
            if r.status_code != 200:
                errors.append(f"chat {i} failed: {r.status_code} {r.text}")
            time.sleep(1)

        print("Waiting 90s for memory reflection (debounce + LLM)...")
        time.sleep(90)

        r = client.get("/api/memory/", headers=headers)
        print("GET /api/memory/", r.status_code)
        if r.status_code != 200:
            errors.append(f"list memory failed: {r.status_code} {r.text}")
            return report(errors)

        all_mem = r.json()
        print(json.dumps({k: len(v) for k, v in all_mem.items()}, indent=2))

        for mtype in ("semantic", "episodes", "profile", "procedural"):
            r = client.get(f"/api/memory/{mtype}", headers=headers)
            print(f"GET /api/memory/{mtype}", r.status_code, "count=", len(r.json().get("items", [])))
            if r.status_code != 200:
                errors.append(f"by-type {mtype}: {r.status_code} {r.text}")

        for bucket in ("semantic", "episodes", "profile", "procedural"):
            if not all_mem.get(bucket):
                errors.append(f"no items in bucket {bucket!r} after reflection wait")

        with open("/tmp/memory_e2e_snapshot.json", "w") as f:
            json.dump({"user_id": USER_ID, "memory": all_mem}, f, indent=2)
        print("Full snapshot written to /tmp/memory_e2e_snapshot.json")

    return report(errors)


def report(errors: list[str]) -> int:
    if errors:
        print("\nERRORS:")
        for e in errors:
            print(" -", e)
        return 1
    print("\nOK: all memory buckets non-empty")
    return 0


if __name__ == "__main__":
    sys.exit(main())
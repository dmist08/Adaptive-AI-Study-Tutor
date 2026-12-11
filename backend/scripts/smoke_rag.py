"""Run real questions through run_rag_agent (no HTTP, no auth) and print where each answer came from.

    cd backend && python -m scripts.smoke_rag
"""

import asyncio
import sys
from app.graph.rag_graph import run_rag_agent

# (question, expected document id prefix; None = must be refused)
QUESTIONS = [
    ("In Std 10 Science, what are the laws of reflection of light?", "std10-en-science"),
    ("What is the probability of an event that is certain to happen?", "std10-en-maths"),
    ("State the parallelogram law of vector addition.", "std11-en-physics"),
    ("What is osmotic pressure and how does it depend on concentration?", "std12-en-chemistry"),
    ("What is double fertilisation in flowering plants?", "std12-en-biology"),
    ("Who won the 2022 FIFA World Cup?", None),
]


async def main():
    sys.stdout.reconfigure(encoding="utf-8")
    passed = 0
    for question, expected in QUESTIONS:
        result = await run_rag_agent(question=question, chat_history=[])
        books = sorted({c.get("document_id", "") for c in result["citations"]})
        ok = result["refused"] if expected is None else (not result["refused"] and any(b.startswith(expected) for b in books))
        passed += ok
        print(f"\n{'PASS' if ok else 'FAIL'}  Q: {question}")
        print(f"  refused={result['refused']}  cited={[(c.get('document_id'), c.get('page_number')) for c in result['citations']]}")
        print("  A: " + result["generation"][:300].replace("\n", " "))
    print(f"\n{passed}/{len(QUESTIONS)} passed")


if __name__ == "__main__":
    asyncio.run(main())

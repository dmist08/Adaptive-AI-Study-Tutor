# Known issues

Findings from the code audit of 2026-12-12. Each one has a concrete failure case and the smallest fix found.
The load assumed throughout is one Render instance running one server process, serving a handful to a few dozen students.

## Fixed

| # | Problem | Fix |
|---|---|---|
| 1 | **Three simultaneous questions could lock the app.** A chat holds one database connection for its whole run, and retrieval takes two more (vector and full-text in parallel). With a pool of 5, three chats could each hold one and wait for the rest, until the 30-second pool timeout turned every answer into a refusal. | Pool raised to 20 in `backend/app/database.py`. About 6 simultaneous chats now fit; see issue 11 for the full fix. |
| 2 | **An unauthenticated request could freeze the server.** `/api/auth/validate-email` did a DNS lookup that is not async, which blocks the single event loop while it waits. Anyone could send made-up domains and stall every student. | The lookup runs in a thread (`asyncio.to_thread`) in `backend/app/auth/router.py`. |
| 3 | **Opposite quiz answers were marked correct.** "resistance decreases with temperature" matched 2 of 3 key words of "resistance increases with temperature" and passed the 60% rule. | Every key word of the typed answer must now appear in the textbook answer (`frontend/src/utils/quizGrade.js`, with a test). |

## Open

### Should fix

4. **A chat message is saved before the server checks who owns the chat**
   (`backend/app/chat/service.py`, `process_chat`).
   The student's message is written first, and only the history load afterwards checks ownership. A request
   with another student's chat id writes into that chat and then returns 404; an unknown id causes a 500.
   Chat ids are random UUIDs, so this needs a leaked id.
   *Fix:* load the history (which checks ownership) before saving the message; the `user_msg_id` filter and the
   `limit=11` workaround then go away.

5. **Chat messages have no length limit** (`backend/app/models.py`, `MessageCreate.content`).
   A 200 KB paste is sent to the model twice and uses up the shared free Groq quota; an empty message runs
   the whole pipeline. *Fix:* `Field(min_length=1, max_length=4000)`.

6. **Saved quiz answers have no size limit** (`backend/app/models.py`, `QuizAttemptCreate.responses`).
   A signed-in user can store large objects repeatedly, and quiz saves do not count toward the daily limit.
   *Fix:* limit the number of keys and the length of each value in the Pydantic model.

7. **The quiz-result write has no ownership test** (`backend/app/progress/router.py`).
   The UPDATE that stores `quiz_result` on a message is safe only because of the session-ownership check above
   it. *Fix:* one mocked test showing that another user's chat returns 404 and nothing is written.

### Nice to have

8. **No index on `messages(session_id, created_at)` or `sessions(user_id)`** (`backend/app/schema.sql`).
   Each chat load and each daily-limit check reads the whole `messages` table. Fine today, slower as chats grow.
   *Fix:* two `CREATE INDEX IF NOT EXISTS` lines.

9. **`sync_user` builds the same user dictionary three times** (`backend/app/auth/service.py`), with
   `"name" in row.keys()` checks for columns that always exist. *Fix:* return
   `{**row, "created_at": str(row["created_at"])}`, which deletes about 25 lines.

10. **The composer focus style is split over two rules** (`frontend/src/components/chat/chat.css`,
    `.chat-composer:focus-within`). *Fix:* merge them into one.

11. **The pool size is a stopgap** (`backend/app/database.py`, marked `shortcut:`). About 6 simultaneous chats fit in
    20 connections. Above that, release the request's connection while the graph runs (open short
    connections before and after it) instead of raising the number again.

## Limits by design

- **Cold starts.** The Modal model scales to zero; the first question after about 5 idle minutes waits 2–3 minutes.
  Opening the chat sends a warm-up ping to shorten this.
- **Free quotas.** Groq's free tier caps daily tokens; when Modal is cold and Groq is exhausted, answers fail.
  Each student is limited to 50 questions per day.
- **Gujlish retrieval** is weaker than English or Gujarati (81.5% vs 96.1% and 94.1% recall@5).
- **Typed quiz answers** are graded by key-word match, not meaning: a correct answer that uses a word the
  textbook answer does not contain is marked wrong.

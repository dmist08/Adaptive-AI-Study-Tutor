# Frontend

React 18 + Vite chat app for the tutor. It signs students in with Firebase, sends questions to the backend,
and renders answers with maths, page citations, quiz cards and weak topics. All answering happens in the
backend; see [../docs/rag-pipeline.md](../docs/rag-pipeline.md).

## Layout

```
src/
  App.jsx                routes: /, /login, /app/chat, /app/library, /app/settings
  firebase.js            Firebase app from VITE_FIREBASE_* (no hard-coded keys)
  api/
    chat.js              POST /api/chat/stream and the SSE reader (token, done, error events)
    client.js            axios instance that adds the Firebase ID token
    sessions.js, tutor.js, documents.js, auth.js
  contexts/
    AuthContext.jsx      Firebase user, Google and email sign-in, backend user sync
    ChatContext.jsx      chats, the active chat, loaded threads, weak topics
    ThemeContext.jsx     light and dark theme
  components/chat/
    ChatView.jsx         transcript, empty state, sending and streaming
    ChatInput.jsx        composer with the study-tools menu (Hint, Quiz, Check my answer)
    ChatMessage.jsx      Markdown + KaTeX answer, inline [n] citations, Sources list, copy button
    QuizCard.jsx         quiz form, grading, saving the attempt
  components/layout/     sidebar (chats grouped by date, weak topics), top bar
  components/pdf/        citation drawer: excerpt and an "Open page N" link
  pages/                 landing, login, chat, library, settings
  utils/
    chatMarkdown.js      merges citation-only bullets ("- [1], [3]") into the line above
    quizGrade.js         lenient grading of typed quiz answers
    citations.js, textbooks.js, pasteSanitizer.js
scripts/verify-ui.cjs    browser checks against a mocked API (Playwright)
```

## How a question flows through the UI

1. A new chat is created on the first message, not when New chat is clicked, so unused chats leave nothing behind.
2. `streamChat` posts the question with the chosen mode and the standard from Settings, then reads the SSE
   stream. The backend checks the answer before it sends anything, so the first token arrives with the whole answer
   ready.
3. The `done` event brings the citations, quiz and verdict. Citation markers `[n]` become links that open the
   Sources list under the answer.
4. A finished quiz is saved with the student's answers on the quiz message, so a reloaded chat shows the
   graded card, and the weak-topics list refreshes.

## Setup

```bash
npm ci
cp .env.example .env     # Firebase web config: Firebase console → Project settings → Your apps
npm run dev              # http://localhost:5174, /api proxied to http://127.0.0.1:8000
```

| Variable | Meaning |
|---|---|
| `VITE_FIREBASE_*` | the six Firebase web-app values; built into the bundle and public by design |
| `VITE_API_TARGET` | backend for the dev proxy, default `http://127.0.0.1:8000` |
| `VITE_MOCK_TUTOR` | `1` answers hint, quiz and check with local mock data (development only) |

In the Firebase console, enable the Google and Email/Password providers and add your domain under
Authentication → Settings → Authorized domains.

## Checks

```bash
npm test             # unit tests (node --test): Markdown citation merging, quiz grading
npm run build        # production bundle in dist/, served by the backend in production
npm run verify:ui    # mocked browser suite; needs a dev server and Chrome (see the script header)
```

Fonts (Inter, Source Serif 4, Noto Sans Gujarati) and icons (lucide-react) are bundled, so the app makes no
requests to Google Fonts or other CDNs.

# Practice Player Single-Container UI Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Redesign the M4 Practice Player UI into a single centered stationery container with a top-left Lesson Stamp (removing the page title, tags, and State Inspector), frameless stacked layout (Audio → Controls → Sentence Rail → word-by-word `______` Input → Mode Switch), while preserving GoF State Pattern #14 (`PlayerUiPermissions`) and all Practice API / keyboard shortcut invariants.

**Architecture:** Replace the 2-column multi-card layout in `PracticePage.tsx` with one centered `StationeryFrame` (`max-w-4xl`) that removes all nested `Card` wrappers across `AudioSegmentController`, `DictationInputBox`, `WordDiffViewer`, and `LessonSummaryPanel`, deletes `StateInspectorBadge`, and upgrades `DictationInputBox` + `clozeUtils` to render frameless underline-per-word (`______`) inputs in both Full Dictation and Cloze modes with smooth `Space` / `Backspace` / arrow / paste navigation between word slots.

**Tech Stack:** React 19, TypeScript 6 (`erasableSyntaxOnly: true`, `verbatimModuleSyntax: true`), Tailwind CSS v4 (Kraft Editorial / Cat Stationery palette), Lucide React, Vitest v5 + React Testing Library (`jsdom`).

**Spec:**
- User redesign requirements (this conversation, 2026-12-02): single large container, remove page title & tags, top-left Lesson Stamp, frameless Audio → Controls → Sentence Rail → frameless word-by-word `______` Input (accepting word-count reveal, no textarea box) → Switch Practice Mode, everything centered, remove State Inspector.
- [PLAN_Dictation_App.md](file:///e:/Academic/Sem%209/SA/dictation-web/PLAN_Dictation_App.md) (§3 #14 State Pattern Player, §4 M4 Practice Player)

## Global Constraints

- **Scope Boundary:** Modify only `frontend/` files (plus this plan file); never edit `backend/` files.
- **Language:** All code, identifiers, comments, tests, and Conventional Commit messages in English.
- **TypeScript 6 Rules:** `erasableSyntaxOnly: true` (no `enum`, no constructor parameter properties) and `verbatimModuleSyntax: true` (`import type` for types).
- **ESLint v10 + `react-hooks` v7:** No synchronous `setState` directly inside `useEffect`; clean up all listeners on unmount.
- **State Pattern Invariant (#14):** Every control enabled/disabled state and feedback/summary visibility must still come exclusively from `permissions: PlayerUiPermissions` — never `switch (stateName)` or manual boolean state combinations.
- **Design System:** Stay within the Kraft Editorial / Cat Stationery tokens (`bg-paper`, `bg-paper-soft`, `bg-paper-warm`, `text-ink`, `text-ink-muted`, `border-line`, `ginger`, `moss`, `brick`, `ochre`) and reuse `StationeryFrame`, `PawStampIcon`, `Badge`, `Button`, `ButtonLink`, `EmptyState`, `LoadingState`.
- **Verification on Windows PowerShell:** Run verification commands from `e:\Academic\Sem 9\SA\dictation-web\frontend` using PowerShell syntax (`; if ($LASTEXITCODE -eq 0) { ... }`, never `&&`).

## Review Focus

1. **Multi-Word Typing & Paste Ergonomics in Underline Word Inputs:** Pressing `Space` after typing a word in slot `i` must advance focus cleanly to slot `i + 1` without triggering Play/Pause; pressing `Backspace` on an empty slot `i` must step focus back to slot `i - 1`; pasting a multi-word phrase into slot `i` must distribute words across subsequent slots (preserving overflow words in the last slot so `extra` word diff still works). *(Pinned in Task 1)*
2. **All-Empty / Whitespace Input Submission Lock:** In both Full Dictation and Cloze modes, typing only spaces or clearing all underline word inputs must emit `''` to `onInputChange` so `permissions.canSubmit` returns to `false` (never allowing an unattempted submission). *(Pinned in Task 1)*
3. **Full Dictation vs. Cloze Punctuation Handling:** Full Dictation (`mode === 'full'`) must render pure frameless `______` slots without leaking surrounding punctuation (`"`, `,`, `!`), whereas Cloze Mode (`mode === 'cloze'`) must keep visible context words and punctuation around blank underline slots. *(Pinned in Task 1)*
4. **DOM Vertical Order & Removal of Legacy Chrome:** Inside the single `StationeryFrame`, Audio must precede Controls, Controls must precede Sentence Rail, Sentence Rail must precede Input, and Input must precede Practice Mode Switch; `Practice Player` heading, lesson tags/badges (`Lesson: ...`, CEFR level, source kind), and `StateInspectorBadge` must not appear anywhere on the page. *(Pinned in Task 3)*
5. **Routing, Loading, 404, Empty & Error States Inside Single Container:** On `/practice/:lessonId`, the top-left Lesson Stamp (`<h1>`) must render immediately (falling back to `lessonId` before `lesson.title` loads or on 404), keeping `Library` nav item active in `AppRouter`, and showing `LoadingState`, `EmptyState` (404 / non-ready / empty sentences), or `sessionError` cleanly inside the single container with a `Back to Library` link. *(Pinned in Task 3)*

---

## File Structure

### Files to Modify
- `frontend/src/features/practice/clozeUtils.ts` — Add `buildWordSlots(sentenceText, mode, clozeIndexes)` and `reconstructWordInput(slots, mode, blankValues)` alongside existing `buildClozeSlots` / `reconstructClozeText`.
- `frontend/src/features/practice/DictationInputBox.tsx` — Replace `<Card>` + `<textarea>` with frameless centered underline `______` word inputs for both Full Dictation and Cloze modes, keyboard navigation (`Space`, `Backspace`, `ArrowLeft`/`ArrowRight`, multi-word paste), centered progressive hints, and centered action buttons.
- `frontend/src/features/practice/AudioSegmentController.tsx` — Remove `<Card>` wrapper; render frameless centered audio progress bar + timestamps, followed by centered transport buttons (`Prev`, `Play`, `Pause`, `Replay`) and centered playback speed pills (`0.5x`–`1.5x`).
- `frontend/src/features/practice/WordDiffViewer.tsx` — Remove `<Card>` wrapper; render centered frameless inline word-diff review section separated by a thin top divider.
- `frontend/src/features/practice/LessonSummaryPanel.tsx` — Remove `<Card>` wrapper; render centered frameless lesson summary inside the single container.
- `frontend/src/pages/PracticePage.tsx` — Consolidate entire page into one centered `StationeryFrame`, replace header/tags with top-left Lesson Stamp + subtle top-right Back link, stack Audio → Controls → Sentence Rail → Input/Feedback/Summary → Practice Mode Switch centered vertically, and remove `StateInspectorBadge` and the 2-column sidebar.
- `frontend/src/features/practice/__tests__/PracticeComponents.test.tsx` — Update component tests for frameless underline inputs, keyboard/paste slot navigation, frameless components, and remove deleted `StateInspectorBadge` suite.
- `frontend/src/pages/__tests__/PracticePage.test.tsx` — Update integration tests for Lesson Stamp, single-container vertical order, word-slot typing, removal of `StateInspectorBadge`/tags, and empty/error states.
- `frontend/src/routes/__tests__/AppRouter.test.tsx` — Update `/practice/demo-lesson-42` route test to assert the Lesson Stamp heading (`demo-lesson-42`) and active `Library` nav item.

### Files to Delete
- `frontend/src/features/practice/StateInspectorBadge.tsx` — Removed per user request (Pattern #14 `PlayerStateMachine` and `PlayerUiPermissions` remain intact under `frontend/src/patterns/state/`).

---

### Task 1: Word-Slot Utilities & Frameless Underline `DictationInputBox`

**Files:**
- Modify: `frontend/src/features/practice/clozeUtils.ts`
- Modify: `frontend/src/features/practice/DictationInputBox.tsx`
- Test: `frontend/src/features/practice/__tests__/PracticeComponents.test.tsx`

**Interfaces:**
- Consumes: `PRACTICE_MODES`, `PracticeMode`, `PracticeHint` from `@/types`; `PlayerUiPermissions`, `PracticeSentence` from `@/patterns/state`.
- Produces in `frontend/src/features/practice/clozeUtils.ts`:
  - Existing exports kept intact: `ClozeSlot`, `buildClozeSlots(sentenceText: string, clozeIndexes: number[]): ClozeSlot[]`, `reconstructClozeText(slots: ClozeSlot[], blankValues: Record<number, string>): string`
  - New exports:
    - `buildWordSlots(sentenceText: string, mode: PracticeMode, clozeIndexes: number[]): ClozeSlot[]` — in `mode === 'full'`, returns one `isBlank: true` slot per alphanumeric word token with `leadingPunctuation: ''` and `trailingPunctuation: ''` (omitting standalone punctuation-only chunks so no punctuation leaks); in `mode === 'cloze'`, delegates to `buildClozeSlots(sentenceText, clozeIndexes)`.
    - `reconstructWordInput(slots: ClozeSlot[], mode: PracticeMode, blankValues: Record<number, string>): string` — returns `''` if every blank slot is empty/whitespace; otherwise in `mode === 'full'` joins trimmed non-empty slot values with `' '`, and in `mode === 'cloze'` delegates to `reconstructClozeText(slots, blankValues)`.
- Produces in `frontend/src/features/practice/DictationInputBox.tsx`:
  - Same `DictationInputBoxProps` signature (zero breaking changes for `PracticePage`), rendering a frameless centered `role="group" aria-label="Dictation input"` container with inline underline `<input type="text">` slots (`border-0 border-b-2 bg-transparent`), zero `<textarea>`, and centered Hints / `Hint` / `Skip` / `Submit Answer` controls.

- [ ] **Step 1: Write failing tests for `buildWordSlots`, `reconstructWordInput`, and frameless underline `DictationInputBox`**

In `frontend/src/features/practice/__tests__/PracticeComponents.test.tsx`, add/update tests asserting:
1. `buildWordSlots('Welcome to "London," friend!', PRACTICE_MODES.FULL, [])` returns 4 slots, all with `isBlank: true`, `leadingPunctuation: ''`, `trailingPunctuation: ''`; `reconstructWordInput` returns `''` when all blanks are empty/whitespace, and `'Welcome to London friend'` when filled.
2. `DictationInputBox` in `mode === PRACTICE_MODES.FULL` renders **no `<textarea>`** (`container.querySelector('textarea') === null`), renders 4 underline textboxes (one per word in `'Welcome to "London," friend!'`), disables all textboxes when `!permissions.canTypeInput`, disables Submit/Skip/Hint strictly by `permissions` + busy flags, and shows progressive hints (`Level 1`, `Level 2`).
3. **Review Focus #1 (Keyboard & Paste Ergonomics):**
   - Typing `'Welcome to '` in word slot 0 advances focus on `Space` to slot 1 and slot 2, emitting `'Welcome to'` via `onInputChange`.
   - Pressing `Backspace` on empty slot 2 moves focus back to slot 1.
   - Pasting `'Welcome to London friend extra'` into slot 0 distributes `'Welcome'`, `'to'`, `'London'`, `'friend extra'` across slots 0–3 and emits `'Welcome to London friend extra'`.
4. **Review Focus #2 (All-Empty Reset):** Clearing the last filled word slot calls `onInputChange('')`.
5. **Review Focus #3 (Cloze Punctuation Preservation):** In `mode === PRACTICE_MODES.CLOZE`, renders only 1 inline underline input for `[2]` while keeping `'Welcome'`, `'to'`, `'"'`, `',"'`, and `'friend!'` visible as plain context text, and emits `'Welcome to "London," friend!'`.

- [ ] **Step 2: Run component tests to verify they fail (RED)**

Run: `Set-Location "e:\Academic\Sem 9\SA\dictation-web\frontend"; npx vitest run src/features/practice/__tests__/PracticeComponents.test.tsx`
Expected: FAIL (`buildWordSlots` / `reconstructWordInput` not exported, and `DictationInputBox` still renders `<textarea>` in full mode).

- [ ] **Step 3: Implement `buildWordSlots`, `reconstructWordInput`, and frameless underline `DictationInputBox`**

1. In `frontend/src/features/practice/clozeUtils.ts`: implement `buildWordSlots` and `reconstructWordInput` per the interface above.
2. In `frontend/src/features/practice/DictationInputBox.tsx`:
   - Remove `<Card>` wrapper and `<textarea>`.
   - Compute `slots = buildWordSlots(sentence.text, mode, sentence.clozeIndexes)` and `editableTokenIndexes = slots.filter(s => s.isBlank).map(s => s.tokenIndex)`.
   - Maintain a `Map<number, HTMLInputElement | null>` ref (`inputRefs`) to focus adjacent blank slots imperatively.
   - Render centered flex-wrap underline slots (`flex flex-wrap items-baseline justify-center gap-x-3 gap-y-4`):
     - Editable slots render frameless underline inputs (`border-0 border-b-2 border-ink/45 bg-transparent px-1 pb-1 text-center font-mono text-base text-ink focus:border-ginger focus:outline-none disabled:cursor-not-allowed disabled:border-ink/20 disabled:text-ink-muted`), sized proportionally (`Math.max(4, Math.min(16, slot.coreWord.length + 1))` `ch`) so the word lengths look like clean stationery blanks `______`.
     - Accessible label: `mode === PRACTICE_MODES.FULL ? \`Word ${blankPos + 1} of ${editableTokenIndexes.length}\` : \`Blank word ${slot.tokenIndex + 1}\``.
   - Implement `onKeyDown` on each slot:
     - Plain `Space` (`!e.ctrlKey && !e.altKey && !e.metaKey && (e.key === ' ' || e.code === 'Space')`): if current slot has non-whitespace text and a next editable slot exists, `e.preventDefault()` and focus the next editable slot. (If empty, `e.preventDefault()` without advancing.)
     - `Backspace` when `currentVal.length === 0` and a previous editable slot exists: `e.preventDefault()` and focus the previous editable slot.
     - `ArrowLeft` when `selectionStart === 0 && selectionEnd === 0`: move to previous editable slot; `ArrowRight` when cursor is at end: move to next editable slot.
     - Plain `Enter`: do not hijack or submit.
   - Implement `onPaste` (and space-split handling in `onChange` when multiple whitespace-separated words arrive in one edit): distribute words sequentially across `editableTokenIndexes` starting at the active slot, placing any remaining overflow words in the final editable slot joined by `' '`, update state, emit `reconstructWordInput(...)`, and focus the last populated slot.
   - Render centered progressive hints strip (when `hints.length > 0`) and centered action row (`Hint (n/3)`, `Skip`, `Submit Answer`) strictly gated by `permissions` + `isSubmitting` / `isLoadingHint`, plus centered subtle shortcut legend (`Ctrl+Space` · `Ctrl+Enter`).

- [ ] **Step 4: Run component tests to verify Task 1 passes (GREEN)**

Run: `Set-Location "e:\Academic\Sem 9\SA\dictation-web\frontend"; npx vitest run src/features/practice/__tests__/PracticeComponents.test.tsx`
Expected: PASS (all `clozeUtils` and `DictationInputBox` tests green).

- [ ] **Step 5: Commit Task 1**

```powershell
git add frontend/src/features/practice/clozeUtils.ts frontend/src/features/practice/DictationInputBox.tsx frontend/src/features/practice/__tests__/PracticeComponents.test.tsx
git commit -m "feat(practice): redesign DictationInputBox with frameless underline word slots"
```

---

### Task 2: Frameless Centered Audio, Diff, Summary Components & Remove `StateInspectorBadge`

**Files:**
- Modify: `frontend/src/features/practice/AudioSegmentController.tsx`
- Modify: `frontend/src/features/practice/WordDiffViewer.tsx`
- Modify: `frontend/src/features/practice/LessonSummaryPanel.tsx`
- Delete: `frontend/src/features/practice/StateInspectorBadge.tsx`
- Test: `frontend/src/features/practice/__tests__/PracticeComponents.test.tsx`

**Interfaces:**
- Consumes: `AudioSegmentControllerProps`, `WordDiffViewerProps`, `LessonSummaryPanelProps` (unchanged prop interfaces so `PracticePage` wiring stays clean).
- Produces:
  - `AudioSegmentController`: frameless centered audio block (`data-testid="practice-audio-section"` containing progress bar + start/elapsed/end timestamps + compact audio-mode label, no outer card/border box) immediately followed by frameless centered controls block (`data-testid="practice-controls-section"` containing `Prev`, `Play`, `Pause`, `Replay` buttons and centered speed pills `0.5x`–`1.5x`).
  - `WordDiffViewer`: frameless centered review block (`data-testid="practice-diff-section"`) separated by a subtle top divider (`border-t border-line/60 pt-5`), displaying score/strategy/skipped badges, centered word-diff chips, centered legend, reference transcript, and centered `Retry Sentence` / `Next Sentence` (`Finish Lesson`) buttons.
  - `LessonSummaryPanel`: frameless centered summary block (`data-testid="practice-summary-section"`) with centered metrics (`Overall Score`, `Completed`, `Skipped`), weakest sentence callout (only when `weakestSentenceIndex !== null`), centered sentence breakdown list, and centered `Back to Library` / `Restart Lesson` buttons.

- [ ] **Step 1: Update `PracticeComponents.test.tsx` to assert frameless layout and remove `StateInspectorBadge` suite**

1. Remove the `StateInspectorBadge` import and `describe('StateInspectorBadge', ...)` block from `PracticeComponents.test.tsx`.
2. In `AudioSegmentController` test: assert `data-testid="practice-audio-section"` and `data-testid="practice-controls-section"` are rendered with no nested `<section>` StationeryFrame card wrapper, and existing permission/speed assertions still pass.
3. In `WordDiffViewer` test: assert `data-testid="practice-diff-section"` renders without a nested `<section>` card frame and all 4 diff op assertions + Retry/Finish button permissions pass.
4. In `LessonSummaryPanel` test: assert `data-testid="practice-summary-section"` renders without a nested `<section>` card frame and score/completed/skipped/weakest/restart assertions pass.

- [ ] **Step 2: Run component tests to verify RED on the new frameless assertions**

Run: `Set-Location "e:\Academic\Sem 9\SA\dictation-web\frontend"; npx vitest run src/features/practice/__tests__/PracticeComponents.test.tsx`
Expected: FAIL (`practice-audio-section`, `practice-diff-section`, `practice-summary-section` not found yet).

- [ ] **Step 3: Refactor `AudioSegmentController`, `WordDiffViewer`, `LessonSummaryPanel` to frameless centered sections and delete `StateInspectorBadge.tsx`**

1. `AudioSegmentController.tsx`: remove `<Card>` wrapper and bordered timeline box; render centered `div[data-testid="practice-audio-section"]` (`mx-auto w-full max-w-xl space-y-2`) with start/elapsed/end timestamps, sleek `role="progressbar"`, and compact audio-mode label (`Studio Audio` / `Speech Synth`); render centered `div[data-testid="practice-controls-section"]` (`flex flex-col items-center gap-3`) with transport buttons row (`Prev`, `Play`, `Pause`, `Replay` strictly gated by `permissions`) and centered speed pill group (`0.5x`–`1.5x`).
2. `WordDiffViewer.tsx`: remove `<Card>` wrapper; render centered `div[data-testid="practice-diff-section"]` (`mx-auto w-full max-w-2xl space-y-4 border-t border-line/60 pt-5 text-center`) with centered header badges, centered word-diff token flex wrap, centered legend, subtle centered reference transcript, and centered `Retry Sentence` + `Next Sentence`/`Finish Lesson` buttons.
3. `LessonSummaryPanel.tsx`: remove `<Card>` wrapper; render centered `div[data-testid="practice-summary-section"]` (`mx-auto w-full max-w-2xl space-y-5 text-center`) keeping `data-testid="summary-overall-score"`, `data-testid="summary-completed-count"`, `data-testid="summary-skipped-count"`, weakest sentence callout, sentence breakdown, and centered `Back to Library` + `Restart Lesson` actions.
4. Delete `frontend/src/features/practice/StateInspectorBadge.tsx`.

- [ ] **Step 4: Run component tests to verify Task 2 passes (GREEN)**

Run: `Set-Location "e:\Academic\Sem 9\SA\dictation-web\frontend"; npx vitest run src/features/practice/__tests__/PracticeComponents.test.tsx`
Expected: PASS (all component tests green).

- [ ] **Step 5: Commit Task 2**

```powershell
git add -A frontend/src/features/practice/AudioSegmentController.tsx frontend/src/features/practice/WordDiffViewer.tsx frontend/src/features/practice/LessonSummaryPanel.tsx frontend/src/features/practice/StateInspectorBadge.tsx frontend/src/features/practice/__tests__/PracticeComponents.test.tsx
git commit -m "feat(practice): make audio, diff, and summary components frameless and remove StateInspectorBadge"
```

---

### Task 3: Single-Container `PracticePage` Redesign, Lesson Stamp & Route Tests

**Files:**
- Modify: `frontend/src/pages/PracticePage.tsx`
- Modify: `frontend/src/pages/__tests__/PracticePage.test.tsx`
- Modify: `frontend/src/routes/__tests__/AppRouter.test.tsx`

**Interfaces:**
- Consumes: `StationeryFrame`, `PawStampIcon`, `Button`, `ButtonLink`, `EmptyState`, `LoadingState`, `usePlayerStateMachine`, frameless `AudioSegmentController`, `DictationInputBox`, `WordDiffViewer`, `LessonSummaryPanel`.
- Produces: Single centered `StationeryFrame` (`data-testid="practice-container"`, `mx-auto w-full max-w-4xl`) containing:
  - Top bar inside container (`flex items-start justify-between gap-4`):
    - Top-left **Lesson Stamp** (`<h1 data-testid="lesson-stamp">`): rotated rubber-stamp badge (`inline-flex items-center gap-2 -rotate-1 rounded-sm border-2 border-dashed border-ginger/70 bg-ginger/8 px-3.5 py-1.5 font-display text-xl font-bold uppercase tracking-wider text-ginger-deep shadow-xs sm:text-2xl`) with `PawStampIcon` and text `{lesson?.title ?? lessonId ?? 'Practice'}`.
    - Top-right subtle `Back to Library` `ButtonLink` (`variant="ghost"`, `size="sm"`).
  - Centered workspace body (when ready lesson loaded, stacked in exact vertical order):
    1. `AudioSegmentController` (`practice-audio-section` → `practice-controls-section`)
    2. Sentence Rail (`data-testid="practice-sentence-rail"`, centered flex-wrap pills `1..N`, disabled when `permissions.showLessonSummary || isSubmitting || isFinishing`)
    3. Main interactive region:
       - `DictationInputBox` (`!permissions.showLessonSummary`)
       - `WordDiffViewer` (`permissions.showFeedbackDiff && snapshot.currentResult`)
       - `LessonSummaryPanel` (`permissions.showLessonSummary`)
    4. Practice Mode Switch footer (`data-testid="practice-mode-switch"`, centered flex-wrap bar separated by `border-t border-line/50 pt-5` containing `Full Dictation` / `Cloze Mode` toggle pills, compact `Scoring strategy` select, and compact `Cloze difficulty` select).
  - Keyboard shortcuts (`Ctrl+Space`, `Ctrl+Enter`) guarded with `if (isStartingSession || event.repeat) return` while never intercepting plain `Space` or `Enter`.

- [ ] **Step 1: Write failing integration & router tests for the redesigned `PracticePage`**

1. In `frontend/src/pages/__tests__/PracticePage.test.tsx`:
   - Test 1 (`loads mock lesson daily-coffee-talk inside a single container with Lesson Stamp and no page title, tags, or State Inspector`):
     - Assert `screen.getByTestId('practice-container')` is present.
     - Assert `screen.getByTestId('lesson-stamp')` displays `/ordering coffee like a local in london/i` (and initially renders `daily-coffee-talk` as stamp fallback).
     - Assert `screen.queryByRole('heading', { name: /practice player/i })` is `null`, `screen.queryByText(/lesson: daily-coffee-talk/i)` is `null`, `screen.queryByText(/state inspector/i)` is `null`, `screen.queryByText('IdleState')` is `null`.
     - **Review Focus #4 (DOM Order):** Assert `Node.DOCUMENT_POSITION_FOLLOWING` holds strictly in order:
       `practice-audio-section` → `practice-controls-section` → `practice-sentence-rail` → `Dictation input` group → `practice-mode-switch`.
   - Test 2 (`full end-to-end practice lifecycle`):
     - Click Play (`Play sentence` disabled, `Pause playback` enabled via `PlayerUiPermissions`) → click Pause → type `'Morning could I grab a medium oat flat white to go please'` starting in word slot 0 (verifying seamless `Space`-separated typing!) → click `Submit Answer` → `Accuracy Review` visible → click `Retry Sentence` → click `Skip` → advance through sentences 2–4 → `Lesson Complete` visible → click `Restart Lesson` → sentence 1 active & `Play sentence` enabled.
   - Test 3 (`switches to Cloze Mode and Scoring Strategy`): click `Cloze Mode`, verify Cloze context words + blank inputs render, select `hard` difficulty and `levenshtein` strategy.
   - Test 4 (**Review Focus #5 — 404 & empty-sentence lessons**): verify `/practice/non-existent-lesson` renders `lesson-stamp` (`non-existent-lesson`) + `Could not load lesson` + `Back to Library` inside `practice-container`; verify empty-sentence lesson renders `lesson-stamp` (`Empty Draft Lesson`) + `No sentences available yet` inside `practice-container`.
   - Test 5 (`keyboard shortcuts vs plain Space/Enter`): `Ctrl+Space` starts and pauses playback; typing plain `Space` and `Enter` in word slot inputs advances slots / keeps waiting state without triggering Play or Submit; `Ctrl+Enter` submits and advances to sentence 2.
   - Test 6 (`sessionError retry`): preserves the retry-session regression test cleanly inside the single container.
2. In `frontend/src/routes/__tests__/AppRouter.test.tsx`:
   - Update `keeps Library nav item active on Practice Player and Create Lesson subroutes`: assert `screen.getByTestId('lesson-stamp')` has text `demo-lesson-42`, `screen.queryByRole('heading', { name: /practice player/i })` is `null`, `container.querySelectorAll('a button')` has length `0`, and `Library` nav link has active classes (`font-bold`, `text-ginger-deep`).

- [ ] **Step 2: Run `PracticePage.test.tsx` and `AppRouter.test.tsx` to verify RED**

Run: `Set-Location "e:\Academic\Sem 9\SA\dictation-web\frontend"; npx vitest run src/pages/__tests__/PracticePage.test.tsx src/routes/__tests__/AppRouter.test.tsx`
Expected: FAIL against the old multi-card `PracticePage.tsx`.

- [ ] **Step 3: Implement the redesigned single-container `PracticePage.tsx`**

- Remove `StateInspectorBadge` import, outer `<h1>Practice Player</h1>` header bar, tags/badges, and 2-column grid.
- Render one centered `<StationeryFrame data-testid="practice-container" className="mx-auto w-full max-w-4xl" innerClassName="px-6 py-7 sm:px-10 sm:py-9">`.
- Render the top-left Lesson Stamp (`<h1 data-testid="lesson-stamp">`) + subtle top-right `Back to Library` link.
- Render centered `LoadingState`, `EmptyState`, `sessionError` banner, or the centered stacked practice workspace (`AudioSegmentController` → Sentence Rail → `DictationInputBox` / `WordDiffViewer` / `LessonSummaryPanel` → Practice Mode Switch footer).
- Guard `Ctrl+Space` / `Ctrl+Enter` with `if (isStartingSession || event.repeat) return`.

- [ ] **Step 4: Run full verification gate (`lint`, `build`, `test`)**

Run:
```powershell
Set-Location "e:\Academic\Sem 9\SA\dictation-web\frontend"
npm run lint
if ($LASTEXITCODE -eq 0) { npm run build }
if ($LASTEXITCODE -eq 0) { npm run test }
```
Expected:
- `eslint .` exits `0` (`0` errors, `0` warnings).
- `tsc -b && vite build` exits `0`.
- `vitest run` exits `0` (all test files green, `0` failures).

- [ ] **Step 5: Commit Task 3**

```powershell
git add frontend/src/pages/PracticePage.tsx frontend/src/pages/__tests__/PracticePage.test.tsx frontend/src/routes/__tests__/AppRouter.test.tsx
git commit -m "feat(practice): redesign PracticePage into single centered stationery container"
```

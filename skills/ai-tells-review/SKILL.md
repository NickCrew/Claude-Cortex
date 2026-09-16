---
name: ai-tells-review
description: "Use when public prose still sounds machine-written after ai-tells-scan. Complements ai-tells-scan's mechanical pass with structural judgment: rhythm, hedging, rhetorical reflexes, and performative emphasis. Trigger on 'review for AI tells,' 'does this read AI,' 'strip the AI smell,' or 'make this less AI.'"
tags:
  - writing
  - editing
  - prose
  - documentation
  - ai-tells
  - review
triggers:
  - review for AI tells
  - does this read AI
  - strip the AI smell
  - still reads AI after scan
  - structural prose review
  - rewrite AI-sounding prose
keywords:
  - AI smell
  - structural review
  - prose rhythm
  - rhetorical reflexes
  - hedging
---

# AI Tells: Structural Review

A judgment-based pass that catches what the surface scan misses, starting with whether the document answers the reader's question at all. Cite each finding, name the family, suggest a fix-direction, then offer the appropriate rewrite or rebuild.

## When To Use

- Public-facing artifacts: READMEs, shipped docs, blog posts, release notes
- Decision briefs, proposals, and plans written in response to a specific ask
- Technical writing where the prose itself is the deliverable
- After `ai-tells-scan` has already stripped the obvious tokens
- When a draft "reads AI" but you can't articulate why
- Before publishing anything Nick wouldn't want attributed to a machine

Skip when the user only wants the mechanical pass (`ai-tells-scan` is enough).

## Workflow

1. **Read the artifact end to end.** Don't pattern-match line by line yet. Get the reader, purpose, claim, rhythm, and shape first.
2. **Run the Reader Check.** If any answer is missing from the document, return `wrong-artifact` and stop. Do not continue to the prose rubric.
3. **Run the five-family rubric.** For each tell found, note the line(s), family, why it reads as a tell, and fix-direction.
4. **Produce the findings report** in the structure under "Output Shape."
5. **Offer a rewrite** only for `reads-clean`, `minor-tells`, `reads-AI`, or `reads-very-AI` results. If the verdict is `wrong-artifact`, offer a rebuild instead.
6. **Wait for consent before editing.** A prose rewrite preserves the document's structure and claims. A `wrong-artifact` rebuild does not, so treat it as a separate edit.

The user can stop at the report. Don't rewrite without explicit consent.

## Pre-Flight: The Reader Check

Answer these three questions in one line each. Use only what the document says. If any answer cannot be supported from the document, stop and report that failure before reviewing the prose.

1. **Who asked for this, and what did they ask?** Name one reader and use their words when available.
2. **Where does the document answer them?** Cite the section. If the answer is spread across the document, say so.
3. **What is the single load-bearing claim, and where does it appear?** If the reader has to assemble the claim from separate sections, the claim is not in the document.

A failure on question 2 or 3 is a content problem, not a prose problem. A polished document that answers the wrong question must not receive `reads-clean`.

## The Five-Family Rubric

### 1. Structural Reflexes

Default shapes the model reaches for regardless of fit.

- **Aphoristic closer.** Sentence trying to land like a punchline at the end of a section. Examples: "Premature alerts produce numbness." / "the auditor is always ahead." / "No artefact, no promotion." _Fix-direction:_ end on the substantive point, not the epigram.
- **Definitional opener.** Every section starts "X is a Y that…" even when X was already established. _Fix-direction:_ start with the action or the question instead.
- **Echo paragraph.** Paragraph N+1 restates paragraph N with synonyms. _Fix-direction:_ delete one. Usually the second.
- **Summary-of-summary closer.** "In essence…" / "Ultimately…" wrapping up what was just said. _Fix-direction:_ delete the closer; the section already ended.
- **Over-signposting.** "There are three things to consider. First…" when headers already do this. _Fix-direction:_ delete the meta-narration.
- **Self-narration.** Prose commenting on what the doc is doing: "That's the dashboard's reason for existing." / "(this is where we start)" inside a diagram. _Fix-direction:_ let the doc do the thing instead of describing itself.
- **Decision-stamp formality.** `**Decided 2026-05-18:**` court-ruling style in personal notes. _Fix-direction:_ drop the stamp; state the decision in prose.
- **Labeled callback scheme.** Q1–Q6, Layer 1/2/3, deliberately numbered cross-refs in a doc that didn't need them. _Fix-direction:_ use names, not numbers; let prose carry the references.

### 2. Tonal Hedging

The model softens and balances by default, regardless of whether the topic warrants it.

- **Manufactured both-sidesing.** "However" / "That said" inserted to fake balance the topic doesn't need. _Fix-direction:_ state the position; delete the hedge.
- **"Worth noting" filler.** Hedge phrases delaying the actual claim. _Fix-direction:_ delete and lead with the claim.
- **Reassuring middle.** "This is normal / expected / fine" inserted where no one was worried. _Fix-direction:_ delete unless the reader is genuinely likely to be alarmed.
- **Equivocation-as-wisdom.** "It depends" expanded into a fake decision framework. _Fix-direction:_ if there's a real answer, give it. If it depends, name the _one or two_ axes that actually matter.
- **Earnest-explainer parentheticals.** "(verified 2026-05-18)" / "(modulo any drift)" / "(per CLAUDE.md)" cross-refs everywhere. _Fix-direction:_ trust the reader; integrate critical context into the sentence or delete the parenthetical.

### 3. Performative Emphasis

Signaling importance instead of being clear.

- **Concept-puffing.** Capitalizing ordinary words to make them feel like Concepts. _Fix-direction:_ lowercase unless it's a proper noun or term-of-art.
- **Empty positive adverbs.** "elegantly," "seamlessly," "gracefully" attached to verbs. _Fix-direction:_ delete the adverb. If the property matters, name it.
- **Performative TL;DR.** "Short answer:" decorating a response that wasn't long. _Fix-direction:_ delete the label; the answer is the answer.
- **Aspirational close.** Ending on what _could_ / _might_ be done: forward-looking platitude. _Fix-direction:_ end on what was done, or on the next concrete step.
- **Contrastive bold.** "This is not X: it's Y" / mirrored "Why not pure JSON: / Why not pure scriptblocks:" sections. _Fix-direction:_ state the position directly. Delete the foil unless someone actually argued for it.
- **Italicized rhetorical emphasis.** Italics on ordinary words for tone, not for terms. _Fix-direction:_ delete italics; if emphasis is essential, restructure the sentence.

### 4. Rhythm Patterns

The cadence itself is the tell.

- **Uniform sentence length.** Paragraphs where every sentence lands at ~15 words. _Fix-direction:_ combine two short sentences into one long one, or break a long one into two short ones. Vary deliberately.
- **Gerund cascade.** "Building on this… Taking this further… Considering these factors…" _Fix-direction:_ rewrite as concrete actions with subjects.
- **Paragraph-level parallelism.** Every paragraph opens with the same grammatical shape. _Fix-direction:_ vary the openers: start one with a question, one with the subject, one with the verb.
- **Coined-phrase tic.** A minted phrase repeated 3+ times across the doc ("proves the framework" / "earns its place" / "5-second glance"). _Fix-direction:_ keep the first use; rephrase the rest.
- **Tricolon cadence at scale.** Not just one three-item list: every list is three items, every emphasized sentence has three clauses. _Fix-direction:_ break the pattern. Use twos and fours when they fit.

### 5. Document-Shape Reflexes

Default artifact shapes can survive every prose pass because the sentences themselves are fine. Family 5 findings are disqualifying: return `wrong-artifact` and do not report prose findings that a rebuild will remove.

- **Template completion.** Every section a document of this type "should" have appears at roughly equal depth. Human documents are lumpy because the author goes long where the evidence is strong and skips what adds nothing. _Fix-direction:_ delete sections that exist only because the template called for them. Let the remainder be uneven.
- **Scaffolding exceeding substance.** Decision owners, deadlines, proof gates, review dates, options, and guardrails outweigh the actual reason. _Fix-direction:_ compare the words spent on apparatus with the words spent on the argument. Cut until the reason is the longest part.
- **Straw option.** An options table includes candidates nobody proposed so the document can reject them. _Fix-direction:_ delete every option that was never on the table. If one remains, there was no decision to stage and the table should go.
- **Scope bleed.** Adjacent material appears because it came up in the conversation, not because the document needs it. The test is whether the reader would call it a different conversation. _Fix-direction:_ move it to a separate document. Adjacent and correct is still wrong.
- **Unreconciled counts.** Different sections count the same kind of thing differently without explaining what distinguishes the populations. _Fix-direction:_ reconcile the counts or label each population. If readers cannot square two numbers, they stop trusting all of them.
- **Invented metadata.** Template fields contain plausible but unsourced values for request origin, prepared-for, revision, decision owner, or classification. _Fix-direction:_ verify each field and delete any that cannot be sourced.
- **Position restated to its holder.** A section formally summarizes the reader's own argument back to them at greater length than they used. _Fix-direction:_ delete it. Cite the reader in one sentence only when the document depends on their position.
- **Genre mismatch.** Someone asks a question and receives an artifact: "Can we enable this?" becomes a decision brief with proof gates. _Fix-direction:_ answer in the form asked, then ask whether a formal artifact is wanted separately.
- **Argument by apparatus.** The structure implies a case the text never makes. Gates, boundaries, and dates surround a claim that appears nowhere. _Fix-direction:_ write the claim in one paragraph, then keep only the apparatus it still needs.

---

## Output Shape

Produce the report in this structure. Cite line numbers when feasible.

Verdicts: `reads-clean | minor-tells | reads-AI | reads-very-AI | wrong-artifact`

```markdown
# AI Tells Review: <doc-name>

**Verdict:** <reads-clean | minor-tells | reads-AI | reads-very-AI>

## Reader Check

1. **Reader and ask:** <one line>
2. **Where the document answers it:** <one line with section>
3. **Load-bearing claim:** <one line with claim and location>

## Findings

### Family 1: Structural Reflexes

- **Line 42**: Aphoristic closer: "Premature alerts produce numbness."
  _Fix-direction:_ end the section on the substantive point about alert volume, not the epigram.
- **Line 88**: Self-narration: "That's the dashboard's reason for existing."
  _Fix-direction:_ delete; the preceding paragraph already established this.

### Family 2: Tonal Hedging

- **Line 17, 34, 61**: Earnest-explainer parentheticals: "(per CLAUDE.md)", "(modulo any drift)", "(verified 2026-05-18)"
  _Fix-direction:_ drop all three. If timestamps matter, put them in a footer; otherwise delete.

### Family 3: Performative Emphasis

- **Line 12**: Contrastive bold: "This is not a generic 'service health' dashboard: every panel earns its place..."
  _Fix-direction:_ lead with what the dashboard is, not what it isn't.

### Family 4: Rhythm Patterns

- **Throughout**: Coined-phrase tic: "proves the framework" appears 3 times in rows 1, 2, and 5.
  _Fix-direction:_ keep the first; rephrase the second and third.

## Summary

<2-3 sentence assessment of which families dominate and what kind of pass would help most>

## Offer

Want me to do a rewrite pass that addresses these? I'll preserve structure
and content; only the prose changes.
```

Use `wrong-artifact` alone when the Reader Check fails or Family 5 applies. Do not include prose findings, since a rebuild will invalidate them.

```markdown
# AI Tells Review: <doc-name>

**Verdict:** wrong-artifact

## Reader Check

1. **Reader and ask:** <answer or missing>
2. **Where the document answers it:** <section, spread across the document, or missing>
3. **Load-bearing claim:** <claim and location, or missing>

## Why Review Stopped

<Name the Reader Check failure or Family 5 reflex and the rebuild direction.>

## Offer

Want me to rebuild this around the reader's actual question and the claim they need?
```

## Rewrite Constraints

For verdicts other than `wrong-artifact`, if the user accepts the rewrite offer:

- **Preserve all structural elements.** Headings, code blocks, tables, lists: leave the skeleton alone.
- **Preserve all factual claims.** Don't add new content; don't drop content. Only rephrase.
- **Preserve technical precision.** Don't soften "FIPS 140-2 compliant" into "secure"; don't turn "Postgres 14" into "the database."
- **Vary cadence deliberately.** If the original was uniform, mix sentence lengths. If parallel, vary openers.
- **Show the diff at the end.** Brief summary of what changed and why, organized by family. Not a line-by-line; a 3-5 bullet summary.

For `wrong-artifact`, do not preserve the existing skeleton. Confirm the actual reader, ask, and load-bearing claim from source material before rebuilding. Remove adjacent material rather than polishing it, and do not invent missing attribution or metadata.

## Commit Handling

- This rewrite is prose polish, not a unit of work in its own right. Never create a new commit whose sole purpose is an AI-tells rewrite.
- If the file already has an in-flight change (staged, or part of the task's working diff), fold the rewrite into that same change rather than adding a separate commit.
- If the rewrite targets a file with no in-flight change to fold into and a commit is genuinely unavoidable, stop and ask the user how they want it committed rather than committing autonomously.
- Commit messages must never reference this pass, in the subject or body. Describe only the substantive content change, if any. Ideally there is no record that a tells review ran.

## What This Skill Does Not Do

- Replace `ai-tells-scan` for the surface pass (run that first, or accept that obvious tells will appear in the report).
- Add a target voice. For voice work (Nick's voice, brand voice), use `nick-voice` or the brand's voice skill after this pass.
- Verify factual claims. Use `doc-claim-validator` for that.
- Perform a broad information-architecture or completeness audit after the Reader Check passes. Use `doc-architecture-review` or `doc-completeness-audit` for that.

This skill catches machine fingerprints in both prose and artifact shape.

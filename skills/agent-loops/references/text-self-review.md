# Fast Text Self-Review

Use this as a quick mechanical pass over added or edited human-facing text. Every
in-scope finding is a required fix. Re-scan after each rewrite until clean.

Literal examples in this reference, exact quotations, commands, identifiers, and
machine-oriented fixture data are not findings.

## Punctuation

- Replace em dashes that connect clauses with a period, comma, colon, or parentheses.
- Use plain ASCII quotes when the surrounding file uses plain ASCII.
- Remove ellipses used only for dramatic pauses in technical prose.

## Sentence Openers

Delete stock openers when the sentence works without them:

- "Importantly," "Notably," "Crucially," or "Interestingly,"
- "Furthermore," "Moreover," or "Additionally,"
- "It's worth noting that" or "It bears mentioning"
- "In essence," "Ultimately," or "At its core"
- "In conclusion," "To summarize," or "In summary"
- Sycophantic acknowledgements such as "Great question!"

## Vocabulary

Rewrite these words and phrases with specific language:

- `delve`
- `leverage` used as a verb
- `robust`, `comprehensive`, `seamless`, or `streamlined`
- `cutting-edge`, `innovative`, or `state-of-the-art`
- `elegantly`, `seamlessly`, or `gracefully`
- `modulo` outside mathematical prose
- `stakeholders` when the people or roles can be named
- `passionate about`, `excited to`, or `thrilled to`
- `at the end of the day`, `move the needle`, `circle back`, or `align on`

## Structural Reflexes

- Remove default three-item lists when the content naturally needs a different count.
- Rewrite mirrored "not X, but Y" constructions that manufacture contrast.
- Remove formal decision stamps from ordinary notes.
- Delete self-narration that explains what the text is doing.
- State criticism directly instead of using a compliment sandwich.
- Delete repeated sentences that restate the same point.
- Rephrase coined expressions repeated three or more times.

## Visual Reflexes

- Replace ASCII box diagrams containing more than two boxes with Mermaid or concise prose.
- Reserve italics for terms and titles, not rhetorical emphasis.
- Use bold for scannable structure, not emphasis in every paragraph.

## Completion Rule

Do not defer or merely report a finding. Fix it, then run this pass again. Commit
messages must describe only the substantive change and must not mention this scan.

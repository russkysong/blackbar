# Counsel workflow

How to use Blackbar when redacting before cloud AI (ChatGPT, Claude, translation tools, etc.).

## 1. Keep the file local

Run `redactor serve` on your machine. Upload only to `127.0.0.1`. Nothing is sent to Blackbar servers — there is no cloud product path for the document content.

## 2. Detect and review

After upload, **Standard detection** runs automatically (regex, contract structure, English NER). Use **Find more** only when you want Thorough (extra local detectors such as GLiNER); it can add noise.

Treat every finding as a **proposal**:

- **Accept** what must not leave the firm  
- **Reject** false positives  
- **Search-and-redact** for matter-specific terms  
- Draw **manual boxes** for anything OCR or detectors miss  

High-sensitivity items (SSNs, cards, email, phone) are safe to bulk-accept; low-confidence names need eyes on.

## 3. Finish review before export

By default the UI expects **no pending proposals**. Export checks that accepted occurrences were removed using independent extractors. This does not prove that detection found every sensitive item: review the whole document. Editing decisions, boxes, replacements, or style requires a new export. PDF attachments, bookmarks, links, and annotations are removed from the output.

## 4. Choose a style

| Style | Use when |
|-------|----------|
| Black out | Default visual redaction |
| Label | Need readable labels (Person 1) for the model |
| Replace | Need realistic stand-in text; keep the legend offline |

## 5. What to send to cloud AI

1. Prefer the **redacted PDF proof**  
2. **Never** upload the **manifest or legend** (both contain original sensitive text)
3. Prefer PDF over the censored Office file for external tools  
4. Keep the full manifest and any legend in private matter records. The UI requires acknowledgement before revealing these downloads.
5. Use the **verification receipt** if you need a shareable record of the checks. It contains the output PDF hash and review counts, with no original text or filename. It is not a guarantee that all sensitive content was detected.

## 6. When you are done

Use **New** in the top bar to leave the matter and wipe the local session directory for that document.

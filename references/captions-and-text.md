# Captions and text graphics

Verified on Premiere Pro 26.5.x.

## Caption text

- Text is in `CaptionDataClipTrackItem/BlockVector/BlockVectorItem` →
  `Block/FormattedTextData` (base64). Layout: u32 header = total length − 12,
  fixed style bytes, then the text as u32 length + UTF-8 (`\r` = line break)
  + NUL, padded to 4 bytes. Rebuilding with another string reproduced
  Premiere's own bytes in 46 074 of 46 074 comparisons
  (`prproj.blob_parse` / `blob_rebuild`).
- **Deduplication:** identical blobs are stored once. Other blocks carry the
  same `BinaryHash` with an *empty* element. Always resolve by hash when
  reading (`Proj.block_raw`), or half the captions look blank.
- `BinaryHash` = 24 hex of an unknown digest + 8 hex of (length + 12). It is not
  md5 / sha1 / sha256 / crc32 of the raw bytes. A regenerated value in the same
  shape (`prproj.blob_hash`: md5[:24] + size) is accepted by Premiere 26.5.
  Keep identical new blobs on one hash, as Premiere does.
- Track language: `CaptionDataClipTrack/LanguageCodeISO` (`en-us`, `fr-ca`).
- The UXP API cannot read or set caption text, so this is a file edit.
- No superscript, baseline shift or per-character size in captions. Unicode
  modifier letters (for example `ʳ` U+02B3) render only if the font has the
  glyph; otherwise Premiere falls back to a system font for that character.

### Translating or rewriting captions across sequences

Recipe that produced 36 translated sequences (164 graphics swapped, 312
captions rewritten) with no manual timeline work:

1. Parse the project; inventory sequences, graphic clips, caption text.
2. Produce a review workbook: graphics old → new per clip, captions old → new
   per item, with flags for split and near-match lines. A person approves it.
   Build a plan JSON from the approved workbook.
3. UXP panel: create the target bins, clone each source sequence, rename, file
   it. Save and close.
4. Python on the saved file: per target sequence, Replace-With-Clip each
   graphic by (track, start, old path), rebuild each caption blob with the new
   text matched by normalised old text and nearest start time, set the track
   language. Dry run first; refuse to write if any planned item was not found.
5. Re-verify the written file for leftovers of the old language, then spot
   check one sequence per aspect ratio in Premiere.

## Caption fonts

Tool: `scripts/caption_font.py PROJECT --from OLD --to NEW [--dry-run] --out NEW.prproj`.

- The font is the **PostScript name** inside the same blob (offset 228 or 248
  depending on layout; u32 length + name + NUL, padded to 4), referenced by a
  uoffset immediately before it. The caption track's
  `CaptionDataTemplateStyle` blob holds the same string.
- It can be swapped in place only when old and new names pad to the same block
  size (a 20-character and a 22-character name both pad to 28). The tool
  checks and refuses otherwise. A name that pads differently needs a relocated
  string at the tail of the buffer (not built).
- Verified: 585 captions + 72 track styles in one pass, byte-identical to
  captions changed by hand in Premiere.
- Two installs of "the same" font can have different PostScript names (a free
  download versus the Adobe Fonts activation). Premiere stores the PostScript
  name, so they are different fonts to it.
- `system_profiler SPFontsDataType` does not list Adobe Fonts. Walk
  `~/Library/Application Support/Adobe/CoreSync/plugins/livetype/` with
  fontTools to read their names.

## Text graphics

Tool: `scripts/gfx_text.py PROJECT --sequence NAME`.

- `VideoFilterComponent` `AE.ADBE Text` → param `Source Text` →
  `StartKeyframeValue` is base64. The text runs appear as plain UTF-8 inside
  it, next to font PostScript names (`ArialMT`).
- **Deduplicated too:** a repeated graphic's `Source Text` has an empty
  `StartKeyframeValue` with only a `BinaryHash`. Look the blob up by hash.

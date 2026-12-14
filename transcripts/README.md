# Meeting transcripts

Place Word transcript files in this directory using this format:

```text
YYYY-MM-DD_short-meeting-name.docx
```

For example, `2026-11-17_project-status-meeting.docx`.

Each Word document is treated as one meeting episode. Keep speaker names and
timestamps in the document so they remain part of the extracted text. The
application reads documents only; it never modifies the source files.

Microsoft Word temporary files beginning with `~$` are ignored. Real transcript
files are intentionally excluded from source control.

The reader extracts standard paragraphs and table cell text. Header, footer,
image, comment, text-box, metadata, and embedded-object content may not be
extracted. Review the extraction behavior and use the dry-run command before
ingestion:

```powershell
python -m src.ingest_transcripts --all --dry-run
```

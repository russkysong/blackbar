"""HTML and Markdown formats (Wave W4).

Text-based documents handled through the same censored-replacement + mandatory
PDF-proof pipeline as Office formats (see redactor.office.service): detection
runs over canonical visible text, edits are offset-exact, the export gate
verifies the proof and the censored file are extraction-safe.
"""

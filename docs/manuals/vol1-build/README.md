# BRT 360 Bookshelf - Volume 1 (Functional Guide) build

Builds `BRT360_Vol1_Functional_Guide_<release>.pdf` in the BlueRose Technologies template.

- `src/*.md` - hand-written chapters (Parts 1, 2, 4 and the glossary); `src/00-about.html` - About this book.
- `gen.py` + `process_text.py` - Part 3 (one chapter per process), the end-to-end test scenarios and Appendix A,
  generated from `data/catalog.json` (GET /api/intents/catalog) and `data/lifecycle_next.json`
  (app.crm_core.lifecycle_service.DEFAULT_STATE_MODELS + app.intent_engine.copilot._NEXT).
- `figs/` - screenshots; `style.css` - the template.

To rebuild after a release: refresh the two data files from the running build, update `RELEASE`, `SCHEMA` and
`SNAPSHOT` in build.py, edit the chapters that changed, then `python build.py` (needs Python with markdown,
pymupdf and playwright + Chromium).

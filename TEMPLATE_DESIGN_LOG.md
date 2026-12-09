# Template Design Log

Design sync target: app/templates/public/index.html palette/tokens via app/templates/accounts/_base.html + app/static/app/tokens.css
Palette: --bg #080909, --panel #111313, --gold #c6a15b, --gold2 #e5c987, --cream #f1ede4, --muted #aaa9a3
Fonts: Vazirmatn (sans), Noto Nastaliq Urdu (nast)

## Changes
- 2026-12-09: cases/client_list.html — wrapped list in .case-list, muted metadata, archive-empty empty state. Linked from client nav (cases_client:case_list).
- 2026-12-09: cases/client_detail.html, cases/panel_detail.html — replaced undefined .case-facts with defined .archive-facts.

# What the owner approved from the 10-repo review (30.11.2026)

| # | Repo | Decision | What we're doing | Status |
|---|---|---|---|---|
| 1 | openfilm | take all 6 + prompts | "show the agent", collapsed agent log, live edits/assets, inspector touches; human overrides + locks; prompts | 3 agents running |
| 2 | lemo-opuscar | take it | our own style catalogue (card: description, reference frame, demo, prompt) as assistant context; "one frame first"; user styles kept separately | after #1 |
| 3 | ffmpeg-skill (MIT) | take it | MCP: ~12 core tools by default; MCP prompts as scenarios; tools report what they did NOT check; contact sheet with safe zones + platform check; silence/filler words + beat cuts | after #1 |
| 4 | anything2explainer (NC, ideas only) | take it | explainers: 4 approval points (text before voiceover); a source for every number; bad/good frame pairs for the critic; QC per chapter → fixes → re-check | done 30.11: `app/explainer_gates.py`, `explainer_sources.py`, `explainer_qc.py`, `docs/explainers/contrast/` |
| 5 | FreeVideo (pipeline, no weights) | everything incl. paid | tail 0.7 s, prompt per part, continuity table, lint, take auto-check, cut by default + film's first-frame anchor; paid: turn-based character sheet, takes + Gemini scoring | agent running |
| 6 | manimgx | the idea | 'formula/chart/diagram' layer type for explainers; layout check before render (overlaps, out of frame) for graphics | after #1 |
| 7 | video-talkcraft (NC, ideas only) | the ideas | 'known pitfalls' field on template/effect cards; anchor 'on word X'; voice_trim of filler words using the script; detectors for faces under the platform UI and frozen stretches; acceptance = auto-checks + 1 review, ≤3 rounds | after #1 |
| 8 | huashu-motion | not needed | — | rejected |
| 9 | motion-video-kit (MIT) | take it | Gauntlet: a fresh critic with no context + table of rounds + fix/regression check; pacing numbers and 16 transitions into the assistant's references; backtime-music, sfx gain balancing | after #1 |
| 10 | motionmaxxing (Apache-2.0, credit) | take it | 12 easings + statistics into the animation layer; never-ship list + checks (>3 identical frames, final shot ≤25%); blind A/B; no "looks good", only numbers | wave 2 |

## Waves
- Wave 1 (running): OpenFilm UX, overrides+locks, prompts (merged), AI video per FreeVideo.
- Wave 2 (now): (a) unified clip check = look/QC (#3 contact sheet + safe zones + platforms, #7 detectors, #10 checks, #9 independent critic + table of rounds); (b) motion data (#10 easings/statistics, #9 pacing/transitions, #9 backtime-music + sfx gain).
  - (b) done 30.11: 12 measured easings in 2D + scene3d + editor (`measuredEasings.ts`, `app/motion_easings.py`), MCP `get_motion_rules` (rules, pacing, transitions, never-ship), `balance_sfx` / `auto_mix(sfx_mode: band)`, music cut-in fade; credits in `docs/NOTICE-motion.md`.
- Wave 3 (after wave 1): style catalogue (#2), MCP slimming + scenarios (#3), explainers (#4), formula layer (#6), 'pitfalls' field + at_word + voice_trim (#7), blind A/B (#10).
  - #6 and #7 (at_word, voice_trim) done 30.11: layer `figure` (own TeX subset on Canvas, chart, auto-laid-out diagram; `frontend/src/motion/layers/figure.ts`, `app/motion_schema_figure.py`), layout check `lint_clip layout` (`app/layout_lint.py`), persistent word anchors (`app/word_anchor.py`), `voice_trim` (`app/voice_trim.py`, MCP + «🎙 Почистить голос»). Details — docs/motion/spec.md.

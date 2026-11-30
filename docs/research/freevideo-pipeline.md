# FreeVideo pipeline: how it fights artifacts (30.11.2026)

**Conclusion.** At the model level artifacts aren't solved any better (no deflicker, no face restore). Their strength is everything wrapped around the model:
- strict prompt rules;
- character sheets;
- several takes plus checking;
- cutting off the "tail" at joins;
- "a new shot from references rather than from the last frame".

Free techniques that apply to our AI video pipeline (paid APIs, no weights):

1. **Cut the tail before chaining.** Take the "last frame" ~0.7 s (17 frames) before the end of the clip: before the end, the model "settles" and drops the pose (that's the "sat, then suddenly stood"). Cut the tail out in the edit.
2. **Each part's prompt = only its own events.**
   - The shared description goes separately.
   - Start with "Continuing from the previous moment."
   - Without this, the model replays the start of the scene (stood → sat → stood again).
3. **Continuity table + blocking.**
   - The same appearance words in every shot.
   - Left/right from the camera's point of view, the 180° rule.
   - Different clothing colours for similar-looking characters.
   - A changed state only in its own shot.
4. **Prompt hygiene.**
   - Affirmative phrasing only.
   - "plain unmarked" surfaces, no brands.
   - Faces no smaller than ~60–80 px; 20–30 px comes out plastic.
5. **Local auto-check of a take (numpy).** Thresholds from take_qa.py:
   - freeze: ≤0.05/255 for longer than 1.5 s;
   - "settled" at the end;
   - a broken frame at the edge: a jump of ≥10 and ≥3× the motion around it;
   - extra cuts;
   - mismatch with the given first frame: >12.
6. **Cut by default instead of extending.** A new shot gets a fresh first frame (character sheet + location). Use the last frame only for unbroken action.
7. **The film's first frame as an anchor** in every continuing shot ("keep the same person, clothing, location, framing and colour tone"). Not for big camera moves.

Paid ones, on the owner's command:
- **Character sheet from a "turn".** i2v 6 s, grey background → 5 angles in a 3×2 sheet, plus a 4 s face shot.
- **2 takes + a Gemini score after generation.** Score 0–10 on faces, hands, motion and appearance; threshold 7; reshoot with a note.

Their licence: Apache code. The VDN-H3/MiniMax H3 weights are restricted: not the EU/UK/US/KR, outputs can't be shown there, labelling is mandatory.

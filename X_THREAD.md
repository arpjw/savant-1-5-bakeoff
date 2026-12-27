# X thread draft (playful / casual)

1/ my friends keep telling me SubQ Savant 1.5 "can't compete with the big
labs" so i did the only reasonable thing: put it head-to-head with Gemini 4
Neon on a real bug. same prompt, same files, same budget, blind scoring. 🧵

2/ task 1 is a real upstream bug (psf/requests#7657): `requests` silently drops
the `:0` from `http://example.com:0/x` and sends the request to port 80
instead. so you get to be wrong about which server you hit. classic.

3/ the fix was one line: `if port:` -> `if port is not None:` in
`PreparedRequest.prepare_url`. the question was whether the model finds it,
proves it with a regression test, and keeps the whole suite green.

4/ result: both found it and fixed it. SubQ Savant 1.5: 5 new tests, 624
passed, 260s. Gemini 4 Neon (High): 3 new tests, 622 passed, 153s. verdict:
tie. full transcripts + raw output in the repo: <link>

5/ the rule of the repo: every task comes from a real person, prompts are
frozen before any model runs, and losses get published too. no cherry-picked
runs, no leaderboard screenshots.

6/ got a task you think will break it? open a PR on `arpjw/savant-1-5-bakeoff`.
we run it, blind, and publish whatever happens.

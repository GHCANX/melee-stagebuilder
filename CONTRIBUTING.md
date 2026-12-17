# Contributing

Issues and pull requests are welcome. Open pull requests into the `staging` branch (CI runs there, not on
pull requests). Run the tests before you open one:

```bash
python3 -m unittest discover -s tests -v
```

Changes to `native/stagebuilder/` reach players only once they are synced into
[GHCANX/melee-unlocked](https://github.com/GHCANX/melee-unlocked) and from there into Melee Unlocked (see the README), and changes
the player sees in the game are only done once they have been tried in game. Treat every `.sbstage` and anything an
online opponent sends as hostile: clamp what is read and keep the fuzzer (`tests/test_fuzz.py`) passing.

Never commit Nintendo game data (ISOs, `.dat` files, extracted files, logs). Builds read what they need from
each user's own ISO.

## Licensing of contributions

The project is licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE.md), except
`native/stagebuilder/`, which is GPL-3.0-or-later because it is built into Melee Unlocked.

By submitting a contribution (a pull request, patch or other code, docs or assets), you agree that:

1. You wrote it, or otherwise have the right to submit it under these terms.
2. It is licensed under the license of the files it changes (PolyForm Noncommercial 1.0.0, or GPL-3.0-or-later
   for `native/stagebuilder/`).
3. You also grant GHCANX, the project owner, a perpetual, worldwide, non-exclusive, royalty-free, irrevocable
   license to use, copy, modify, distribute and sublicense your contribution, and to license it under other
   terms, including commercial licenses.

You keep the copyright in your contribution.

## Commercial use

Commercial use of the Stage Builder, including selling modified versions or stages made with paid
modifications, needs a separate commercial license. Contact admin@ssbm.win.

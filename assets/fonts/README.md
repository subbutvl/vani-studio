# Fonts

The app uses the free fonts below (SIL Open Font License). Each family keeps the
folder layout of its Google Fonts download (`<Family>/static/...`).

**What is in Git:** only the 16 files the app loads (listed in
`vani/ui/theme.py` as `FONT_FILES`) plus each family's `OFL.txt` licence, about
2.6 MB. Everything else you put in this folder (other families, other weights,
variable fonts) stays on your disk and Git ignores it, so you can keep a bigger
library here for later. To start using another file, add it to `FONT_FILES`
and to the font list in `.gitignore`.

The build copies only the used files (and licences) beside the `.exe`. The
theme loads them in PR 3.

Fraunces has no Medium weight in its static set, so headings use Regular and
SemiBold. Inter is the fallback for Plus Jakarta Sans.

| Font | Where to download | Files to keep (from the `static/` folder) |
| --- | --- | --- |
| Fraunces | https://fonts.google.com/specimen/Fraunces | Fraunces_72pt-Regular, Fraunces_72pt-SemiBold |
| Plus Jakarta Sans | https://fonts.google.com/specimen/Plus+Jakarta+Sans | PlusJakartaSans-Regular, -Medium, -SemiBold |
| Noto Serif Tamil | https://fonts.google.com/noto/specimen/Noto+Serif+Tamil | NotoSerifTamil-Regular, -Medium, -SemiBold |
| Noto Serif Devanagari | https://fonts.google.com/noto/specimen/Noto+Serif+Devanagari | NotoSerifDevanagari-Regular, -Medium, -SemiBold |
| JetBrains Mono | https://fonts.google.com/specimen/JetBrains+Mono | JetBrainsMono-Regular, -Medium |
| Inter (fallback) | https://fonts.google.com/specimen/Inter | Inter_18pt-Regular, -Medium, -SemiBold |

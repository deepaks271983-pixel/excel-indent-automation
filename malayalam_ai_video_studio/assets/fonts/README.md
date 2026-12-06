# Subtitle fonts

Burned-in subtitles use **Noto Sans Malayalam** (free, SIL Open Font License).
You can make it available in either of two ways:

1. **Install it system-wide** (recommended)
   - Ubuntu/Debian: `sudo apt install fonts-noto-core`
   - macOS / Windows: download from <https://fonts.google.com/noto/specimen/Noto+Sans+Malayalam> and install.
2. **Put the `.ttf` files in this folder.** FFmpeg will load fonts from here
   automatically (`fontsdir`). Font files here are git-ignored.

To use another font (e.g. *Manjari* or *Gayathri*), install it and set
`SUBTITLE_FONT="Manjari"`.

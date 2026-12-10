#!/bin/sh
# The build design-sync runs before its converter (config.json buildCmd). From the repo root.
set -e
npm --prefix web run build
mkdir -p .design-sync/.cache
# The app's compiled Tailwind stylesheet (its name carries a content hash).
cp web/dist/assets/index-*.css .design-sync/.cache/web.css
# Its @font-face rules point at /recipes/assets/, which only the live site serves: drop them.
# config.json extraFonts ships the same two @fontsource-variable families with their files.
perl -0pi -e 's/\@font-face\{[^}]*\}//g' .design-sync/.cache/web.css
# web/src's types as .d.ts, for the converter's props extraction.
rm -rf .design-sync/.cache/types
web/node_modules/.bin/tsc -p .design-sync/tsconfig.json
printf "export * from './.design-sync/entry';\n" > .design-sync/.cache/types/index.d.ts
# The previews and their sample data, against the same types.
web/node_modules/.bin/tsc -p .design-sync/tsconfig.previews.json

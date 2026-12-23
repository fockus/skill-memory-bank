#!/usr/bin/env bash
# mb_translit — stdin → stdout, Cyrillic letters in lower-case Latin; the rest is untouched. File names keep
# only ASCII, so without it a Russian title loses its words (`note.md`, `note-0.md`). Works in any locale.
mb_translit() {
  local LC_ALL=C script="" pair  # bytes: two per letter in every locale
  for pair in \
    аАa бБb вВv гГg дДd еЕe ёЁe жЖzh зЗz иИi йЙy кКk лЛl мМm нНn оОo пПp рРr сСs тТt уУu фФf хХh цЦts чЧch \
    шШsh щЩsch ъЪ ыЫy ьЬ эЭe юЮyu яЯya іІi їЇyi єЄye ґҐg; do
    script="${script}s/${pair:0:2}/${pair:4}/g;s/${pair:2:2}/${pair:4}/g;"
  done
  sed "$script"
}

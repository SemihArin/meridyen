#!/usr/bin/env bash
# Graphify'ın araç kancası (hook-guard) için sarmalayıcı.
# Graphify kurulu değilse (yerel makine, kurulum bitmemiş oturum) SESSİZCE
# geçer: kanca hiçbir aracı engellemesin, hata da basmasın. Kuruluysa okuma ya
# da aramadan önce "önce grafa sor" hatırlatması verir; hiçbir şeyi engellemez.
G="$HOME/.cache/meridyen-araclar/graphify-venv/bin/graphify"
command -v graphify >/dev/null 2>&1 && G="$(command -v graphify)"
[ -x "$G" ] || exit 0
exec "$G" hook-guard "$@"

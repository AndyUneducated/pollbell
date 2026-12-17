#!/bin/zsh
# Double-click on a Mac to start pollbell with config.json in this folder.
cd "${0:A:h}" || exit 1
if [[ ! -f config.json ]]; then
  echo "No config.json here yet. Copy one from examples/, for example:"
  echo "  cp examples/antelope-canyon.json config.json"
  read -k 1 "?Press any key to close."
  exit 1
fi
exec python3 -m pollbell run config.json

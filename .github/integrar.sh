#!/usr/bin/env bash
# Pasa a la rama principal los commits de un turno de Conclave (COMMIT, subidos en RAMA). Lo usan entrega.yml y turno.yml.
# Solo si la casa está en modo automático, todos los commits dicen «Turno de Conclave» y no se toca nada fuera de research/ y rondas/ (ni
# la identidad ni los parámetros de la casa). Si no puede, abre un issue y falla. Va en una función porque el merge cambia los archivos.
integrar() {
  set -eo pipefail
  TITULO="El turno automático no se pudo integrar"
  avisar() {
    echo "$1"
    abiertos=$(gh issue list --state open --limit 200 --json title --jq '.[].title')
    if ! grep -qxF "$TITULO" <<< "$abiertos"; then
      gh issue create --title "$TITULO" --body "Rama \`$RAMA\`: $1 Revísala e intégrala tú en \`$PRINCIPAL\`; Conclave solo lee esa rama. Cierra este issue al resolverlo."
    fi
    exit 1
  }
  automatico() { git show "$1:research/equipo.yaml" 2>/dev/null | grep -qE "^modo_trabajo:[[:space:]]*[\"']?automatico[\"']?[[:space:]]*(#.*)?$"; }
  git config user.name "turno-automatico"
  git config user.email "noreply@github.com"
  git fetch -q origin "$COMMIT"
  for intento in 1 2 3; do
    git fetch -q origin "$PRINCIPAL"
    git reset -q --hard "origin/$PRINCIPAL"
    mensajes=$(git log --no-merges --format=%s "HEAD..$COMMIT")
    grep -q '^Turno de Conclave' <<< "$mensajes" || { echo "No es un turno: no hago nada."; exit 0; }
    # El modo se lee de la rama principal
    if ! automatico HEAD; then
      if automatico "$COMMIT"; then avisar "la casa está en modo automático solo en esta rama, no en la principal."; fi
      echo "Modo manual: no hago nada."; exit 0
    fi
    if grep -qv '^Turno de Conclave' <<< "$mensajes"; then avisar "mezcla el turno con otros commits."; fi
    git merge -q --no-edit "$COMMIT" || { git merge --abort || true; avisar "tiene conflictos con la rama principal."; }
    # Se revisa lo que de verdad entra, ya integrado. Sin tuberías: con pipefail, `| grep -q` da falso si la lista es larga
    rutas=$(git -c core.quotePath=false diff --no-renames --name-only "origin/$PRINCIPAL" HEAD)
    if [ -z "$rutas" ]; then echo "Ya estaba integrado."; exit 0; fi
    if grep -qvE '^(research|rondas)/' <<< "$rutas" || grep -qE '^research/(equipo|config)\.yaml$' <<< "$rutas"; then
      avisar "cambia archivos que un turno no debe tocar."
    fi
    if git push -q origin "HEAD:$PRINCIPAL"; then echo "Integrado."; exit 0; fi
    sleep $((intento * 3))
  done
  avisar "GitHub no aceptó el cambio en la rama principal."
}
integrar
exit

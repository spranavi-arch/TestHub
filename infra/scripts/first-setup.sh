#!/bin/sh
# Run once, after base.bicep and before main.bicep (5F). Generates TestHub's passwords straight
# into Key Vault; nothing is printed, written to disk or pasted anywhere. Safe to re-run: a secret
# that already exists is left alone (so a re-run never changes a password the database uses).
#
#   sh infra/scripts/first-setup.sh <key-vault-name>
#
# The SendGrid key is the one secret you add yourself (from the existing SendGrid account,
# a key with "Mail Send" permission only):
#   az keyvault secret set --vault-name <key-vault-name> --name smtp-password --file <file with the key>
set -eu

VAULT="${1:?usage: first-setup.sh <key-vault-name>}"

ensure() {
  name="$1"
  if az keyvault secret show --vault-name "$VAULT" --name "$name" --query id -o tsv >/dev/null 2>&1; then
    echo "  $name: already set, left as it is"
  else
    # 32 random URL-safe characters; never shown.
    value="$(head -c 48 /dev/urandom | base64 | tr -d '/+=\n' | head -c 32)"
    az keyvault secret set --vault-name "$VAULT" --name "$name" --value "$value" --output none
    echo "  $name: generated"
  fi
}

echo "Key Vault $VAULT:"
ensure postgres-admin-password   # TestHub's owner role (the PostgreSQL server admin)
ensure app-db-password           # the restricted role every request uses
ensure org-admin-password        # admin@cloudlex.com: must be changed at the first sign-in
ensure dev-org-admin-password    # devadmin@cloudlex.com: must be changed at the first sign-in

if az keyvault secret show --vault-name "$VAULT" --name smtp-password --query id -o tsv >/dev/null 2>&1; then
  echo "  smtp-password: set"
else
  echo "  smtp-password: MISSING. Add the SendGrid key (see the top of this script) before main.bicep."
fi

cat <<'EOF'

The built-in admins' first passwords are in Key Vault. To read one (only the person handing the
account over needs it), run:
  az keyvault secret show --vault-name <vault> --name org-admin-password --query value -o tsv
EOF

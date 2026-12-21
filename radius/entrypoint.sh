#!/bin/sh
set -eu

SQL_CONF="/etc/freeradius/3.0/mods-available/sql"
SITE_CONF="/etc/freeradius/3.0/sites-enabled/default"

: "${RADIUS_DB_PASSWORD:?RADIUS_DB_PASSWORD is required}"

# Configure PostgreSQL driver and database.
sed -i \
    -e 's/^[[:space:]]*dialect = "sqlite"/        dialect = "postgresql"/' \
    -e 's/^[[:space:]]*driver = "rlm_sql_null"/        driver = "rlm_sql_postgresql"/' \
    -e 's/^[[:space:]]*radius_db = "radius"/        radius_db = "guestportal"/' \
    "$SQL_CONF"

# Configure PostgreSQL connection.
sed -i '/^[[:space:]]*# Connection info:$/a\
        server = "db"\
        port = 5432\
        login = "guestportal"\
        password = "'"${RADIUS_DB_PASSWORD}"'"' "$SQL_CONF"

# Configure FortiGate RADIUS client.
: "${RADIUS_FW_LAN_SECRET:?RADIUS_FW_LAN_SECRET is required}"
sed -i "s|\${RADIUS_FW_LAN_SECRET}|${RADIUS_FW_LAN_SECRET}|g" \
    /etc/freeradius/3.0/clients-fw-lan.conf

# Enable SQL module.
ln -sfn ../mods-available/sql \
    /etc/freeradius/3.0/mods-enabled/sql

# Disable post-auth SQL logging to avoid storing submitted passwords.
sed -i '/^[[:space:]]*post-auth[[:space:]]*{/,${s/^[[:space:]]*-sql[[:space:]]*$/            # Disabled to prevent credential logging/;}' "$SITE_CONF"

exec freeradius -f

#!/bin/sh
# Healthy while the worker writes its status, which it does every few seconds.
set -eu
[ -n "$(find "${VKBACKUP_STATUS_FILE:-/published/status.json}" -mmin -2)" ]

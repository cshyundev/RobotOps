#!/bin/sh
set -eu
cd "$(dirname "$0")"
exec ./robotctl demo

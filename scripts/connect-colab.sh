#!/usr/bin/env bash
# Wrapper: Gọi thẳng colab-start.sh hợp nhất
exec "$(dirname "$0")/colab-start.sh" "$@"

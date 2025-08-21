#!/bin/bash

# Dynamic path resolution for fredon-menu
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Try to find the fredon-archlinux-hyprland project
# Check common locations relative to this script
FREDON_PROJECT=""

# Check if it's in parent directories
for level in 1 2 3; do
    check_path="$(dirname "$SCRIPT_DIR")"
    for i in $(seq 1 $level); do
        check_path="$(dirname "$check_path")"
    done

    if [ -f "$check_path/waybar-menu-fredon/main.py" ]; then
        FREDON_PROJECT="$check_path/waybar-menu-fredon"
        break
    fi
done

# Check environment variable
if [ -n "$FREDON_PROJECT_PATH" ] && [ -f "$FREDON_PROJECT_PATH/main.py" ]; then
    FREDON_PROJECT="$FREDON_PROJECT_PATH"
fi

# Check common locations in home directory
if [ -z "$FREDON_PROJECT" ]; then
    for path in \
        "$HOME/github/waybar-menu-fredon" \
        "$HOME/projects/waybar-menu-fredon" \
        "$HOME/waybar-menu-fredon"; do
        if [ -f "$path/main.py" ]; then
            FREDON_PROJECT="$path"
            break
        fi
    done
fi

# Error if not found
if [ -z "$FREDON_PROJECT" ]; then
    echo "Error: waybar-menu-fredon project not found" >&2
    echo "Please set FREDON_PROJECT_PATH environment variable to the project directory" >&2
    exit 1
fi

# Find python executable
PYTHON_EXEC=""
if [ -f "$FREDON_PROJECT/.venv/bin/python" ]; then
    PYTHON_EXEC="$FREDON_PROJECT/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
    PYTHON_EXEC="python3"
elif command -v python >/dev/null 2>&1; then
    PYTHON_EXEC="python"
else
    echo "Error: Python executable not found" >&2
    exit 1
fi

# Execute the main script
exec "$PYTHON_EXEC" "$FREDON_PROJECT/main.py"

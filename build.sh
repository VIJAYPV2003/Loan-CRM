#!/usr/bin/env bash
set -o errexit
pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate --no-input
if [ "$RESEED" = "True" ]; then
  python manage.py seed_demo --reset
else
  python manage.py seed_demo --if-empty
fi

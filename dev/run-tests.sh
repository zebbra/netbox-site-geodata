#!/bin/sh
# Run the unit tests in a NetBox image. No database needed.
set -e
cd "$(dirname "$0")/.."
docker run --rm -i -v "$PWD:/src:ro" -e PYTHONPATH=/src:/opt/netbox/netbox -e PYTHONDONTWRITEBYTECODE=1 \
  -e SECRET_KEY=dummyKeyWithMinimumLength------------------------- \
  --entrypoint bash "${NETBOX_IMAGE:-ghcr.io/netbox-community/netbox:v4.6.5}" -c '
    echo "PLUGINS = [\"netbox_site_geodata\"]" > /etc/netbox/config/zz_test.py
    /opt/netbox/venv/bin/python -c "import jmespath" 2>/dev/null || /usr/local/bin/uv pip install -q jmespath
    DJANGO_SETTINGS_MODULE=netbox.settings /opt/netbox/venv/bin/python -W ignore -c "
import django, unittest, sys
django.setup()
suite = unittest.defaultTestLoader.discover(\"/src/tests\")
sys.exit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())"'

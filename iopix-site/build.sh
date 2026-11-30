#!/bin/sh
# iopix.net: the landing page and privacy policy (landing/) with the documentation (docs/, MkDocs) under /docs/,
# built into site/. The screenshots are ioPix's own (iopix/docs/screenshots), the App Store badge ioPix's copy of
# Apple's artwork; nothing is copied into this folder by hand.
set -eu
cd "$(dirname "$0")"
rm -rf site && mkdir -p site/img
cp -r landing/. site/
cp ../iopix/docs/screenshots/*.jpg site/img/
cp ../iopix/static/icons/app-store-badge.svg site/img/
cp ../iopix/docs/screenshots/*.jpg ../iopix/static/icons/app-store-badge.svg docs/docs/img/
python3 tools/configuration.py
(cd docs && mkdocs build --strict --quiet)
# the old addresses of pages that are now in the ioSuite guide, and the sitemap of every page
python3 tools/finish.py

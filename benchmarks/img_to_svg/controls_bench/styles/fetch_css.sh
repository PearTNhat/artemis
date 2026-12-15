#!/bin/sh
mkdir -p css shots pages
curl -sfL -o css/bootstrap.css https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css
curl -sfL -o css/pico.css https://cdn.jsdelivr.net/npm/@picocss/pico@2/css/pico.min.css
curl -sfL -o css/materialize.css https://cdn.jsdelivr.net/npm/materialize-css@1.0.0/dist/css/materialize.min.css
curl -sfL -o css/spectre.css https://cdn.jsdelivr.net/npm/spectre.css@0.5.9/dist/spectre.min.css
curl -sfL -o css/bulma.css https://cdn.jsdelivr.net/npm/bulma@1.0.2/css/bulma.min.css
